"""Canonical team talent graph & analytics engine (1:1 port of frontend/lib/team-algorithms.ts).

All deterministic team calculations (SPOF, Resilience %, weaknesses, domain scores,
complementary pairs, unique contributions, domain specialists) live here as the
single backend source of truth, backed by shared TS<->Python golden fixtures.
"""
from __future__ import annotations

from functools import cmp_to_key
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence

from services.domains import DOMAIN_ORDER

MemberRankMap = Dict[str, int]


def js_round(value: float) -> int:
    """Round half-up toward +infinity, matching JavaScript Math.round."""
    return int(math.floor(value + 0.5))


def js_round_decimals(value: float, decimals: int) -> float:
    """Round to `decimals` decimal places using JS Math.round semantics."""
    factor = 10 ** decimals
    return math.floor(value * factor + 0.5) / factor


def _geometric_mean(values: Sequence[int]) -> float:
    if not values:
        return 0.0
    log_sum = sum(math.log(v) for v in values)
    return math.exp(log_sum / len(values))


def dominant_domain(person_talents: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Determine a person's dominant domain from their Top 5 talents.

    Tie-break rules:
      1. Most talents in Top 5
      2. Best (lowest) ranks lexicographically
      3. Canonical DOMAIN_ORDER index
    """
    grouped: Dict[str, List[int]] = {domain: [] for domain in DOMAIN_ORDER}
    for t in person_talents:
        rank = t.get("rank")
        domain = t.get("domain")
        if rank is not None and rank <= 5 and domain in grouped:
            grouped[domain].append(rank)

    for domain in DOMAIN_ORDER:
        grouped[domain].sort()

    top5_counts = {domain: len(grouped[domain]) for domain in DOMAIN_ORDER}
    top5_ranks_by_domain = {domain: list(grouped[domain]) for domain in DOMAIN_ORDER}

    best_domain = DOMAIN_ORDER[0]
    best_key: Optional[tuple] = None
    for idx, domain in enumerate(DOMAIN_ORDER):
        ranks = grouped[domain]
        key = (-len(ranks), tuple(ranks), idx)
        if best_key is None or key < best_key:
            best_key = key
            best_domain = domain

    return {
        "dominant_domain": best_domain,
        "top5_counts": top5_counts,
        "top5_ranks_by_domain": top5_ranks_by_domain,
    }


def talent_buckets(ranks: Iterable[int]) -> Dict[str, int]:
    """Categorise ranks into top_5, top_10, mid, and bottom_5 buckets."""
    result = {"top_5": 0, "top_10": 0, "mid": 0, "bottom_5": 0}
    for r in ranks:
        if 1 <= r <= 5:
            result["top_5"] += 1
        elif 6 <= r <= 10:
            result["top_10"] += 1
        elif 11 <= r <= 29:
            result["mid"] += 1
        elif 30 <= r <= 34:
            result["bottom_5"] += 1
    return result


def _is_int_rank(value: Any) -> bool:
    """Match JavaScript Number.isInteger semantics (e.g. both 3 and 3.0 count as integer)."""
    return (isinstance(value, int) and not isinstance(value, bool)) or (
        isinstance(value, float) and value.is_integer()
    )


def _compare_gm_items(a: Dict[str, Any], b: Dict[str, Any]) -> int:
    """Compare two talent-rank entries by exact geometric mean, breaking ties by idx."""
    if a["is_int"] and b["is_int"]:
        if a["count"] == b["count"]:
            if a["prod"] != b["prod"]:
                return -1 if a["prod"] < b["prod"] else 1
            return a["idx"] - b["idx"]
        g = math.gcd(a["count"], b["count"])
        lhs = a["prod"] ** (b["count"] // g)
        rhs = b["prod"] ** (a["count"] // g)
        if lhs != rhs:
            return -1 if lhs < rhs else 1
        return a["idx"] - b["idx"]
    if abs(a["gm"] - b["gm"]) >= 1e-9:
        return -1 if a["gm"] < b["gm"] else 1
    return a["idx"] - b["idx"]


def team_talent_ranks(
    members_rank_maps: Sequence[MemberRankMap],
    talent_codes: Sequence[str],
) -> List[Dict[str, Any]]:
    """Calculate team-level talent rankings using geometric mean (lower = stronger)."""
    if not members_rank_maps:
        return []

    scores: List[Dict[str, Any]] = []
    for idx, talent in enumerate(talent_codes):
        ranks = [
            m[talent]
            for m in members_rank_maps
            if m.get(talent) is not None and m[talent] >= 1
        ]
        if not ranks:
            continue

        gm = _geometric_mean(ranks)
        is_int = all(_is_int_rank(r) for r in ranks)
        prod = math.prod(int(r) for r in ranks) if is_int else 1
        avg_rank = sum(ranks) / len(ranks)
        scores.append(
            {
                "talent": talent,
                "idx": idx,
                "gm": gm,
                "count": len(ranks),
                "is_int": is_int,
                "prod": prod,
                "avg_rank": avg_rank,
                "buckets": talent_buckets(ranks),
            }
        )

    scores.sort(key=cmp_to_key(_compare_gm_items))

    return [
        {
            "talent": item["talent"],
            "geometric_mean": js_round_decimals(item["gm"], 2),
            "team_rank": idx + 1,
            "avg_rank": js_round_decimals(item["avg_rank"], 2),
            "buckets": item["buckets"],
        }
        for idx, item in enumerate(scores)
    ]


def talent_score(rank: int) -> float:
    """Convert a Gallup rank (1-34) to a weighted point score."""
    if rank <= 5:
        return float(10 - (rank - 1))
    if rank <= 10:
        return 5.0 - (rank - 6) * 0.8
    if rank <= 29:
        return 0.0
    return float(-(rank - 29))


def team_domain_scores(
    members_rank_maps: Sequence[MemberRankMap],
    talents_by_domain: Dict[str, Sequence[str]],
) -> List[Dict[str, Any]]:
    """Calculate weighted team domain strength scores and percentages."""
    if not members_rank_maps:
        return []

    results: List[Dict[str, Any]] = []
    for domain in DOMAIN_ORDER:
        codes = talents_by_domain.get(domain, ())
        total_score = 0.0
        for member_map in members_rank_maps:
            for talent in codes:
                rank = member_map.get(talent)
                if rank is not None:
                    total_score += talent_score(rank)

        max_possible = len(members_rank_maps) * sum(
            talent_score(min(i + 1, 5)) for i in range(len(codes))
        )
        results.append(
            {
                "domain": domain,
                "score": js_round_decimals(total_score, 1),
                "max_possible": js_round_decimals(max_possible, 1),
                "percentage": js_round((total_score / max_possible) * 100)
                if max_possible > 0
                else 0,
            }
        )

    return results


def find_team_weaknesses(
    members_rank_maps: Sequence[MemberRankMap],
    talent_codes: Sequence[str],
    threshold: float = 0.3,
    only_full_profiles: bool = False,
) -> List[Dict[str, Any]]:
    """Find talents appearing in Bottom 5 (rank 30-34) for >= threshold of team.

    When `only_full_profiles=True`, the denominator excludes Top-5-only / partial
    members who lack ranks >= 30 so they do not artificially dilute weakness rates.
    """
    effective_maps = (
        [m for m in members_rank_maps if any(r >= 30 for r in m.values())]
        if only_full_profiles
        else list(members_rank_maps)
    )
    total_members = len(effective_maps)
    if total_members == 0:
        return []

    weaknesses: List[Dict[str, Any]] = []
    for talent in talent_codes:
        bottom_count = sum(
            1
            for m in effective_maps
            if m.get(talent) is not None and m[talent] >= 30
        )
        if bottom_count / total_members >= threshold:
            weaknesses.append(
                {
                    "talent_code": talent,
                    "bottom_count": bottom_count,
                    "total_members": total_members,
                    "percentage": js_round((bottom_count / total_members) * 100),
                }
            )

    weaknesses.sort(key=lambda item: item["percentage"], reverse=True)
    return weaknesses


def find_spof(
    members_rank_maps: Sequence[MemberRankMap],
    talent_codes: Sequence[str],
) -> List[Dict[str, Any]]:
    """Detect talents held in Top 10 by exactly one team member."""
    spofs: List[Dict[str, Any]] = []
    for talent in talent_codes:
        carriers = [
            (idx, m[talent])
            for idx, m in enumerate(members_rank_maps)
            if m.get(talent) is not None and m[talent] <= 10
        ]
        if len(carriers) == 1:
            spofs.append(
                {
                    "talent_code": talent,
                    "member_index": carriers[0][0],
                    "member_rank": carriers[0][1],
                }
            )

    spofs.sort(key=lambda item: item["member_rank"])
    return spofs


def check_domain_specialist(
    member_rank_map: MemberRankMap,
    talent_codes: Sequence[str],
    talent_domain_map: Dict[str, str],
) -> Dict[str, Any]:
    """Check if a member has >= 4 of their Top 5 talents in a single domain."""
    top5 = sorted(
        (t for t in talent_codes if member_rank_map.get(t) is not None),
        key=lambda t: member_rank_map[t],
    )[:5]

    domain_counts: Dict[str, int] = {domain: 0 for domain in DOMAIN_ORDER}
    for talent in top5:
        domain = talent_domain_map.get(talent)
        if domain in domain_counts:
            domain_counts[domain] += 1

    best_domain = DOMAIN_ORDER[0]
    best_count = -1
    for domain in DOMAIN_ORDER:
        cnt = domain_counts[domain]
        if cnt > best_count:
            best_count = cnt
            best_domain = domain

    is_specialist = best_count >= 4
    return {
        "is_specialist": is_specialist,
        "specialist_domain": best_domain if is_specialist else None,
        "count": best_count,
    }


def unique_contributions(
    members_rank_maps: Sequence[MemberRankMap],
    talent_codes: Sequence[str],
) -> List[Dict[str, Any]]:
    """Talents each member holds in Top 10 that no other member has in Top 15."""
    results: List[Dict[str, Any]] = []
    for i, member_map in enumerate(members_rank_maps):
        talents: List[Dict[str, Any]] = []
        for talent in talent_codes:
            rank = member_map.get(talent)
            if rank is None or rank > 10:
                continue
            someone_else_has_it = any(
                j != i and other.get(talent) is not None and other[talent] <= 15
                for j, other in enumerate(members_rank_maps)
            )
            if not someone_else_has_it:
                talents.append({"talent_code": talent, "rank": rank})
        talents.sort(key=lambda item: item["rank"])
        results.append({"member_index": i, "talents": talents})
    return results


def complementary_pairs(
    members_rank_maps: Sequence[MemberRankMap],
    talent_codes: Sequence[str],
) -> List[Dict[str, Any]]:
    """Pairs of members where one's Top 10 covers the other's Bottom 5 (>= 30)."""
    results: List[Dict[str, Any]] = []
    n = len(members_rank_maps)
    for a in range(n):
        for b in range(a + 1, n):
            a_covers_b: List[Dict[str, Any]] = []
            b_covers_a: List[Dict[str, Any]] = []
            for talent in talent_codes:
                ra = members_rank_maps[a].get(talent)
                rb = members_rank_maps[b].get(talent)
                if ra is None or rb is None:
                    continue
                if ra <= 10 and rb >= 30:
                    a_covers_b.append(
                        {"talent_code": talent, "covering_rank": ra, "covered_rank": rb}
                    )
                if rb <= 10 and ra >= 30:
                    b_covers_a.append(
                        {"talent_code": talent, "covering_rank": rb, "covered_rank": ra}
                    )
            strength = len(a_covers_b) + len(b_covers_a)
            if strength > 0:
                results.append(
                    {
                        "member_a": a,
                        "member_b": b,
                        "a_covers_b": a_covers_b,
                        "b_covers_a": b_covers_a,
                        "strength": strength,
                    }
                )

    results.sort(key=lambda item: item["strength"], reverse=True)
    return results


def team_resilience(
    members_rank_maps: Sequence[MemberRankMap],
    talent_codes: Sequence[str],
) -> Dict[str, Any]:
    """Share of team Top 15 talents carried by >= 2 members in their personal Top 10."""
    team_top15 = [
        tr for tr in team_talent_ranks(members_rank_maps, talent_codes) if tr["team_rank"] <= 15
    ]
    covered_count = 0
    for tr in team_top15:
        code = tr["talent"]
        carriers = sum(
            1
            for m in members_rank_maps
            if m.get(code) is not None and m[code] <= 10
        )
        if carriers >= 2:
            covered_count += 1

    total_count = len(team_top15)
    return {
        "percentage": js_round((covered_count / total_count) * 100)
        if total_count > 0
        else 0,
        "covered_count": covered_count,
        "total_count": total_count,
    }


def classify_profile_completeness(rank_map: MemberRankMap) -> str:
    """Classify a member's Gallup profile: full_34, top_5, partial, or empty."""
    if not rank_map:
        return "empty"
    ranks = list(rank_map.values())
    if len(ranks) >= 30 or any(r >= 30 for r in ranks):
        return "full_34"
    if len(ranks) <= 5 and max(ranks) <= 5:
        return "top_5"
    return "partial"


def canonical_talent_catalog(talents: Sequence[Any]) -> tuple[List[str], Dict[str, str], Dict[str, List[str]]]:
    """Build deterministic `(talent_codes, talent_domain_map, talents_by_domain)` ordered by DOMAIN_ORDER + code."""
    domain_index = {domain: idx for idx, domain in enumerate(DOMAIN_ORDER)}
    ordered = sorted(
        talents,
        key=lambda t: (
            domain_index.get(t.domain.value if hasattr(t.domain, "value") else t.domain, len(DOMAIN_ORDER)),
            t.code,
        ),
    )
    talent_codes: List[str] = []
    talent_domain_map: Dict[str, str] = {}
    talents_by_domain: Dict[str, List[str]] = {domain: [] for domain in DOMAIN_ORDER}

    for t in ordered:
        domain = t.domain.value if hasattr(t.domain, "value") else str(t.domain)
        talent_codes.append(t.code)
        talent_domain_map[t.code] = domain
        if domain in talents_by_domain:
            talents_by_domain[domain].append(t.code)

    return talent_codes, talent_domain_map, talents_by_domain


def compute_team_intelligence(
    members: Sequence[Any],
    all_talents: Sequence[Any],
    *,
    weakness_threshold: float = 0.3,
) -> Dict[str, Any]:
    """Compute full deterministic team intelligence payload from ORM members & talent catalog."""
    talent_codes, talent_domain_map, talents_by_domain = canonical_talent_catalog(all_talents)
    sorted_members = sorted(members, key=lambda m: m.id)

    members_rank_maps: List[MemberRankMap] = []
    person_talents_list: List[List[Dict[str, Any]]] = []
    profile_types: List[str] = []

    for member in sorted_members:
        rank_map: MemberRankMap = {}
        person_talents: List[Dict[str, Any]] = []
        for ut in getattr(member, "user_talents", []):
            talent = getattr(ut, "talent", None)
            if not talent:
                continue
            code = talent.code
            domain = talent.domain.value if hasattr(talent.domain, "value") else str(talent.domain)
            rank_map[code] = ut.rank
            person_talents.append({"talent": code, "rank": ut.rank, "domain": domain})
        members_rank_maps.append(rank_map)
        person_talents_list.append(person_talents)
        profile_types.append(classify_profile_completeness(rank_map))

    full_34_count = sum(1 for pt in profile_types if pt == "full_34")
    top5_only_count = sum(1 for pt in profile_types if pt == "top_5")

    # Exclude empty profiles (e.g. pending ghosts without imported talents) from team analytics
    active_indices = [idx for idx, pt in enumerate(profile_types) if pt != "empty"]
    active_rank_maps = [members_rank_maps[idx] for idx in active_indices]
    active_to_sorted = {active_pos: sorted_idx for active_pos, sorted_idx in enumerate(active_indices)}
    sorted_to_active = {sorted_idx: active_pos for active_pos, sorted_idx in enumerate(active_indices)}

    spofs = find_spof(active_rank_maps, talent_codes)
    pairs = complementary_pairs(active_rank_maps, talent_codes)
    uniques = unique_contributions(active_rank_maps, talent_codes)

    empty_top5_counts = {domain: 0 for domain in DOMAIN_ORDER}
    empty_specialist = {"is_specialist": False, "specialist_domain": None, "count": 0}

    member_summaries: List[Dict[str, Any]] = []
    for idx, member in enumerate(sorted_members):
        if profile_types[idx] == "empty":
            member_summaries.append(
                {
                    "user_id": member.id,
                    "full_name": member.full_name,
                    "profile_type": "empty",
                    "dominant_domain": None,
                    "top5_counts": dict(empty_top5_counts),
                    "domain_specialist": dict(empty_specialist),
                    "unique_contributions": [],
                }
            )
            continue

        dom = dominant_domain(person_talents_list[idx])
        spec = check_domain_specialist(members_rank_maps[idx], talent_codes, talent_domain_map)
        active_pos = sorted_to_active[idx]
        member_summaries.append(
            {
                "user_id": member.id,
                "full_name": member.full_name,
                "profile_type": profile_types[idx],
                "dominant_domain": dom["dominant_domain"],
                "top5_counts": dom["top5_counts"],
                "domain_specialist": spec,
                "unique_contributions": uniques[active_pos]["talents"],
            }
        )

    spof_payload = [
        {
            "talent_code": s["talent_code"],
            "user_id": sorted_members[active_to_sorted[s["member_index"]]].id,
            "full_name": sorted_members[active_to_sorted[s["member_index"]]].full_name,
            "member_rank": s["member_rank"],
        }
        for s in spofs
    ]

    pairs_payload = [
        {
            "member_a_id": sorted_members[active_to_sorted[p["member_a"]]].id,
            "member_a_name": sorted_members[active_to_sorted[p["member_a"]]].full_name,
            "member_b_id": sorted_members[active_to_sorted[p["member_b"]]].id,
            "member_b_name": sorted_members[active_to_sorted[p["member_b"]]].full_name,
            "a_covers_b": p["a_covers_b"],
            "b_covers_a": p["b_covers_a"],
            "strength": p["strength"],
        }
        for p in pairs
    ]

    return {
        "member_count": len(sorted_members),
        "analyzed_member_count": len(active_rank_maps),
        "full_34_member_count": full_34_count,
        "top5_only_member_count": top5_only_count,
        "domain_scores": team_domain_scores(active_rank_maps, talents_by_domain),
        "talent_ranks": team_talent_ranks(active_rank_maps, talent_codes),
        "weaknesses": find_team_weaknesses(
            active_rank_maps,
            talent_codes,
            threshold=weakness_threshold,
            only_full_profiles=True,
        ),
        "spof": spof_payload,
        "complementary_pairs": pairs_payload,
        "resilience": team_resilience(active_rank_maps, talent_codes),
        "members": member_summaries,
    }
