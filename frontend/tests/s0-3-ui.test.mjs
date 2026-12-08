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

const moduleCache = new Map();

function loadTsModule(relPath) {
    const absPath = path.join(FRONTEND_ROOT, relPath);
    if (moduleCache.has(absPath)) {
        return moduleCache.get(absPath).exports;
    }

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
    moduleCache.set(absPath, mod);

    const localRequire = (specifier) => {
        if (specifier.startsWith("@/")) {
            const sub = specifier.slice(2);
            const tsCandidate = [`${sub}.ts`, `${sub}.tsx`].find((p) =>
                fs.existsSync(path.join(FRONTEND_ROOT, p))
            );
            if (tsCandidate) return loadTsModule(tsCandidate);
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

const { TeamHeaderActions, isPrivilegedTeamRole } = loadTsModule(
    "components/teams/TeamHeaderActions.tsx"
);
const { copyTextToClipboard } = loadTsModule("lib/clipboard.ts");

const LABELS = {
    presentationLink: "Link prezentacji",
    importPdf: "Importuj PDF",
    addMember: "Dodaj osobę",
};

test("TeamHeaderActions hides importPdf, addMember, and presentationLink for role=user and unauthenticated", () => {
    for (const role of ["user", "", null, undefined]) {
        assert.equal(isPrivilegedTeamRole(role), false);
        const html = renderToStaticMarkup(
            React.createElement(TeamHeaderActions, {
                userRole: role,
                onOpenPresentationModal: () => {},
                onTriggerPdfImport: () => {},
                onOpenAddMember: () => {},
                labels: LABELS,
            })
        );
        assert.equal(html, "");
        assert.equal(html.includes(LABELS.importPdf), false);
        assert.equal(html.includes(LABELS.addMember), false);
        assert.equal(html.includes(LABELS.presentationLink), false);
    }
});

test("TeamHeaderActions renders importPdf, addMember, and presentationLink for coach, admin, and manager", () => {
    for (const role of ["coach", "admin", "manager"]) {
        assert.equal(isPrivilegedTeamRole(role), true);
        const html = renderToStaticMarkup(
            React.createElement(TeamHeaderActions, {
                userRole: role,
                onOpenPresentationModal: () => {},
                onTriggerPdfImport: () => {},
                onOpenAddMember: () => {},
                labels: LABELS,
            })
        );
        assert.equal(html.includes(LABELS.importPdf), true);
        assert.equal(html.includes(LABELS.addMember), true);
        assert.equal(html.includes(LABELS.presentationLink), true);
    }
});

test("teams/[id]/page.tsx delegates header action buttons to TeamHeaderActions", () => {
    const pageSrc = fs.readFileSync(
        path.join(FRONTEND_ROOT, "app/(dashboard)/dashboard/teams/[id]/page.tsx"),
        "utf8"
    );
    assert.match(pageSrc, /<TeamHeaderActions\b/);
    assert.match(pageSrc, /isPrivilegedTeamRole\(currentUser\?\.role\)/);
});

test("copyTextToClipboard uses navigator.clipboard when available", async () => {
    let written = null;
    const prevNav = globalThis.navigator;
    Object.defineProperty(globalThis, "navigator", {
        configurable: true,
        value: {
            clipboard: {
                writeText: async (txt) => {
                    written = txt;
                },
            },
        },
    });
    try {
        const ok = await copyTextToClipboard("https://example.test/aboutme/abc");
        assert.equal(ok, true);
        assert.equal(written, "https://example.test/aboutme/abc");
    } finally {
        if (prevNav === undefined) {
            delete globalThis.navigator;
        } else {
            Object.defineProperty(globalThis, "navigator", { configurable: true, value: prevNav });
        }
    }
});

test("copyTextToClipboard falls back to textarea + execCommand('copy') when clipboard API rejects (HTTP/LAN)", async () => {
    const prevNav = globalThis.navigator;
    const prevDoc = globalThis.document;
    const appended = [];
    const removed = [];
    let selected = false;
    let execCmd = null;

    Object.defineProperty(globalThis, "navigator", {
        configurable: true,
        value: {
            clipboard: {
                writeText: async () => {
                    throw new Error("Clipboard requires secure context");
                },
            },
        },
    });
    Object.defineProperty(globalThis, "document", {
        configurable: true,
        value: {
            createElement: () => ({
                value: "",
                style: {},
                setAttribute: () => {},
                focus: () => {},
                select: () => {
                    selected = true;
                },
            }),
            body: {
                appendChild: (el) => appended.push(el),
                removeChild: (el) => removed.push(el),
            },
            execCommand: (cmd) => {
                execCmd = cmd;
                return true;
            },
        },
    });

    try {
        const ok = await copyTextToClipboard("http://192.168.1.10:3000/aboutme/slug");
        assert.equal(ok, true);
        assert.equal(selected, true);
        assert.equal(execCmd, "copy");
        assert.equal(appended.length, 1);
        assert.equal(removed.length, 1);
        assert.equal(appended[0].value, "http://192.168.1.10:3000/aboutme/slug");
    } finally {
        if (prevNav === undefined) delete globalThis.navigator;
        else Object.defineProperty(globalThis, "navigator", { configurable: true, value: prevNav });
        if (prevDoc === undefined) delete globalThis.document;
        else Object.defineProperty(globalThis, "document", { configurable: true, value: prevDoc });
    }
});

test("copyTextToClipboard returns false when both clipboard API and execCommand fail", async () => {
    const prevNav = globalThis.navigator;
    const prevDoc = globalThis.document;

    Object.defineProperty(globalThis, "navigator", { configurable: true, value: {} });
    Object.defineProperty(globalThis, "document", {
        configurable: true,
        value: {
            createElement: () => ({
                value: "",
                style: {},
                setAttribute: () => {},
                select: () => {},
            }),
            body: {
                appendChild: () => {},
                removeChild: () => {},
            },
            execCommand: () => false,
        },
    });

    try {
        const ok = await copyTextToClipboard("http://192.168.1.10:3000/aboutme/slug");
        assert.equal(ok, false);
    } finally {
        if (prevNav === undefined) delete globalThis.navigator;
        else Object.defineProperty(globalThis, "navigator", { configurable: true, value: prevNav });
        if (prevDoc === undefined) delete globalThis.document;
        else Object.defineProperty(globalThis, "document", { configurable: true, value: prevDoc });
    }
});
