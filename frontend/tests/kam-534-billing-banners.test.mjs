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

const iconStub = (name) => function IconStub(props) {
    return React.createElement("svg", { "data-icon": name, ...props });
};
const passThrough = (tag = "div") => function Stub({ children, ...props }) {
    return React.createElement(tag, props, children);
};

const { BillingStatusBanners } = loadTsModule("components/billing/BillingNotices.tsx", {
    "next/link": function Link({ href, children, ...props }) {
        return React.createElement("a", { href, ...props }, children);
    },
    "lucide-react": {
        AlertTriangle: iconStub("AlertTriangle"),
        ArrowUpRight: iconStub("ArrowUpRight"),
        Check: iconStub("Check"),
        Clock: iconStub("Clock"),
        X: iconStub("X"),
    },
    "@/lib/api": {
        api: {},
        tokenManager: {},
        PLAN_LIMIT_EVENT: "talentpilot:plan-limit-exceeded",
    },
    "@/components/ui/dialog": {
        Dialog: passThrough("div"),
        DialogContent: passThrough("div"),
        DialogDescription: passThrough("p"),
        DialogFooter: passThrough("div"),
        DialogHeader: passThrough("div"),
        DialogTitle: passThrough("h2"),
    },
    "@/components/ui/button": {
        Button: passThrough("button"),
    },
});

function makeStatus(overrides = {}) {
    return {
        enabled: false,
        managed_by_coach: false,
        limits_enforced: false,
        plan: "free",
        subscription_status: "free",
        trial_ends_at: null,
        trial_days_left: 0,
        require_card_at_signup: false,
        payment_method_last4: null,
        current_period_end: null,
        plans: [],
        ...overrides,
    };
}

function renderBanners({ status, userRole = "admin", dismissed = false, checkoutResult = null }) {
    return renderToStaticMarkup(
        React.createElement(BillingStatusBanners, {
            status,
            userRole,
            dismissed,
            checkoutResult,
            onDismiss: () => {},
            onDismissCheckout: () => {},
        })
    );
}

test("non-coach with billing disabled hides Free banner and trial countdown", () => {
    for (const role of ["admin", "manager"]) {
        const freeHtml = renderBanners({
            userRole: role,
            status: makeStatus({
                enabled: false,
                limits_enforced: false,
                subscription_status: "free",
            }),
        });
        assert.equal(freeHtml, "");

        const expiredTrialHtml = renderBanners({
            userRole: role,
            status: makeStatus({
                enabled: false,
                limits_enforced: false,
                subscription_status: "trialing",
                trial_ends_at: "2026-12-01T00:00:00Z",
                trial_days_left: 0,
            }),
        });
        assert.equal(expiredTrialHtml, "");

        const activeTrialHtml = renderBanners({
            userRole: role,
            status: makeStatus({
                enabled: false,
                limits_enforced: false,
                subscription_status: "trialing",
                trial_ends_at: "2026-12-15T00:00:00Z",
                trial_days_left: 5,
            }),
        });
        assert.equal(activeTrialHtml, "");
    }
});

test("non-coach with billing enabled shows Free banner and trial countdown", () => {
    const freeHtml = renderBanners({
        userRole: "admin",
        status: makeStatus({
            enabled: true,
            limits_enforced: true,
            subscription_status: "free",
        }),
    });
    assert.ok(freeHtml.includes("Jesteś na planie Free — z limitem 3 profili w organizacji."));
    assert.ok(freeHtml.includes("Zobacz plany"));

    const expiredTrialHtml = renderBanners({
        userRole: "manager",
        status: makeStatus({
            enabled: true,
            limits_enforced: true,
            subscription_status: "trialing",
            trial_ends_at: "2026-12-01T00:00:00Z",
            trial_days_left: 0,
        }),
    });
    assert.ok(expiredTrialHtml.includes("Jesteś na planie Free — z limitem 3 profili w organizacji."));

    const activeTrialHtml = renderBanners({
        userRole: "admin",
        status: makeStatus({
            enabled: true,
            limits_enforced: true,
            subscription_status: "trialing",
            trial_ends_at: "2026-12-15T00:00:00Z",
            trial_days_left: 5,
        }),
    });
    assert.ok(activeTrialHtml.includes("Okres testowy kończy się za 5 dni."));
    assert.ok(activeTrialHtml.includes("Wybierz plan"));
});

test("coach with billing disabled keeps Free banner and trial countdown", () => {
    const freeHtml = renderBanners({
        userRole: "coach",
        status: makeStatus({
            enabled: false,
            limits_enforced: true,
            subscription_status: "free",
        }),
    });
    assert.ok(
        freeHtml.includes(
            "Jesteś na planie Free — bez organizacji klienckich i z limitem 3 klientów indywidualnych."
        )
    );
    assert.ok(freeHtml.includes("Zobacz plany"));

    const activeTrialHtml = renderBanners({
        userRole: "coach",
        status: makeStatus({
            enabled: false,
            limits_enforced: true,
            subscription_status: "trialing",
            trial_ends_at: "2026-12-15T00:00:00Z",
            trial_days_left: 5,
        }),
    });
    assert.ok(activeTrialHtml.includes("Okres testowy kończy się za 5 dni."));
    assert.ok(activeTrialHtml.includes("Wybierz plan"));
});

test("coach-managed client org keeps coach-managed notices even when billing is disabled", () => {
    const freeHtml = renderBanners({
        userRole: "manager",
        status: makeStatus({
            enabled: false,
            managed_by_coach: true,
            limits_enforced: true,
            subscription_status: "free",
        }),
    });
    assert.ok(freeHtml.includes("Plan Free zarządzany przez Twojego coacha."));

    const trialHtml = renderBanners({
        userRole: "manager",
        status: makeStatus({
            enabled: false,
            managed_by_coach: true,
            limits_enforced: true,
            subscription_status: "trialing",
            trial_ends_at: "2026-12-15T00:00:00Z",
            trial_days_left: 3,
        }),
    });
    assert.ok(trialHtml.includes("Plan zarządzany przez Twojego coacha — okres testowy kończy się za 3 dni."));
});

test("regular user role renders no billing banners", () => {
    const html = renderBanners({
        userRole: "user",
        status: makeStatus({
            enabled: true,
            limits_enforced: true,
            subscription_status: "free",
        }),
    });
    assert.equal(html, "");
});

test("omitted limits_enforced defaults to showing banners (version-skew fallback)", () => {
    const statusWithoutFlag = makeStatus({
        enabled: true,
        subscription_status: "free",
    });
    delete statusWithoutFlag.limits_enforced;

    const orgHtml = renderBanners({ userRole: "admin", status: statusWithoutFlag });
    assert.ok(orgHtml.includes("Jesteś na planie Free — z limitem 3 profili w organizacji."));
    assert.ok(orgHtml.includes("Zobacz plany"));

    const coachTrialWithoutFlag = makeStatus({
        enabled: false,
        subscription_status: "trialing",
        trial_ends_at: "2026-12-15T00:00:00Z",
        trial_days_left: 4,
    });
    delete coachTrialWithoutFlag.limits_enforced;

    const coachHtml = renderBanners({ userRole: "coach", status: coachTrialWithoutFlag });
    assert.ok(coachHtml.includes("Okres testowy kończy się za 4 dni."));
});
