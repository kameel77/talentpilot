import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, "..");
const repoRoot = path.resolve(frontendDir, "..");
const fixturePath = path.join(repoRoot, "tests", "fixtures", "team_graph_golden.json");

function loadTsModules() {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "tp-team-alg-gen-"));
    try {
        for (const rel of ["gallup-data.ts", "team-algorithms.ts"]) {
            const src = fs.readFileSync(path.join(frontendDir, "lib", rel), "utf8");
            const out = ts.transpileModule(src, {
                compilerOptions: {
                    module: ts.ModuleKind.CommonJS,
                    target: ts.ScriptTarget.ES2020,
                    esModuleInterop: true,
                },
                fileName: rel,
            });
            fs.writeFileSync(path.join(tmpDir, rel.replace(/\.ts$/, ".js")), out.outputText, "utf8");
        }
        const req = createRequire(import.meta.url);
        return {
            gallup: req(path.join(tmpDir, "gallup-data.js")),
            alg: req(path.join(tmpDir, "team-algorithms.js")),
        };
    } finally {
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }
}

const { gallup, alg } = loadTsModules();
const DOMAIN_ORDER = ["executing", "influencing", "relationship_building", "strategic_thinking"];

const orderedTalents = [...gallup.GALLUP_TALENTS].sort((a, b) => {
    const da = DOMAIN_ORDER.indexOf(a.domain);
    const db = DOMAIN_ORDER.indexOf(b.domain);
    return da !== db ? da - db : a.code.localeCompare(b.code);
});

const talentCodes = orderedTalents.map((t) => t.code);
const talentDomainMap = Object.fromEntries(orderedTalents.map((t) => [t.code, t.domain]));
const talentsByDomain = Object.fromEntries(
    DOMAIN_ORDER.map((domain) => [
        domain,
        orderedTalents.filter((t) => t.domain === domain).map((t) => t.code),
    ]),
);

const existing = fs.existsSync(fixturePath)
    ? JSON.parse(fs.readFileSync(fixturePath, "utf8"))
    : {
          talent_score_cases: [],
          talent_buckets_cases: [],
          dominant_domain_cases: [],
          domain_specialist_cases: [],
          team_cases: [],
      };

// Build extra team cases required to cover geometric-mean ties, 15/16 boundary, Top-5-only, partial-10, and custom thresholds
function buildBoundary1516Team() {
    // 14 distinct talents (excluding the 4 tied talents below) get ranks 1..14 -> GMs 1..14
    const base14 = talentCodes
        .filter((c) => !["command", "strategic", "focus", "woo"].includes(c))
        .slice(0, 14);
    const m0 = {};
    const m1 = {};
    base14.forEach((code, idx) => {
        m0[code] = idx + 1;
        m1[code] = idx + 1;
    });
    // Rank 15/16 boundary:
    // - command (influencing, earlier in DOMAIN_ORDER+code): [9, 9, 25, 25] => exact GM = 15 (2 carriers <= 10)
    // - strategic (strategic_thinking, later): [3, 25, 27, 25] => exact GM = 15 (1 carrier <= 10)
    // Plus another exact tie at GM = 18 where V8 vs CPython libm flipped (ranks 17/18):
    // - focus (executing): [18] => GM = 18
    // - woo (influencing): [12, 27, 18] => GM = 18
    const m2 = { command: 9, strategic: 3, woo: 12 };
    const m3 = { command: 9, strategic: 25, woo: 27 };
    const m4 = { command: 25, strategic: 27, woo: 18, focus: 18 };
    const m5 = { command: 25, strategic: 25 };
    return [m0, m1, m2, m3, m4, m5];
}

function buildBoundary1516UlpFlipTeam() {
    // Direct V8 vs CPython ULP flip at the 15/16 boundary:
    // 14 talents (excluding command & strategic) at ranks 1..14 -> GMs 1..14
    // Then:
    // - command (influencing): [18] => exact GM = 18 (V8: 17.999999999999996, CPython: 17.999999999999996)
    // - strategic (strategic_thinking): [12, 27, 18] => exact GM = 18 (V8: 17.99999999999999, CPython: 18.000000000000004)
    const base14 = talentCodes
        .filter((c) => !["command", "strategic"].includes(c))
        .slice(0, 14);
    const m0 = {};
    const m1 = {};
    base14.forEach((code, idx) => {
        m0[code] = idx + 1;
        m1[code] = idx + 1;
    });
    const m2 = { strategic: 12 };
    const m3 = { strategic: 27 };
    const m4 = { command: 18, strategic: 18 };
    return [m0, m1, m2, m3, m4];
}

const extraTeamCaseInputs = [
    {
        name: "team_gm_exact_tie_repro",
        members_rank_maps: [{ learner: 3 }, { maximizer: 9, learner: 27 }],
        weakness_threshold: 0.3,
    },
    {
        name: "team_gm_tie_boundary_15_16_resilience",
        members_rank_maps: buildBoundary1516Team(),
        weakness_threshold: 0.3,
    },
    {
        name: "team_gm_tie_boundary_15_16_ulp_flip",
        members_rank_maps: buildBoundary1516UlpFlipTeam(),
        weakness_threshold: 0.3,
    },
    {
        name: "team_top5_only",
        members_rank_maps: [
            { achiever: 1, focus: 2, command: 3, empathy: 4, strategic: 5 },
            { arranger: 1, activator: 2, communication: 3, relator: 4, learner: 5 },
            { achiever: 2, discipline: 1, maximizer: 3, developer: 4, analytical: 5 },
            { responsibility: 1, belief: 2, woo: 3, harmony: 4, ideation: 5 },
        ],
        weakness_threshold: 0.3,
    },
    {
        name: "team_partial_10_talents",
        members_rank_maps: [
            Object.fromEntries(talentCodes.slice(0, 10).map((c, i) => [c, i + 1])),
            Object.fromEntries(talentCodes.slice(5, 15).map((c, i) => [c, i + 1])),
            Object.fromEntries(talentCodes.slice(10, 20).map((c, i) => [c, i + 1])),
        ],
        weakness_threshold: 0.3,
    },
    {
        name: "team_weakness_threshold_05",
        members_rank_maps: [
            Object.fromEntries(talentCodes.map((c, i) => [c, i + 1])),
            Object.fromEntries(talentCodes.map((c, i) => [c, i + 1])),
            Object.fromEntries(talentCodes.map((c, i) => [c, i + 1])),
            Object.fromEntries([...talentCodes].reverse().map((c, i) => [c, i + 1])),
            Object.fromEntries([...talentCodes].reverse().map((c, i) => [c, i + 1])),
        ],
        weakness_threshold: 0.5,
    },
];

const teamCasesMap = new Map();
for (const tc of existing.team_cases) {
    teamCasesMap.set(tc.name, {
        name: tc.name,
        members_rank_maps: tc.members_rank_maps,
        weakness_threshold: tc.weakness_threshold ?? 0.3,
    });
}
for (const tc of extraTeamCaseInputs) {
    teamCasesMap.set(tc.name, tc);
}

function computeTeamExpected(maps, threshold) {
    return {
        team_talent_ranks: alg.teamTalentRanks(maps, talentCodes),
        team_domain_scores: alg.teamDomainScores(maps, talentsByDomain),
        find_team_weaknesses: alg.findTeamWeaknesses(maps, talentCodes, threshold),
        find_spof: alg.findSPOF(maps, talentCodes),
        unique_contributions: alg.uniqueContributions(maps, talentCodes),
        complementary_pairs: alg.complementaryPairs(maps, talentCodes),
        team_resilience: alg.teamResilience(maps, talentCodes),
    };
}

const golden = {
    talent_codes: talentCodes,
    talent_domain_map: talentDomainMap,
    talents_by_domain: talentsByDomain,
    talent_score_cases: existing.talent_score_cases.map((tc) => ({
        rank: tc.rank,
        expected: alg.talentScore(tc.rank),
    })),
    talent_buckets_cases: existing.talent_buckets_cases.map((tc) => ({
        ranks: tc.ranks,
        expected: alg.talentBuckets(tc.ranks),
    })),
    dominant_domain_cases: existing.dominant_domain_cases.map((tc) => ({
        name: tc.name,
        person_talents: tc.person_talents,
        expected: alg.dominantDomain(tc.person_talents),
    })),
    domain_specialist_cases: existing.domain_specialist_cases.map((tc) => ({
        name: tc.name,
        member_rank_map: tc.member_rank_map,
        expected: alg.checkDomainSpecialist(tc.member_rank_map, talentCodes, talentDomainMap),
    })),
    team_cases: Array.from(teamCasesMap.values()).map((tc) => ({
        name: tc.name,
        members_rank_maps: tc.members_rank_maps,
        weakness_threshold: tc.weakness_threshold,
        expected: computeTeamExpected(tc.members_rank_maps, tc.weakness_threshold),
    })),
};

fs.mkdirSync(path.dirname(fixturePath), { recursive: true });
fs.writeFileSync(fixturePath, JSON.stringify(golden, null, 2) + "\n", "utf8");
console.log(
    `Generated ${fixturePath}: ${golden.talent_score_cases.length} score, ` +
        `${golden.talent_buckets_cases.length} bucket, ` +
        `${golden.dominant_domain_cases.length} dominantDomain, ` +
        `${golden.domain_specialist_cases.length} specialist, ` +
        `${golden.team_cases.length} team cases.`,
);
