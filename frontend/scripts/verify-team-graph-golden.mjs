import assert from "node:assert/strict";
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

function loadTeamAlgorithms() {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "tp-team-alg-"));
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
        return req(path.join(tmpDir, "team-algorithms.js"));
    } finally {
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }
}

const alg = loadTeamAlgorithms();
const golden = JSON.parse(fs.readFileSync(fixturePath, "utf8"));

const { talent_codes, talent_domain_map, talents_by_domain } = golden;

// 1. talentScore
for (const tc of golden.talent_score_cases) {
    assert.equal(alg.talentScore(tc.rank), tc.expected, `talentScore(${tc.rank})`);
}

// 2. talentBuckets
for (const tc of golden.talent_buckets_cases) {
    assert.deepEqual(alg.talentBuckets(tc.ranks), tc.expected, `talentBuckets(${JSON.stringify(tc.ranks)})`);
}

// 3. dominantDomain
for (const tc of golden.dominant_domain_cases) {
    const actual = alg.dominantDomain(tc.person_talents);
    assert.deepEqual(actual, tc.expected, `dominantDomain(${tc.name})`);
}

// 4. checkDomainSpecialist
for (const tc of golden.domain_specialist_cases) {
    const actual = alg.checkDomainSpecialist(tc.member_rank_map, talent_codes, talent_domain_map);
    assert.deepEqual(actual, tc.expected, `checkDomainSpecialist(${tc.name})`);
}

// 5. Team-level algorithms
for (const tc of golden.team_cases) {
    const maps = tc.members_rank_maps;
    assert.deepEqual(
        alg.teamTalentRanks(maps, talent_codes),
        tc.expected.team_talent_ranks,
        `teamTalentRanks(${tc.name})`,
    );
    assert.deepEqual(
        alg.teamDomainScores(maps, talents_by_domain),
        tc.expected.team_domain_scores,
        `teamDomainScores(${tc.name})`,
    );
    assert.deepEqual(
        alg.findTeamWeaknesses(maps, talent_codes, tc.weakness_threshold ?? 0.3),
        tc.expected.find_team_weaknesses,
        `findTeamWeaknesses(${tc.name})`,
    );
    assert.deepEqual(
        alg.findSPOF(maps, talent_codes),
        tc.expected.find_spof,
        `findSPOF(${tc.name})`,
    );
    assert.deepEqual(
        alg.uniqueContributions(maps, talent_codes),
        tc.expected.unique_contributions,
        `uniqueContributions(${tc.name})`,
    );
    assert.deepEqual(
        alg.complementaryPairs(maps, talent_codes),
        tc.expected.complementary_pairs,
        `complementaryPairs(${tc.name})`,
    );
    assert.deepEqual(
        alg.teamResilience(maps, talent_codes),
        tc.expected.team_resilience,
        `teamResilience(${tc.name})`,
    );
}

console.log(
    `TS golden verification PASSED: ${golden.talent_score_cases.length} score, ` +
    `${golden.talent_buckets_cases.length} bucket, ` +
    `${golden.dominant_domain_cases.length} dominantDomain, ` +
    `${golden.domain_specialist_cases.length} specialist, ` +
    `${golden.team_cases.length} team cases.`,
);
