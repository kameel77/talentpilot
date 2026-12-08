import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");
const require = createRequire(path.join(FRONTEND_ROOT, "package.json"));

const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

function loadTsModule(relPath, stubs = {}) {
    const absPath = path.join(FRONTEND_ROOT, relPath);
    const source = fs.readFileSync(absPath, "utf8");
    const { outputText } = ts.transpileModule(source, {
        fileName: absPath,
        compilerOptions: {
            module: ts.ModuleKind.CommonJS,
            target: ts.ScriptTarget.ES2020,
            jsx: ts.JsxEmit.ReactJSX,
            esModuleInterop: true,
        },
    });

    const mod = { exports: {} };
    const localRequire = (specifier) => {
        if (Object.hasOwn(stubs, specifier)) {
            return stubs[specifier];
        }
        if (specifier.startsWith("@/")) {
            const sub = specifier.slice(2);
            const tsCandidate = [`${sub}.ts`, `${sub}.tsx`].find((p) =>
                fs.existsSync(path.join(FRONTEND_ROOT, p))
            );
            if (tsCandidate) return loadTsModule(tsCandidate, stubs);
            return require(path.join(FRONTEND_ROOT, sub));
        }
        return require(specifier);
    };

    const wrapped = vm.runInThisContext(
        `(function(exports, require, module, __filename, __dirname) {\n${outputText}\n})`,
        { filename: absPath }
    );
    wrapped(mod.exports, localRequire, mod, absPath, path.dirname(absPath));
    return mod.exports;
}

const { getActiveExistingUser } = loadTsModule("lib/utils.ts");

test("getActiveExistingUser extracts existing_user only on 409 ACTIVE_USER_EXISTS", () => {
    const candidate = { id: 42, full_name: "Anna Kowalska", email: "anna@firma.pl" };
    assert.deepEqual(
        getActiveExistingUser({
            response: {
                status: 409,
                data: { detail: { code: "ACTIVE_USER_EXISTS", existing_user: candidate } },
            },
        }),
        candidate
    );

    assert.equal(
        getActiveExistingUser({
            response: {
                status: 409,
                data: { detail: { code: "USER_EXISTS_NOT_ADDABLE", message: "Not addable" } },
            },
        }),
        null
    );

    assert.equal(
        getActiveExistingUser({
            response: {
                status: 402,
                data: { detail: { code: "plan_limit_exceeded", resource: "profiles" } },
            },
        }),
        null
    );

    assert.equal(getActiveExistingUser(null), null);
});

test("ExistingMemberPrompt renders candidate identity and loading/idle button states", () => {
    const plMessages = JSON.parse(
        fs.readFileSync(path.join(FRONTEND_ROOT, "messages/pl.json"), "utf8")
    ).teams;

    const { ExistingMemberPrompt } = loadTsModule("components/teams/ExistingMemberPrompt.tsx", {
        "next-intl": {
            useTranslations: () => (key, params) => {
                let text = plMessages[key] ?? key;
                if (params) {
                    for (const [k, v] of Object.entries(params)) {
                        text = text.replaceAll(`{${k}}`, String(v));
                    }
                }
                return text;
            },
        },
    });

    const candidate = { id: 7, full_name: "Jan Nowak", email: "jan@org.pl" };

    const idleHtml = renderToStaticMarkup(
        React.createElement(ExistingMemberPrompt, {
            candidate,
            loading: false,
            onAdd: () => {},
        })
    );
    assert.ok(idleHtml.includes(plMessages.activeAccountExistsTitle));
    assert.ok(idleHtml.includes("Jan Nowak (jan@org.pl)"));
    assert.ok(idleHtml.includes(plMessages.addExistingAccountToTeam));
    assert.equal(idleHtml.includes('disabled=""'), false);

    const loadingHtml = renderToStaticMarkup(
        React.createElement(ExistingMemberPrompt, {
            candidate,
            loading: true,
            onAdd: () => {},
        })
    );
    assert.ok(loadingHtml.includes(plMessages.addingExistingMember));
    assert.ok(loadingHtml.includes('disabled=""'));
});

test("TeamDetailPage opens add-member modal without checkLimit and PersonForm handles 409 for teamId", () => {
    const teamPageSrc = fs.readFileSync(
        path.join(FRONTEND_ROOT, "app/(dashboard)/dashboard/teams/[id]/page.tsx"),
        "utf8"
    );
    const openAddMemberMatch = teamPageSrc.match(
        /const handleOpenAddMember =[\s\S]*?setShowAddMember\(true\);\s*\};/
    );
    assert.ok(openAddMemberMatch, "handleOpenAddMember must exist");
    assert.equal(
        openAddMemberMatch[0].includes("checkLimit"),
        false,
        "handleOpenAddMember must not block opening the modal via checkLimit"
    );
    assert.ok(teamPageSrc.includes("ExistingMemberPrompt"));

    const personFormSrc = fs.readFileSync(
        path.join(FRONTEND_ROOT, "components/clients/add-client/PersonForm.tsx"),
        "utf8"
    );
    assert.ok(personFormSrc.includes('!("teamId" in target)'));
    assert.ok(personFormSrc.includes("getActiveExistingUser"));
    assert.ok(personFormSrc.includes("api.teams.addMember"));
    assert.ok(personFormSrc.includes("ExistingMemberPrompt"));

    const handleFileMatch = personFormSrc.match(/const handleFile =[\s\S]*?\n    \};/);
    assert.ok(handleFileMatch, "handleFile must exist");
    assert.ok(
        handleFileMatch[0].includes('!("teamId" in target)'),
        "handleFile must skip checkLimit('profiles') pre-check for teamId targets"
    );
    assert.ok(
        handleFileMatch[0].includes("setExistingMemberCandidate(null)"),
        "handleFile must clear stale existingMemberCandidate"
    );
    assert.ok(
        handleFileMatch[0].includes("getPlanLimitDetails(err)"),
        "handleFile must not overwrite name or show pdfParseError on 402 plan_limit_exceeded"
    );

    const handleSubmitMatch = personFormSrc.match(/const handleSubmit =[\s\S]*?\n    \};/);
    assert.ok(handleSubmitMatch, "handleSubmit must exist");
    assert.ok(handleSubmitMatch[0].includes('!("teamId" in target)'));
    assert.ok(handleSubmitMatch[0].includes("getPlanLimitDetails(err)"));
    assert.equal(
        personFormSrc.includes("getApiErrorMessage"),
        false,
        "PersonForm must use translated t('error') rather than raw backend messages"
    );
    assert.ok(
        /onChange=\{\(\) => \{\s*setSource\(opt\.value\);\s*setExistingMemberCandidate\(null\);/.test(personFormSrc),
        "Changing talent source radio must clear stale existingMemberCandidate"
    );
});
