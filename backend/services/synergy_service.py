"""Synergy verdict for a pair of talent profiles — pure functions, no DB access.

A pair has synergy when together they cover more than the stronger of the two
covers alone (gain) and share enough common ground to make use of it.
"""
from __future__ import annotations

from services.domains import DOMAIN_ORDER

TOP_N = 15
DOMAIN_CAP = 30  # 25% of the profile weight (120), an even share of four domains
THRESHOLD = 50  # percentile of an average random pair
LEAD_DIFFERENCE = 10
GAP_BELOW = 15

# Mid-rank percentiles from 500,000 random Top 15 pairs; index is the raw value.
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


def insufficient_data() -> dict:
    """Result for a pair where either profile lacks a complete Top 15."""
    return {"verdict": "insufficient_data", "common_ground": None, "gain": None, "domains": []}


def _weights(talents: list[dict]) -> dict[str, int]:
    return {t["code"]: TOP_N + 1 - t["rank"] for t in talents}


def _domain_weights(talents: list[dict]) -> dict[str, int]:
    raw = dict.fromkeys(DOMAIN_ORDER, 0)
    for t in talents:
        raw[t["domain"]] += TOP_N + 1 - t["rank"]
    return raw


def _percentile(table: list[int], value: int) -> int:
    return table[value] if value < len(table) else 100


def evaluate_synergy(talents_a: list[dict], talents_b: list[dict]) -> dict:
    """Return the synergy verdict, both percentiles and per-domain reasons."""
    complete = list(range(1, TOP_N + 1))
    for talents in (talents_a, talents_b):
        if sorted(t["rank"] for t in talents) != complete:
            return insufficient_data()

    weights_a, weights_b = _weights(talents_a), _weights(talents_b)
    common_raw = sum(min(weights_a[c], weights_b[c]) for c in weights_a.keys() & weights_b.keys())

    raw_a, raw_b = _domain_weights(talents_a), _domain_weights(talents_b)
    level_a = {d: min(DOMAIN_CAP, raw_a[d]) for d in DOMAIN_ORDER}
    level_b = {d: min(DOMAIN_CAP, raw_b[d]) for d in DOMAIN_ORDER}
    gain_raw = sum(max(level_a[d], level_b[d]) for d in DOMAIN_ORDER) - max(
        sum(level_a.values()), sum(level_b.values())
    )

    common_ground = _percentile(COMMON_PERCENTILES, common_raw)
    gain = _percentile(GAIN_PERCENTILES, gain_raw)
    if gain >= THRESHOLD:
        verdict = "synergy" if common_ground >= THRESHOLD else "potential"
    else:
        verdict = "alignment" if common_ground >= THRESHOLD else "neutral"

    domains = []
    for d in DOMAIN_ORDER:
        gap = raw_a[d] < GAP_BELOW and raw_b[d] < GAP_BELOW
        lead = None
        if gap:
            pass  # neither person covers the domain, so nobody strengthens it
        elif level_a[d] - level_b[d] >= LEAD_DIFFERENCE:
            lead = "a"
        elif level_b[d] - level_a[d] >= LEAD_DIFFERENCE:
            lead = "b"
        domains.append({"domain": d, "lead": lead, "gap": gap})

    return {"verdict": verdict, "common_ground": common_ground, "gain": gain, "domains": domains}
