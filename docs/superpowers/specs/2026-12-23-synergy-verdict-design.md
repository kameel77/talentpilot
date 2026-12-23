# Synergy Verdict: replacing the 1:1 synergy score

**Date:** 2026-12-23
**Status:** Approved 2026-12-23
**Scope:** 1:1 comparison page and synergy tip. No DB migration.

## Problem

`_synergy_score()` in `backend/services/compare_service.py` returns one 0-100 number that barely discriminates. In a simulation of 100,000 random talent pairs the mean was 88 and 99.6% of pairs were labelled "High synergy". It also mostly rewards similarity, which is not synergy.

## Definition

> A pair has synergy when together they cover more than the stronger of the two covers alone, **and** they share enough common ground to make use of it.

Two independent questions, four verdicts:

| | Gain ≥ 50 | Gain < 50 |
|---|---|---|
| **Common ground ≥ 50** | `synergy` | `alignment` |
| **Common ground < 50** | `potential` | `neutral` |

A fifth value, `insufficient_data`, applies when either profile lacks a complete Top 15.

There is no combined number. A single sum would hide which of the two conditions is missing.

## Algorithm

Input: both Top 15 lists. The weight of a talent is `16 - rank` (#1 = 15, #15 = 1), so a profile sums to 120. All arithmetic is on integers.

**Eligibility.** Each profile must have exactly ranks 1..15 after the existing `rank <= 15` filter. Otherwise return `insufficient_data`. Top 5 profiles are a supported import, so this is a normal state, not an error.

**Common ground (0-120).** For every shared talent take the lower of the two weights, then sum.

**Gain (0-120).**

1. `raw[d]` = sum of the person's weights in domain `d`.
2. `level[d] = min(30, raw[d])`. 30 is 25% of the profile, i.e. an even share of four domains.
3. `gain = sum_d max(level_a[d], level_b[d]) - max(sum(level_a), sum(level_b))`.

**Percentiles.** Convert each raw value with a lookup table; values past the end of a table map to 100. 50 means an average random pair.

```python
COMMON_PERCENTILES = [
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 3, 4, 5, 6, 8, 9, 11,
    13, 15, 17, 20, 23, 26, 29, 32, 35, 39, 42, 46, 49, 53, 57, 60, 63, 67, 70,
    73, 76, 78, 81, 83, 85, 87, 89, 90, 92, 93, 94, 95, 96, 96, 97, 98, 98, 98,
    99, 99, 99, 99, 100,
]
GAIN_PERCENTILES = [
    5, 12, 16, 21, 26, 31, 36, 42, 47, 53, 58, 63, 68, 72, 77, 80, 84, 87, 89,
    92, 93, 95, 96, 97, 98, 98, 99, 99, 99, 100,
]
```

The tables are mid-rank percentiles from 500,000 pairs of uniformly random Top 15 lists (seed 20261223), with domain sizes 9 executing, 8 influencing, 9 relationship building, 8 strategic thinking. The 50 threshold therefore falls at common ground ≥ 37 and gain ≥ 9.

**Reasons per domain.**

- `lead`: `"a"` if `level_a - level_b >= 10`, `"b"` if `level_b - level_a >= 10`, otherwise `null`.
- `gap`: `true` if both `raw_a` and `raw_b` are below 15. A gap domain always has `lead: null`. About 5% of random pairs have at least one gap.

The result must be symmetric: swapping A and B gives the same verdict and percentiles, with `lead` mirrored.

### Expected distribution on random pairs

synergy 21.6%, alignment 27.2%, potential 28.5%, neutral 22.8%.

## Backend

**New `backend/services/synergy_service.py`**: a pure function, no DB access.

```python
def evaluate_synergy(talents_a: list[dict], talents_b: list[dict]) -> dict
```

It takes the dicts returned by `get_user_talents_for_compare()` (`code`, `domain`, `rank`).

**`compare_service.py`**: delete `_synergy_score()`. `compare_users()` returns `synergy` instead of `synergy_score`.

**`schemas.py`**: replace `synergy_score` in `CompareResponse` and `SynergyTipResponse`.

```python
class SynergyDomain(BaseModel):
    domain: str
    lead: Optional[Literal["a", "b"]] = None
    gap: bool = False

class SynergyResult(BaseModel):
    verdict: Literal["synergy", "alignment", "potential", "neutral", "insufficient_data"]
    common_ground: Optional[int] = None  # percentile 0-100
    gain: Optional[int] = None           # percentile 0-100
    domains: List[SynergyDomain] = []
```

For `insufficient_data` both percentiles are `null` and `domains` is empty. `CompareResponse.synergy` is required. `SynergyTipResponse.synergy` defaults to `insufficient_data`.

**`tips_service.py` and `routers/tips.py`**: pass `synergy` through where `synergy_score` is passed today, including the "not ready" fallback in both the sync and SSE paths. The LLM prompt does not use the score today and stays unchanged.

`synergy_score` is removed, not kept alongside. Its only in-repo consumers are the two pages below, and it is not part of the external API.

## Frontend

**`lib/api.ts`**: add `SynergyResult`; replace `synergy_score` in both response types.

**Compare page**: replace `SynergyGauge` with a verdict card containing:

1. Verdict name and one-sentence explanation.
2. Two labelled bars, "Complementing each other" and "Common ground", with a marker at 50 for an average pair.
3. Up to four reason lines: domain leads by person name, then shared gaps. Strongest shared talents are already listed in the section below, so they are not repeated.
4. A permanent note on what the result means.

For `insufficient_data` show only the explanation, without bars. The rest of the page still renders.

Verdicts must be distinguishable without colour (name and icon). Do not use red: no verdict is a negative judgement of a relationship.

**Tips page**: `synergyGuideSubtitle` shows only the verdict name instead of "Synergy: {score}/100".

### Copy

| Key | PL | EN |
|---|---|---|
| `synergy` | Synergia | Synergy |
| `synergyDesc` | Uzupełniacie się i macie wspólny grunt, żeby z tego skorzystać. | You complement each other and share the common ground to make use of it. |
| `alignment` | Zgodność | Alignment |
| `alignmentDesc` | Łatwo o porozumienie, ale wnosicie podobne mocne strony. Ustalcie podział ról. | Understanding comes easily, but you bring similar strengths. Agree who does what. |
| `potential` | Potencjał | Potential |
| `potentialDesc` | Dużo możecie sobie dać, ale działacie inaczej. Ustalcie zasady współpracy. | You have a lot to offer each other but work differently. Agree on how you will work together. |
| `neutral` | Brak wyraźnej synergii | No clear synergy |
| `neutralDesc` | Same talenty nie wskazują przewagi tej pary. Więcej zależy od ról i celu. | Talents alone show no particular advantage. Roles and goals matter more here. |
| `insufficient_data` | Za mało danych | Not enough data |
| `insufficientDataDesc` | Do oceny potrzebne jest pełne Top 15 obu osób. | Both people need a complete Top 15. |
| `gainLabel` | Uzupełnianie się | Complementing each other |
| `commonGroundLabel` | Wspólny grunt | Common ground |
| `averagePair` | przeciętna para | average pair |
| `leadReason` | {name} wzmacnia parę w domenie: {domain} | {name} strengthens the pair in {domain} |
| `gapReason` | Wspólna luka: {domain} | Shared gap: {domain} |
| `synergyNote` | To wskazówka do rozmowy oparta na talentach, a nie ocena relacji ani prognoza wyników. | A talent-based conversation starter, not a rating of the relationship or a performance forecast. |

Three existing texts equate few shared talents with complementarity, which contradicts this definition:

- `compare.noSharedTalents` and `tips.noSharedTalents`: PL "Brak wspólnych talentów w Top 15. Warto świadomie poznać swoje style pracy." / EN "No shared talents in the Top 15. Take time to learn each other's working styles."
- `COLLABORATION_TIPS_PL["few_shared"]`: "Mało wspólnych talentów: inwestujcie czas w zrozumienie perspektywy partnera."

Remove translation keys left unused by the change: `highSynergy`, `mediumSynergy`, `lowSynergy`, `points`.

## Tests

New `backend/tests/test_synergy_service.py`. Talents are written as domain letter plus index (E 0-8, I 0-7, R 0-8, S 0-7), listed from rank 1 to 15.

| Case | A | B | Common raw / pct | Gain raw / pct | Verdict |
|---|---|---|---|---|---|
| Synergy | R0-2 E0-4 S0-2 R3-4 I0-1 | R0-2 I0-4 S0-2 R3-4 E0-1 | 73 / 100 | 27 / 99 | `synergy` |
| Identical | E0-3 S0-3 R0-3 I0-2 | same as A | 120 / 100 | 0 / 5 | `alignment` |
| Same domains | E0-4 S0-3 E5-8 S4-5 | S4-7 E5-8 S0-3 E0-2 | 49 / 87 | 0 / 5 | `alignment` |
| Opposite | E0-8 S0-5 | I0-7 R0-6 | 0 / 0 | 51 / 100 | `potential` |
| Neutral | E0-2 I0-2 R0-2 S0-2 E3-5 | E6-8 I4-6 R4-6 S4-6 I7 R7-8 | 0 / 0 | 0 / 5 | `neutral` |

Also cover:

- Swapping A and B in every case above.
- Top 5 only, 14 talents, a missing rank and an empty profile: `insufficient_data`.
- `lead` at a difference of 9 and 10; `gap` at raw 14 and 15.
- Compare endpoint and both tip endpoints return `synergy` and no `synergy_score`, including the "not ready" path.

Frontend: lint, production build, and a browser check in PL and EN of all five verdicts, on desktop and mobile widths.

## Acceptance criteria

1. All cases above pass and the existing backend suite has no new failures.
2. No reference to `synergy_score` remains in `backend/` or `frontend/`.
3. The compare page shows a verdict, its explanation and reasons, and no 0-100 synergy number.
4. A Top 5 profile produces "Not enough data" rather than an error or a misleading verdict.

## Validation before promotion to production

The 25% domain share, the 50 threshold and the random-pair baseline are assumptions, not validated psychometrics. Real profiles are not uniformly random.

A coach labels 20-30 known pairs with one of the four verdicts without seeing the algorithm's output. Proposed bar: at least 60% exact agreement (choosing the most common of four verdicts at random gives roughly 25-30%), and no systematic confusion of `synergy` with `neutral`. If it is not met, adjust thresholds or definitions before release. Record only aggregate results in the repo, never names or profiles.

## Out of scope

- Reusing `complementary_pairs()` from the team view (one person's Top 10 covers the other's Bottom 5). It would reveal a person's lowest talents on a page that currently shows only the Top 15. This needs a separate privacy decision.
- Goal-specific synergy ("synergy for what?").
- Passing the verdict to the LLM prompt.
- Translating `COLLABORATION_TIPS_PL`, which is shown in Polish to English users today.
