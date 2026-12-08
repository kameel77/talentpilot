"""Utilities for extracting Gallup talent rankings from PDF reports."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

import pdfplumber

from services.talent_name_mapper import map_talent_name_to_code

logger = logging.getLogger(__name__)

RESULT_KEYWORDS = (
    "cliftonstrengths",
    "top 5",
    "top 10",
    "twoje talenty",
    "talenty",
    "strengths",
    "results",
    "your cliftonstrengths 34 results",
    "wyniki cliftonstrengths",
)

RANKED_TALENT_PATTERN = re.compile(
    r"(?m)^\s*(\d{1,2})\s*[.\-:)]+\s*([A-Za-zÀ-ÖØ-öø-ÿąćęłńóśźżĄĆĘŁŃÓŚŹŻ’’\- ]{2,})"
)

# Gallup section headers that pdfplumber may merge onto the same line as rank 1/11
# due to multi-column layout on the results page.
_SECTION_HEADERS = re.compile(
    r"\b(STRENGTHEN|NAVIGATE|WZMACNIAJ|KIERUJ)\b",
    re.IGNORECASE,
)


def _preprocess_text(text: str) -> str:
    """Replace known Gallup section headers with newlines.

    pdfplumber.extract_text() sorts glyphs by Y-position, so a section header
    like ‘STRENGTHEN’ (left-column) can land on the same output line as
    ‘1. Learner’ (also left-column but slightly lower). That prefix breaks the
    line-anchored regex. Replacing headers with newlines restores the anchor.
    """
    return _SECTION_HEADERS.sub("\n", text)


@dataclass(frozen=True)
class GallupPersonInfo:
    """First name / last name extracted from the Gallup PDF header."""
    first_name: Optional[str] = None
    last_name: Optional[str] = None


# Pattern for the name header line.
# Gallup always prints the person's name in ALL-CAPS on the very first line
# of page 0, optionally followed by ` | DD-MM-YYYY`.
_NAME_HEADER_PATTERN = re.compile(
    r"^([A-ZÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż\s\-']+?)\s*(?:\|.*)?$"
)


def extract_person_name(pages_text: List[str]) -> GallupPersonInfo:
    """Extract first name and last name from the first page header.

    Gallup PDF reports always place the person's name (ALL-CAPS) on the
    first non-empty line of the first page.  Formats seen in the wild:

    * ``KAMIL TONKOWICZ | 04-03-2021``
    * ``JOANNA TONKOWICZ | 05-02-2025``
    * ``ANNA MRÓZ|03-06-2026``       (no spaces around pipe)
    * ``DONALD CLIFTON``              (no date at all)
    """
    if not pages_text or not pages_text[0]:
        return GallupPersonInfo()

    first_page = pages_text[0]
    for line in first_page.split("\n"):
        line = line.strip()
        if not line:
            continue

        m = _NAME_HEADER_PATTERN.match(line)
        if m:
            raw_name = m.group(1).strip()
            if not raw_name:
                break  # fall through to empty result

            parts = raw_name.split()
            if len(parts) == 1:
                # Only one word — treat as first name
                return GallupPersonInfo(first_name=parts[0].title())
            else:
                # Last word = last name, everything before = first name(s)
                first = " ".join(parts[:-1]).title()
                last = parts[-1].title()
                return GallupPersonInfo(first_name=first, last_name=last)

        # First non-empty line didn't match — stop looking
        break

    return GallupPersonInfo()


@dataclass(frozen=True)
class GallupPageMatch:
    index: int
    text: str
    rank_count: int
    keyword_hits: int


def extract_pdf_pages_text(pdf_path: str) -> List[str]:
    """Extract text from every page of a PDF. Falls back to OCR if needed."""
    pages: List[str] = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                # If page has no text, it might be scanned
                if not text or len(text.strip()) < 10:
                    # TODO: Implement OCR fallback with pytesseract
                    # For now, we skip or log
                    pages.append("")
                else:
                    pages.append(text)
    except Exception as e:
        logger.warning("Error reading PDF: %s", type(e).__name__)
        return []
    return pages


def _count_keyword_hits(text: str, keywords: Iterable[str]) -> int:
    lowered = text.lower()
    return sum(1 for keyword in keywords if keyword in lowered)


def find_results_page(pages_text: List[str], keywords: Iterable[str] = RESULT_KEYWORDS) -> Optional[GallupPageMatch]:
    """Find the most likely results page based on keywords and ranking patterns."""
    candidates: List[GallupPageMatch] = []
    for index, text in enumerate(pages_text):
        if not text:
            continue
        rank_count = len(RANKED_TALENT_PATTERN.findall(text))
        keyword_hits = _count_keyword_hits(text, keywords)
        if rank_count > 0 or keyword_hits > 0:
            candidates.append(
                GallupPageMatch(
                    index=index,
                    text=text,
                    rank_count=rank_count,
                    keyword_hits=keyword_hits,
                )
            )

    if not candidates:
        logger.debug("[PDF Parser] No results page candidates found")
        return None

    # Sort by rank_count (primary) and keyword_hits (secondary)
    best = max(
        candidates,
        key=lambda match: (match.rank_count, match.keyword_hits),
    )
    logger.debug(
        "[PDF Parser] Selected page %s with %s talent matches, %s keyword hits",
        best.index,
        best.rank_count,
        best.keyword_hits,
    )
    return best


def extract_ranked_talents(text: str) -> Dict[str, int]:
    """Extract talent codes with their ranking numbers from text."""
    results: Dict[str, int] = {}
    text = _preprocess_text(text)
    matches = RANKED_TALENT_PATTERN.findall(text)

    logger.debug("[PDF Parser] Found %s ranking matches in text", len(matches))

    for rank_str, raw_name in matches:
        rank = int(rank_str)
        if rank < 1 or rank > 34:
            continue

        name = clean_talent_name(raw_name)
        if not name:
            continue

        talent_code = map_talent_name_to_code(name)
        if talent_code:
            results[talent_code] = rank
        else:
            logger.debug("[PDF Parser] Could not map talent at rank=%s", rank)

    logger.debug("[PDF Parser] Mapped %s talents", len(results))
    return results


def clean_talent_name(raw_name: str) -> str:
    """Clean extracted talent names by removing known trailing phrases."""
    cleaned_name = raw_name
    unwanted_suffixes = [
        "How do I manage my weaknesses",
        "If you answered yes to any of these questions",
        "weaknesses",
        "CliftonStrengths themes might prevent you from maximizing your potential",
        "Focusing on your CliftonStrengths doesn't mean you can ignore your",
        "To identify potential weaknesses",
        "Słabe strony",
        "Jak zarządzać słabymi stronami",
    ]

    unwanted_suffixes.sort(key=len, reverse=True)
    for suffix in unwanted_suffixes:
        pattern = re.compile(r"\s+" + re.escape(suffix) + r"(?:[.\s]*)$", re.IGNORECASE)
        cleaned_name = pattern.sub("", cleaned_name).strip()

    # Strip trailing concatenated text from PDF two-column layout.
    # E.g., "Bliskość SkupieniesięnacechachCliftonStrengths..." -> "Bliskość"
    # Heuristic: if a word boundary is followed by a very long word (>15 chars)
    # that looks like concatenated text, take only the first word(s).
    parts = cleaned_name.split()
    if len(parts) > 1:
        # Check if any part (after the first) is a long concatenated string
        cleaned_parts = [parts[0]]
        for part in parts[1:]:
            # Long words without natural breaks are likely PDF artifacts
            if len(part) > 7:
                break
            cleaned_parts.append(part)
        cleaned_name = " ".join(cleaned_parts)

    return re.sub(r"\s+", " ", cleaned_name).strip(" .-–—:\t")


def extract_gallup_rankings(pdf_path: str) -> Tuple[Dict[str, int], Optional[int], GallupPersonInfo]:
    """Extract Gallup rankings JSON and person info; return (rankings, page_index, person_info)."""
    pages_text = extract_pdf_pages_text(pdf_path)
    person_info = extract_person_name(pages_text)
    match = find_results_page(pages_text)
    if not match:
        return {}, None, person_info
    return extract_ranked_talents(match.text), match.index, person_info


def dump_rankings_json(rankings: Dict[str, int]) -> str:
    """Serialize rankings to JSON string."""
    return json.dumps(rankings, ensure_ascii=False, indent=2, sort_keys=True)
