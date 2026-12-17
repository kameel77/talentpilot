#!/usr/bin/env python3
"""
Generator gotowego pakietu pilotażowego dla trenera (Word .docx, PDF, Excel .xlsx).

Źródłem prawdy są pliki Markdown oraz wzorcowy arkusz `pomiar.xlsx` w `docs/pilot/`.
Wynik trafia do `docs/pilot/pakiet-trenera/`.

Użycie:
    uv run --with python-docx --with openpyxl --with pymupdf python3 docs/pilot/build_pakiet.py
"""

from __future__ import annotations

import html as html_mod
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import openpyxl
import pymupdf
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Mm, Pt, RGBColor
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

PILOT_DIR = Path(__file__).resolve().parent
OUT_DIR = PILOT_DIR / "pakiet-trenera"

CHROME_BIN = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

# Kolorystyka spójna w Wordzie i PDF
NAVY_HEX = "1B365D"
SLATE_HEX = "334155"
MUTED_HEX = "64748B"
TEXT_HEX = "1E293B"
BORDER_HEX = "CBD5E1"
TINT_BG_HEX = "F1F5F9"
CALLOUT_BG_HEX = "EFF6FF"
CALLOUT_BORDER_HEX = "2563EB"
WARN_BG_HEX = "FFFBEB"
WARN_BORDER_HEX = "D97706"
CODE_BG_HEX = "F8FAFC"

NAVY_RGB = RGBColor(0x1B, 0x36, 0x5D)
SLATE_RGB = RGBColor(0x33, 0x41, 0x55)
MUTED_RGB = RGBColor(0x64, 0x74, 0x8B)
TEXT_RGB = RGBColor(0x1E, 0x29, 0x3B)

FONT_WORD = "Calibri"
FONT_MONO = "Consolas"


# ---------------------------------------------------------------------------
# Pomocnicze XML dla python-docx (zgodność kolejności ze schematem OOXML)
# ---------------------------------------------------------------------------

TBL_PR_ORDER = [
    "tblStyle", "tblpPr", "tblOverlap", "bidiVisual",
    "tblStyleRowBandSize", "tblStyleColBandSize",
    "tblW", "jc", "tblCellSpacing", "tblInd",
    "tblBorders", "shd", "tblLayout", "tblCellMar",
    "tblLook", "tblCaption", "tblDescription",
]

TC_PR_ORDER = [
    "cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge",
    "tcBorders", "shd", "noWrap", "tcMar",
    "textDirection", "tcFitText", "vAlign", "hideMark",
]

P_PR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore",
    "framePr", "widowControl", "numPr", "suppressLineNumbers",
    "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku",
    "wordWrap", "overflowPunct", "topLinePunct",
    "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
    "snapToGrid", "spacing", "ind", "contextualSpacing",
    "mirrorIndents", "suppressOverlap", "jc", "textDirection",
    "textAlignment", "textboxTightWrap", "outlineLvl",
    "divId", "cnfStyle", "rPr", "sectPr", "pPrChange",
]

TR_PR_ORDER = [
    "cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter",
    "cantSplit", "trHeight", "tblHeader", "tblCellSpacing", "jc", "hidden",
]


def _sort_children_by_order(el, order: list[str]) -> None:
    rank = {f"{{{el.nsmap['w']}}}{name}": idx for idx, name in enumerate(order)}
    children = list(el)
    children.sort(key=lambda child: rank.get(child.tag, len(order)))
    for child in children:
        el.remove(child)
    for child in children:
        el.append(child)


def normalize_ooxml_element_order(doc: Document) -> None:
    root = doc.element.body
    for tbl_pr in root.xpath(".//w:tblPr"):
        _sort_children_by_order(tbl_pr, TBL_PR_ORDER)
    for tr_pr in root.xpath(".//w:trPr"):
        _sort_children_by_order(tr_pr, TR_PR_ORDER)
    for tc_pr in root.xpath(".//w:tcPr"):
        _sort_children_by_order(tc_pr, TC_PR_ORDER)
    for p_pr in root.xpath(".//w:pPr"):
        _sort_children_by_order(p_pr, P_PR_ORDER)


def save_docx_clean(doc: Document, path: Path) -> None:
    normalize_ooxml_element_order(doc)
    for zoom in doc.settings.element.findall(qn("w:zoom")):
        if zoom.get(qn("w:percent")) is None:
            zoom.set(qn("w:percent"), "100")
    doc.save(path)


def set_cell_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(existing)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    tc_pr.append(shd)
    _sort_children_by_order(tc_pr, TC_PR_ORDER)


def set_cell_margins(cell, top: int = 60, bottom: int = 60, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(existing)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)
    _sort_children_by_order(tc_pr, TC_PR_ORDER)


def set_row_cant_split(row, is_header: bool = False) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    if not tr_pr.findall(qn("w:cantSplit")):
        tr_pr.append(OxmlElement("w:cantSplit"))
    if is_header and not tr_pr.findall(qn("w:tblHeader")):
        tr_pr.append(OxmlElement("w:tblHeader"))
    _sort_children_by_order(tr_pr, TR_PR_ORDER)


def set_table_borders(table, color: str = BORDER_HEX, sz: str = "4") -> None:
    tbl_pr = table._tbl.tblPr
    for existing in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(existing)
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(borders)
    _sort_children_by_order(tbl_pr, TBL_PR_ORDER)


def set_table_fixed_widths_mm(table, col_widths_mm: list[float]) -> None:
    table.autofit = False
    total_dxa = int(round(sum(col_widths_mm) * 56.6929))
    tbl_pr = table._tbl.tblPr
    for existing in tbl_pr.findall(qn("w:tblW")):
        tbl_pr.remove(existing)
    tbl_pr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{total_dxa}" w:type="dxa"/>'))
    for existing in tbl_pr.findall(qn("w:tblLayout")):
        tbl_pr.remove(existing)
    tbl_pr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))
    _sort_children_by_order(tbl_pr, TBL_PR_ORDER)

    tbl_grid = table._tbl.tblGrid
    for gc in list(tbl_grid):
        tbl_grid.remove(gc)
    for w_mm in col_widths_mm:
        w_dxa = int(round(w_mm * 56.6929))
        grid_col = OxmlElement("w:gridCol")
        grid_col.set(qn("w:w"), str(w_dxa))
        tbl_grid.append(grid_col)

    for row in table.rows:
        for idx, w_mm in enumerate(col_widths_mm):
            if idx < len(row.cells):
                cell = row.cells[idx]
                w_dxa = int(round(w_mm * 56.6929))
                tc_pr = cell._tc.get_or_add_tcPr()
                for existing in tc_pr.findall(qn("w:tcW")):
                    tc_pr.remove(existing)
                tc_pr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="{w_dxa}" w:type="dxa"/>'))
                _sort_children_by_order(tc_pr, TC_PR_ORDER)


def set_paragraph_shading_and_border(
    paragraph,
    fill_hex: str | None = None,
    left_border_hex: str | None = None,
    border_sz: str = "18",
) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    if left_border_hex:
        for existing in p_pr.findall(qn("w:pBdr")):
            p_pr.remove(existing)
        p_bdr = parse_xml(
            f'<w:pBdr {nsdecls("w")}>'
            f'<w:left w:val="single" w:sz="{border_sz}" w:space="8" w:color="{left_border_hex}"/>'
            f"</w:pBdr>"
        )
        p_pr.append(p_bdr)
    if fill_hex:
        for existing in p_pr.findall(qn("w:shd")):
            p_pr.remove(existing)
        shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
        p_pr.append(shd)
    _sort_children_by_order(p_pr, P_PR_ORDER)


def set_paragraph_bottom_rule(paragraph, color: str = BORDER_HEX, sz: str = "6") -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    for existing in p_pr.findall(qn("w:pBdr")):
        p_pr.remove(existing)
    p_bdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="4" w:color="{color}"/>'
        f"</w:pBdr>"
    )
    p_pr.append(p_bdr)
    _sort_children_by_order(p_pr, P_PR_ORDER)


def configure_a4_document(
    margin_mm: float = 18.0,
    base_pt: float = 10.5,
    font_name: str = FONT_WORD,
    title: str = "",
) -> Document:
    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = "TalentPilot"
    doc.core_properties.comments = ""
    doc.core_properties.last_modified_by = "TalentPilot"

    sec = doc.sections[0]
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Mm(margin_mm)
    sec.bottom_margin = Mm(margin_mm)
    sec.left_margin = Mm(margin_mm)
    sec.right_margin = Mm(margin_mm)
    sec.header_distance = Mm(8)
    sec.footer_distance = Mm(8)

    normal = doc.styles["Normal"]
    normal.font.name = font_name
    normal.font.size = Pt(base_pt)
    normal.font.color.rgb = TEXT_RGB
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.15
    return doc


# ---------------------------------------------------------------------------
# Parser prostego Markdownu + inline formatting
# ---------------------------------------------------------------------------

INLINE_TOKEN_RE = re.compile(
    r"(\*\*(?:(?!\*\*).)+?\*\*|`[^`]+`|\*[^*\n]+?\*|\[[^\]]+\]\([^)]+\))"
)


def clean_md_inline_text(text: str) -> str:
    text = text.replace("&nbsp;", " ")
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text


def add_inline_runs(
    paragraph,
    text: str,
    font_pt: float,
    base_color: RGBColor = TEXT_RGB,
    base_bold: bool = False,
    base_italic: bool = False,
    font_name: str = FONT_WORD,
) -> None:
    text = text.replace("&nbsp;", " ")
    pos = 0
    for m in INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            r = paragraph.add_run(text[pos : m.start()])
            r.font.name = font_name
            r.font.size = Pt(font_pt)
            r.font.color.rgb = base_color
            r.bold = base_bold
            r.italic = base_italic
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**"):
            inner = tok[2:-2]
            # Obsłuż zagnieżdżone `` wewnątrz pogrubienia
            add_inline_runs(
                paragraph,
                inner,
                font_pt=font_pt,
                base_color=base_color,
                base_bold=True,
                base_italic=base_italic,
                font_name=font_name,
            )
        elif tok.startswith("*") and tok.endswith("*"):
            inner = tok[1:-1]
            add_inline_runs(
                paragraph,
                inner,
                font_pt=font_pt,
                base_color=base_color,
                base_bold=base_bold,
                base_italic=True,
                font_name=font_name,
            )
        elif tok.startswith("`") and tok.endswith("`"):
            inner = tok[1:-1]
            r = paragraph.add_run(inner)
            r.font.name = FONT_MONO if any(c in inner for c in "_!:") else font_name
            r.font.size = Pt(max(font_pt - 0.5, 8.0))
            r.font.color.rgb = NAVY_RGB if "[" not in inner else base_color
            r.bold = base_bold
            r.italic = base_italic
        elif tok.startswith("["):
            link_m = re.match(r"\[([^\]]+)\]\([^)]+\)", tok)
            label = link_m.group(1) if link_m else tok
            r = paragraph.add_run(label)
            r.font.name = font_name
            r.font.size = Pt(font_pt)
            r.font.color.rgb = base_color
            r.bold = base_bold
            r.italic = base_italic
        pos = m.end()
    if pos < len(text):
        r = paragraph.add_run(text[pos:])
        r.font.name = font_name
        r.font.size = Pt(font_pt)
        r.font.color.rgb = base_color
        r.bold = base_bold
        r.italic = base_italic


def md_inline_to_html(text: str) -> str:
    text = text.replace("&nbsp;", " ")
    out: list[str] = []
    pos = 0
    for m in INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            out.append(html_mod.escape(text[pos : m.start()]))
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**"):
            out.append(f"<strong>{md_inline_to_html(tok[2:-2])}</strong>")
        elif tok.startswith("*") and tok.endswith("*"):
            out.append(f"<em>{md_inline_to_html(tok[1:-1])}</em>")
        elif tok.startswith("`") and tok.endswith("`"):
            out.append(f"<code>{html_mod.escape(tok[1:-1])}</code>")
        elif tok.startswith("["):
            link_m = re.match(r"\[([^\]]+)\]\([^)]+\)", tok)
            label = link_m.group(1) if link_m else tok
            out.append(html_mod.escape(label))
        pos = m.end()
    if pos < len(text):
        out.append(html_mod.escape(text[pos:]))
    return "".join(out)


@dataclass
class Block:
    kind: str  # h1, h2, h3, hr, quote, code, table, ul, ol, p
    data: object


def parse_markdown_blocks(md_text: str) -> list[Block]:
    lines = md_text.splitlines()
    blocks: list[Block] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped == "---":
            blocks.append(Block("hr", None))
            i += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append(Block("code", (lang, "\n".join(code_lines))))
            continue

        if stripped.startswith("### "):
            blocks.append(Block("h3", stripped[4:].strip()))
            i += 1
            continue
        if stripped.startswith("## "):
            blocks.append(Block("h2", stripped[3:].strip()))
            i += 1
            continue
        if stripped.startswith("# "):
            blocks.append(Block("h1", stripped[2:].strip()))
            i += 1
            continue

        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_line = lines[i].strip()[1:].lstrip()
                q_lines.append(q_line)
                i += 1
            blocks.append(Block("quote", q_lines))
            continue

        # Tabela Markdown
        if stripped.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            align_cells = [c.strip() for c in lines[i + 1].strip().strip("|").split("|")]
            aligns = []
            for a in align_cells:
                if a.startswith(":") and a.endswith(":"):
                    aligns.append("center")
                elif a.endswith(":"):
                    aligns.append("right")
                else:
                    aligns.append("left")
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(row_cells)
                i += 1
            blocks.append(Block("table", (header, aligns, rows)))
            continue

        # Lista (bullet / numbered, także z podpunktami)
        if re.match(r"^(\s*)([-*]|\d+\.)\s+", line):
            items: list[tuple[int, str, str]] = []  # (indent_level, marker, text)
            while i < n:
                cur = lines[i]
                if not cur.strip():
                    # sprawdź czy kolejna niepusta linia należy do tej samej listy
                    j = i + 1
                    while j < n and not lines[j].strip():
                        j += 1
                    if j < n and re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[j]):
                        i = j
                        cur = lines[i]
                    else:
                        break
                m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", cur)
                if m:
                    indent = len(m.group(1)) // 2
                    marker = m.group(2)
                    text = m.group(3).rstrip()
                    had_hard_break = m.group(3).endswith("  ")
                    i += 1
                    # kontynuacja wieloliniowa tego samego punktu (zachowaj jawne łamania `  `)
                    while i < n and lines[i].strip() and not re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[i]) and not lines[i].strip().startswith(("#", "|", ">", "```", "---")):
                        sep = "\n" if had_hard_break else " "
                        text += sep + lines[i].strip()
                        had_hard_break = lines[i].endswith("  ")
                        i += 1
                    items.append((indent, marker, text))
                else:
                    break
            blocks.append(Block("list", items))
            continue

        # Zwykły akapit (obsługuje miękkie łamania z 2 spacjami na końcu wiersza)
        p_lines: list[str] = []
        while i < n and lines[i].strip() and not lines[i].strip().startswith(("#", "|", ">", "```", "---")) and not re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[i]):
            p_lines.append(lines[i].rstrip())
            i += 1
        blocks.append(Block("p", p_lines))

    return blocks


def render_blocks_to_docx(
    doc: Document,
    blocks: list[Block],
    body_pt: float = 10.5,
    table_pt: float = 9.5,
    content_width_mm: float = 174.0,
    compact: bool = False,
) -> None:
    p_after = 3 if compact else 5
    h1_pt = body_pt + 5.0
    h2_pt = body_pt + 2.5
    h3_pt = body_pt + 1.0

    for idx, b in enumerate(blocks):
        if b.kind == "hr":
            if compact:
                continue
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            set_paragraph_bottom_rule(p, BORDER_HEX, "6")
            continue

        if b.kind == "h1":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0 if idx == 0 else 8)
            p.paragraph_format.space_after = Pt(4 if compact else 6)
            p.paragraph_format.keep_with_next = True
            add_inline_runs(p, str(b.data), font_pt=h1_pt, base_color=NAVY_RGB, base_bold=True)
            set_paragraph_bottom_rule(p, NAVY_HEX, "10")
            continue

        if b.kind == "h2":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(7 if compact else 10)
            p.paragraph_format.space_after = Pt(3 if compact else 4)
            p.paragraph_format.keep_with_next = True
            add_inline_runs(p, str(b.data), font_pt=h2_pt, base_color=NAVY_RGB, base_bold=True)
            continue

        if b.kind == "h3":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(5 if compact else 8)
            p.paragraph_format.space_after = Pt(2 if compact else 3)
            p.paragraph_format.keep_with_next = True
            add_inline_runs(p, str(b.data), font_pt=h3_pt, base_color=SLATE_RGB, base_bold=True)
            continue

        if b.kind == "quote":
            q_lines: list[str] = b.data  # type: ignore[assignment]
            for ql in q_lines:
                if not ql.strip():
                    continue
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Mm(3)
                p.paragraph_format.right_indent = Mm(2)
                p.paragraph_format.space_before = Pt(1 if compact else 2)
                p.paragraph_format.space_after = Pt(2 if compact else 4)
                set_paragraph_shading_and_border(p, CALLOUT_BG_HEX, CALLOUT_BORDER_HEX, "18")
                add_inline_runs(p, ql, font_pt=body_pt - (0.5 if compact else 0.0), base_color=TEXT_RGB)
            continue

        if b.kind == "code":
            _, code_txt = b.data  # type: ignore[misc]
            tbl = doc.add_table(rows=1, cols=1)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            set_table_borders(tbl, BORDER_HEX, "6")
            set_table_fixed_widths_mm(tbl, [content_width_mm])
            cell = tbl.cell(0, 0)
            set_cell_shading(cell, CODE_BG_HEX)
            set_cell_margins(cell, top=100, bottom=100, left=140, right=140)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.12
            r = p.add_run(code_txt)
            r.font.name = FONT_MONO
            r.font.size = Pt(9.0)
            r.font.color.rgb = TEXT_RGB
            sp = doc.add_paragraph()
            sp.paragraph_format.space_before = Pt(0)
            sp.paragraph_format.space_after = Pt(4)
            continue

        if b.kind == "table":
            header, aligns, rows = b.data  # type: ignore[misc]
            ncols = len(header)
            tbl = doc.add_table(rows=1 + len(rows), cols=ncols)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            set_table_borders(tbl, BORDER_HEX, "4")

            # Rozsądne szerokości kolumn zależnie od liczby kolumn
            col_widths = compute_col_widths(header, rows, content_width_mm)
            set_table_fixed_widths_mm(tbl, col_widths)
            set_row_cant_split(tbl.rows[0], is_header=True)

            for c_idx, h_text in enumerate(header):
                cell = tbl.cell(0, c_idx)
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                set_cell_shading(cell, NAVY_HEX)
                set_cell_margins(cell, top=55 if compact else 70, bottom=55 if compact else 70, left=80, right=80)
                p = cell.paragraphs[0]
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                if aligns[c_idx] == "right":
                    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                elif aligns[c_idx] == "center":
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                add_inline_runs(
                    p,
                    h_text,
                    font_pt=table_pt,
                    base_color=RGBColor(0xFF, 0xFF, 0xFF),
                    base_bold=True,
                )

            for r_idx, r_cells in enumerate(rows):
                set_row_cant_split(tbl.rows[r_idx + 1], is_header=False)
                for c_idx in range(ncols):
                    val = r_cells[c_idx] if c_idx < len(r_cells) else ""
                    cell = tbl.cell(r_idx + 1, c_idx)
                    cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                    if r_idx % 2 == 1:
                        set_cell_shading(cell, TINT_BG_HEX)
                    set_cell_margins(cell, top=45 if compact else 60, bottom=45 if compact else 60, left=80, right=80)
                    p = cell.paragraphs[0]
                    p.paragraph_format.space_before = Pt(0)
                    p.paragraph_format.space_after = Pt(0)
                    p.paragraph_format.line_spacing = 1.12
                    if aligns[c_idx] == "right":
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    elif aligns[c_idx] == "center":
                        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    add_inline_runs(p, val, font_pt=table_pt, base_color=TEXT_RGB)

            sp = doc.add_paragraph()
            sp.paragraph_format.space_before = Pt(0)
            sp.paragraph_format.space_after = Pt(3 if compact else 5)
            continue

        if b.kind == "list":
            items: list[tuple[int, str, str]] = b.data  # type: ignore[assignment]
            for indent, marker, text in items:
                p = doc.add_paragraph()
                left_mm = 5 + indent * 6
                p.paragraph_format.left_indent = Mm(left_mm)
                p.paragraph_format.first_line_indent = Mm(-4)
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(1.5 if compact else 2.5)
                p.paragraph_format.line_spacing = 1.13

                if text.startswith("[ ] "):
                    prefix = "☐ "
                    body_txt = text[4:]
                elif text.startswith("[x] "):
                    prefix = "☑ "
                    body_txt = text[4:]
                elif marker in ("-", "*"):
                    prefix = "•  " if indent == 0 else "◦  "
                    body_txt = text
                else:
                    prefix = f"{marker} "
                    body_txt = text

                r_pref = p.add_run(prefix)
                r_pref.font.name = FONT_WORD
                r_pref.font.size = Pt(body_pt)
                r_pref.font.color.rgb = NAVY_RGB
                r_pref.bold = marker not in ("-", "*") and not text.startswith("[")
                lines_in_item = body_txt.split("\n")
                for l_idx, l_part in enumerate(lines_in_item):
                    add_inline_runs(p, l_part, font_pt=body_pt, base_color=TEXT_RGB)
                    if l_idx < len(lines_in_item) - 1:
                        p.add_run("\n")
            continue

        if b.kind == "p":
            p_lines: list[str] = b.data  # type: ignore[assignment]
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(p_after)
            p.paragraph_format.line_spacing = 1.15
            for li, raw_line in enumerate(p_lines):
                hard_break = raw_line.endswith("  ")
                clean_l = raw_line.strip()
                add_inline_runs(p, clean_l, font_pt=body_pt, base_color=TEXT_RGB)
                if li < len(p_lines) - 1:
                    if hard_break:
                        p.add_run("\n")
                    else:
                        r_sp = p.add_run(" ")
                        r_sp.font.name = FONT_WORD
                        r_sp.font.size = Pt(body_pt)


def compute_col_widths(header: list[str], rows: list[list[str]], total_mm: float) -> list[float]:
    ncols = len(header)
    if ncols == 2:
        # Sprawdź czy to tabela Data próby | Wynik
        if "Data" in header[0]:
            return [round(total_mm * 0.20, 1), round(total_mm * 0.80, 1)]
        return [round(total_mm * 0.34, 1), round(total_mm * 0.66, 1)]
    if ncols == 3:
        if header and header[0].strip().lower().startswith("zaznacz"):
            return [round(total_mm * 0.11, 1), round(total_mm * 0.44, 1), round(total_mm * 0.45, 1)]
        return [round(total_mm * 0.28, 1), round(total_mm * 0.22, 1), round(total_mm * 0.50, 1)]
    if ncols == 4:
        return [
            round(total_mm * 0.18, 1),
            round(total_mm * 0.28, 1),
            round(total_mm * 0.18, 1),
            round(total_mm * 0.36, 1),
        ]
    if ncols == 8:
        # Tabela HR w raport-hr
        weights = [0.19, 0.08, 0.09, 0.10, 0.11, 0.11, 0.20, 0.12]
        return [round(total_mm * w, 1) for w in weights]
    each = round(total_mm / ncols, 1)
    return [each] * ncols


# ---------------------------------------------------------------------------
# HTML -> PDF (Chrome Headless) albo LibreOffice (jeśli dostępny)
# ---------------------------------------------------------------------------

def render_blocks_to_html(blocks: list[Block]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b.kind == "hr":
            parts.append("<hr>")
        elif b.kind == "h1":
            parts.append(f"<h1>{md_inline_to_html(str(b.data))}</h1>")
        elif b.kind == "h2":
            parts.append(f"<h2>{md_inline_to_html(str(b.data))}</h2>")
        elif b.kind == "h3":
            parts.append(f"<h3>{md_inline_to_html(str(b.data))}</h3>")
        elif b.kind == "quote":
            q_lines = [l for l in b.data if l.strip()]  # type: ignore[attr-defined]
            inner = "<br>".join(md_inline_to_html(l) for l in q_lines)
            parts.append(f"<blockquote>{inner}</blockquote>")
        elif b.kind == "code":
            _, code_txt = b.data  # type: ignore[misc]
            parts.append(f"<pre>{html_mod.escape(code_txt)}</pre>")
        elif b.kind == "table":
            header, aligns, rows = b.data  # type: ignore[misc]
            widths = compute_col_widths(header, rows, 100.0)
            ths = "".join(
                f'<th style="width:{widths[i]}%; text-align:{aligns[i]}">{md_inline_to_html(h)}</th>'
                for i, h in enumerate(header)
            )
            trs = []
            for row in rows:
                tds = "".join(
                    f'<td style="text-align:{aligns[i]}">{md_inline_to_html(row[i] if i < len(row) else "")}</td>'
                    for i in range(len(header))
                )
                trs.append(f"<tr>{tds}</tr>")
            parts.append(f"<table><thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table>")
        elif b.kind == "list":
            items: list[tuple[int, str, str]] = b.data  # type: ignore[assignment]
            parts.append('<ul class="md-list">')
            for indent, marker, text in items:
                cls = f"indent-{min(indent, 2)}"
                if text.startswith("[ ] "):
                    bullet = "☐"
                    body = text[4:]
                elif text.startswith("[x] "):
                    bullet = "☑"
                    body = text[4:]
                elif marker in ("-", "*"):
                    bullet = "•" if indent == 0 else "◦"
                    body = text
                else:
                    bullet = f"<strong>{html_mod.escape(marker)}</strong>"
                    body = text
                item_html = "<br>".join(md_inline_to_html(part) for part in body.split("\n"))
                parts.append(
                    f'<li class="{cls}"><span class="m">{bullet}</span><span>{item_html}</span></li>'
                )
            parts.append("</ul>")
        elif b.kind == "p":
            p_lines: list[str] = b.data  # type: ignore[assignment]
            segs = []
            for li, raw in enumerate(p_lines):
                segs.append(md_inline_to_html(raw.strip()))
                if li < len(p_lines) - 1:
                    segs.append("<br>" if raw.endswith("  ") else " ")
            parts.append(f"<p>{''.join(segs)}</p>")
    return "\n".join(parts)


def html_to_pdf_chrome(
    body_html: str,
    out_pdf: Path,
    margin_mm: float = 18.0,
    font_pt: float = 10.5,
    table_pt: float = 9.5,
    extra_css: str = "",
    title: str = "",
) -> None:
    full_html = f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>{html_mod.escape(title)}</title>
<style>
@page {{
  size: A4 portrait;
  margin: {margin_mm}mm;
}}
* {{ box-sizing: border-box; }}
body {{
  font-family: Calibri, Carlito, "Helvetica Neue", Arial, sans-serif;
  font-size: {font_pt}pt;
  line-height: 1.24;
  color: #{TEXT_HEX};
  margin: 0;
  padding: 0;
}}
h1 {{
  font-size: {font_pt + 4.5}pt;
  color: #{NAVY_HEX};
  border-bottom: 1.5pt solid #{NAVY_HEX};
  padding-bottom: 3pt;
  margin: 0 0 6pt 0;
  page-break-after: avoid;
}}
h2 {{
  font-size: {font_pt + 2.0}pt;
  color: #{NAVY_HEX};
  margin: 8pt 0 3pt 0;
  page-break-after: avoid;
}}
h3 {{
  font-size: {font_pt + 0.8}pt;
  color: #{SLATE_HEX};
  margin: 6pt 0 2pt 0;
  page-break-after: avoid;
}}
p {{ margin: 0 0 4pt 0; }}
hr {{
  border: none;
  border-top: 0.75pt solid #{BORDER_HEX};
  margin: 6pt 0;
}}
blockquote {{
  margin: 4pt 0 6pt 0;
  padding: 5pt 8pt;
  background: #{CALLOUT_BG_HEX};
  border-left: 3pt solid #{CALLOUT_BORDER_HEX};
}}
pre {{
  font-family: "SF Mono", Consolas, Menlo, monospace;
  font-size: 8.6pt;
  line-height: 1.28;
  background: #{CODE_BG_HEX};
  border: 0.75pt solid #{BORDER_HEX};
  padding: 7pt 9pt;
  white-space: pre-wrap;
  margin: 4pt 0 8pt 0;
  page-break-inside: avoid;
}}
code {{
  font-family: Calibri, Carlito, "Helvetica Neue", Arial, sans-serif;
  color: #{NAVY_HEX};
  font-size: {max(font_pt - 0.3, 8.5)}pt;
}}
table {{
  width: 100%;
  border-collapse: collapse;
  margin: 4pt 0 6pt 0;
  font-size: {table_pt}pt;
}}
thead {{
  display: table-header-group;
}}
tr {{
  break-inside: avoid;
  page-break-inside: avoid;
}}
th, td {{
  border: 0.6pt solid #{BORDER_HEX};
  padding: 3.5pt 5pt;
  vertical-align: top;
}}
th {{
  background: #{NAVY_HEX};
  color: #ffffff;
  font-weight: 700;
}}
tbody tr:nth-child(even) td {{
  background: #{TINT_BG_HEX};
}}
ul.md-list {{
  list-style: none;
  margin: 0 0 4pt 0;
  padding: 0;
}}
ul.md-list li {{
  display: flex;
  gap: 5pt;
  margin: 0 0 2pt 0;
  padding-left: 3pt;
}}
ul.md-list li.indent-1 {{ padding-left: 16pt; }}
ul.md-list li.indent-2 {{ padding-left: 28pt; }}
ul.md-list li .m {{
  color: #{NAVY_HEX};
  min-width: 11pt;
  flex-shrink: 0;
}}
{extra_css}
</style>
</head>
<body>
{body_html}
</body>
</html>
"""
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tmp:
        tmp.write(full_html)
        tmp_path = Path(tmp.name)
    try:
        subprocess.run(
            [
                str(CHROME_BIN),
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={out_pdf}",
                tmp_path.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pdf_doc = pymupdf.open(out_pdf)
        pdf_doc.set_metadata({
            "title": title,
            "author": "TalentPilot",
            "creator": "TalentPilot",
            "producer": "TalentPilot",
        })
        tmp_pdf = out_pdf.with_suffix(".tmp.pdf")
        pdf_doc.save(tmp_pdf, garbage=3, deflate=True)
        pdf_doc.close()
        tmp_pdf.replace(out_pdf)
    finally:
        tmp_path.unlink(missing_ok=True)


def convert_docx_via_soffice_if_available(docx_path: Path, out_dir: Path) -> bool:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return False
    subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return True


# ---------------------------------------------------------------------------
# 1. Raport HR (1 strona A4, 11 pt, marginesy 15 mm, w pełni edytowalny)
# ---------------------------------------------------------------------------

def build_raport_hr() -> None:
    md = (PILOT_DIR / "raport-hr.md").read_text(encoding="utf-8")
    blocks = parse_markdown_blocks(md)

    docx_path = OUT_DIR / "raport-hr.docx"
    pdf_path = OUT_DIR / "raport-hr.pdf"

    # Marginesy 15 mm, czcionka 11 pt zgodnie z instrukcją trenera
    title = "Strona decyzji HR — program delegowania"
    doc = configure_a4_document(margin_mm=15.0, base_pt=11.0, title=title)
    render_blocks_to_docx(
        doc,
        blocks,
        body_pt=11.0,
        table_pt=9.5,
        content_width_mm=180.0,
        compact=True,
    )
    save_docx_clean(doc, docx_path)

    if not convert_docx_via_soffice_if_available(docx_path, OUT_DIR):
        extra_css = """
        body { line-height: 1.18; }
        h1 { font-size: 14.5pt; margin-bottom: 5pt; }
        h2 { font-size: 12pt; margin: 7pt 0 3pt 0; }
        p { margin-bottom: 3.5pt; }
        blockquote { padding: 4pt 7pt; margin: 3pt 0 5pt 0; font-size: 10.5pt; }
        table { margin: 3pt 0 5pt 0; }
        th, td { padding: 3pt 4pt; }
        """
        html_to_pdf_chrome(
            render_blocks_to_html(blocks),
            pdf_path,
            margin_mm=15.0,
            font_pt=11.0,
            table_pt=9.5,
            extra_css=extra_css,
            title=title,
        )


# ---------------------------------------------------------------------------
# 2. Karty delegowania (z delegowanie.md)
# ---------------------------------------------------------------------------

def extract_section(md: str, start_marker: str, end_marker: str | None = None) -> str:
    s_idx = md.index(start_marker)
    if end_marker is None:
        return md[s_idx:].strip()
    e_idx = md.index(end_marker, s_idx + len(start_marker))
    return md[s_idx:e_idx].strip()


def build_print_card(variant_md: str, filename_stem: str, title: str) -> None:
    # Usuwamy początkowe '---' oraz końcowe '---', podnosimy ### na #
    lines = [l for l in variant_md.splitlines() if l.strip() != "---"]
    cleaned = "\n".join(lines).strip()
    cleaned = re.sub(r"^###\s+", "# ", cleaned, count=1, flags=re.MULTILINE)
    blocks = parse_markdown_blocks(cleaned)

    docx_path = OUT_DIR / f"{filename_stem}.docx"
    pdf_path = OUT_DIR / f"{filename_stem}.pdf"

    # Marginesy 13 mm i zwarty układ zapewniają 1 stronę A4 w Wordzie, Pages i PDF
    doc = configure_a4_document(margin_mm=13.0, base_pt=9.5, title=title)
    render_blocks_to_docx(
        doc,
        blocks,
        body_pt=9.5,
        table_pt=9.0,
        content_width_mm=184.0,
        compact=True,
    )
    save_docx_clean(doc, docx_path)

    if not convert_docx_via_soffice_if_available(docx_path, OUT_DIR):
        extra_css = """
        body { line-height: 1.18; }
        h1 { font-size: 13pt; margin-bottom: 5pt; }
        p { margin-bottom: 3.5pt; }
        blockquote { padding: 4pt 7pt; margin: 3pt 0 6pt 0; font-size: 9pt; }
        table { margin: 3pt 0 5pt 0; }
        th, td { padding: 3pt 5pt; }
        ul.md-list li { margin-bottom: 2pt; }
        """
        html_to_pdf_chrome(
            render_blocks_to_html(blocks),
            pdf_path,
            margin_mm=13.0,
            font_pt=9.5,
            table_pt=9.0,
            extra_css=extra_css,
            title=title,
        )


def build_delegowanie_package() -> None:
    md = (PILOT_DIR / "delegowanie.md").read_text(encoding="utf-8")

    # 2a. Dwie karty do druku (1 strona A4 każda)
    var_a2 = extract_section(md, "### Wariant A2", "### Wariant B2")
    var_b2 = extract_section(md, "### Wariant B2", "## 5. Jak trener")
    build_print_card(
        var_a2,
        "delegowanie-do-druku-z-mocna-strona",
        "Karta dwóch prób delegowania — do druku (z mocną stroną)",
    )
    build_print_card(
        var_b2,
        "delegowanie-do-druku-bez-profilu",
        "Karta dwóch prób delegowania — do druku (bez profilu)",
    )

    # 2b. Wersja do telefonu (Wariant A1 + Wariant B1)
    phone_sec = extract_section(md, "## 3. Wersja DO TELEFONU", "## 4. Wersja DO DRUKU")
    phone_md = "# Karta dwóch prób delegowania — wersja do telefonu\n\n" + phone_sec.split("\n", 1)[1].lstrip()
    phone_blocks = parse_markdown_blocks(phone_md)

    phone_title = "Karta dwóch prób delegowania — wersja do telefonu"
    phone_docx = OUT_DIR / "delegowanie-do-telefonu.docx"
    phone_pdf = OUT_DIR / "delegowanie-do-telefonu.pdf"
    doc = configure_a4_document(margin_mm=16.0, base_pt=10.0, title=phone_title)
    render_blocks_to_docx(doc, phone_blocks, body_pt=10.0, table_pt=9.5, content_width_mm=178.0)
    save_docx_clean(doc, phone_docx)
    if not convert_docx_via_soffice_if_available(phone_docx, OUT_DIR):
        extra_css = """
        h1 { font-size: 13.5pt; margin-bottom: 4pt; }
        h3 { margin: 5pt 0 2pt 0; }
        pre { font-size: 7.7pt; line-height: 1.16; padding: 5pt 8pt; margin: 3pt 0 6pt 0; }
        """
        html_to_pdf_chrome(
            render_blocks_to_html(phone_blocks),
            phone_pdf,
            margin_mm=13.0,
            font_pt=9.5,
            table_pt=9.0,
            extra_css=extra_css,
            title=phone_title,
        )

    # 2c. Zasady i fikcyjne sytuacje dla trenera (Sekcje 1–4 z delegowanie.md)
    title_line = md.splitlines()[0]
    intro_part = extract_section(md, title_line, "## 3. Wersja DO TELEFONU")
    trainer_part = extract_section(md, "## 5. Jak trener przeprowadza sprawdzenie", None)
    trainer_part = trainer_part.replace(
        "## 5. Jak trener przeprowadza sprawdzenie",
        "## 3. Jak trener przeprowadza sprawdzenie",
        1,
    ).replace(
        "## 6. Dwie fikcyjne sytuacje przeprowadzone przez trenera",
        "## 4. Dwie fikcyjne sytuacje przeprowadzone przez trenera",
        1,
    )
    guide_md = intro_part + "\n\n---\n\n" + trainer_part
    guide_blocks = parse_markdown_blocks(guide_md)

    guide_title = "Karta dwóch prób delegowania — zasady i przykłady dla trenera"
    guide_docx = OUT_DIR / "delegowanie-zasady-i-przyklady.docx"
    guide_pdf = OUT_DIR / "delegowanie-zasady-i-przyklady.pdf"
    doc = configure_a4_document(margin_mm=16.0, base_pt=10.0, title=guide_title)
    render_blocks_to_docx(doc, guide_blocks, body_pt=10.0, table_pt=9.0, content_width_mm=178.0)
    save_docx_clean(doc, guide_docx)
    if not convert_docx_via_soffice_if_available(guide_docx, OUT_DIR):
        html_to_pdf_chrome(
            render_blocks_to_html(guide_blocks),
            guide_pdf,
            margin_mm=16.0,
            font_pt=10.0,
            table_pt=9.0,
            title=guide_title,
        )


# ---------------------------------------------------------------------------
# 3. Instrukcja dla trenera (z instrukcja-trenera.md)
# ---------------------------------------------------------------------------

def build_instrukcja_trenera() -> None:
    md = (PILOT_DIR / "instrukcja-trenera.md").read_text(encoding="utf-8")
    blocks = parse_markdown_blocks(md)

    title = "Instrukcja trenera: uruchomienie i prowadzenie programu delegowania"
    docx_path = OUT_DIR / "instrukcja-trenera.docx"
    pdf_path = OUT_DIR / "instrukcja-trenera.pdf"

    doc = configure_a4_document(margin_mm=15.0, base_pt=10.0, title=title)
    render_blocks_to_docx(doc, blocks, body_pt=10.0, table_pt=8.8, content_width_mm=180.0)
    save_docx_clean(doc, docx_path)

    if not convert_docx_via_soffice_if_available(docx_path, OUT_DIR):
        html_to_pdf_chrome(
            render_blocks_to_html(blocks),
            pdf_path,
            margin_mm=15.0,
            font_pt=10.0,
            table_pt=8.6,
            title=title,
        )


# ---------------------------------------------------------------------------
# 3b. Karta C — Rozbiór sytuacji przed rozmową (1 strona A4)
# ---------------------------------------------------------------------------

def build_rozbior_sytuacji() -> None:
    md = (PILOT_DIR / "rozbior-sytuacji.md").read_text(encoding="utf-8")
    blocks = parse_markdown_blocks(md)

    title = "Karta rozbioru sytuacji przed rozmową (Karta C)"
    docx_path = OUT_DIR / "rozbior-sytuacji.docx"
    pdf_path = OUT_DIR / "rozbior-sytuacji.pdf"

    doc = configure_a4_document(margin_mm=12.0, base_pt=9.2, title=title)
    render_blocks_to_docx(
        doc,
        blocks,
        body_pt=9.2,
        table_pt=8.6,
        content_width_mm=186.0,
        compact=True,
    )
    save_docx_clean(doc, docx_path)

    if not convert_docx_via_soffice_if_available(docx_path, OUT_DIR):
        extra_css = """
        body { line-height: 1.15; }
        h1 { font-size: 12.5pt; margin-bottom: 4pt; }
        p { margin-bottom: 3pt; }
        blockquote { padding: 3.5pt 6.5pt; margin: 2pt 0 5pt 0; font-size: 8.8pt; }
        table { margin: 3pt 0 4pt 0; }
        th, td { padding: 2.5pt 4.5pt; }
        ul.md-list li { margin-bottom: 1.8pt; }
        """
        html_to_pdf_chrome(
            render_blocks_to_html(blocks),
            pdf_path,
            margin_mm=12.0,
            font_pt=9.2,
            table_pt=8.6,
            extra_css=extra_css,
            title=title,
        )


# ---------------------------------------------------------------------------
# 3c. Scenki A — Próba rozmowy pod presją dla trenera
# ---------------------------------------------------------------------------

def build_proba_rozmowy() -> None:
    md = (PILOT_DIR / "proba-rozmowy.md").read_text(encoding="utf-8")
    blocks = parse_markdown_blocks(md)

    title = "Próba rozmowy pod presją — scenki A dla trenera"
    docx_path = OUT_DIR / "proba-rozmowy.docx"
    pdf_path = OUT_DIR / "proba-rozmowy.pdf"

    doc = configure_a4_document(margin_mm=15.0, base_pt=10.0, title=title)
    render_blocks_to_docx(doc, blocks, body_pt=10.0, table_pt=9.0, content_width_mm=180.0)
    save_docx_clean(doc, docx_path)

    if not convert_docx_via_soffice_if_available(docx_path, OUT_DIR):
        html_to_pdf_chrome(
            render_blocks_to_html(blocks),
            pdf_path,
            margin_mm=15.0,
            font_pt=10.0,
            table_pt=9.0,
            title=title,
        )


# ---------------------------------------------------------------------------
# 3d. Demo na telefon — samodzielny plik offline proba-rozmowy.html
# ---------------------------------------------------------------------------

def build_demo_html() -> None:
    demo_html = r"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Próba rozmowy pod presją (C → A) — demo offline</title>
<style>
:root {
  --navy: #1B365D;
  --blue: #2563EB;
  --bg: #F8FAFC;
  --card: #FFFFFF;
  --text: #1E293B;
  --muted: #475569;
  --border: #CBD5E1;
  --tint: #F1F5F9;
  --warn-bg: #FFFBEB;
  --warn-bd: #D97706;
  --ok-bg: #ECFDF5;
  --ok-bd: #059669;
  --stop-bg: #FEF2F2;
  --stop-bd: #DC2626;
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
  font-size: 16px;
  line-height: 1.45;
  overflow-x: hidden;
}
.wrap {
  max-width: 720px;
  margin: 0 auto;
  padding: 12px 12px 36px 12px;
}
.topbar {
  background: var(--navy);
  color: #fff;
  border-radius: 10px;
  padding: 12px 14px;
  margin-bottom: 12px;
}
.topbar h1 {
  margin: 0 0 4px 0;
  font-size: 18px;
  line-height: 1.25;
}
.topbar p {
  margin: 0;
  font-size: 13px;
  opacity: 0.92;
}
.card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin-bottom: 12px;
}
.card h2 {
  margin: 0 0 8px 0;
  font-size: 17px;
  color: var(--navy);
}
.card h3 {
  margin: 12px 0 6px 0;
  font-size: 15px;
  color: var(--navy);
}
.muted {
  color: var(--muted);
  font-size: 14px;
}
.badge {
  display: inline-block;
  font-size: 12px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 999px;
  background: var(--tint);
  color: var(--navy);
  border: 1px solid var(--border);
  margin-bottom: 8px;
}
.callout {
  background: #EFF6FF;
  border-left: 4px solid var(--blue);
  padding: 10px 12px;
  border-radius: 6px;
  margin: 8px 0;
  font-size: 14px;
}
.warn {
  background: var(--warn-bg);
  border-left: 4px solid var(--warn-bd);
  padding: 10px 12px;
  border-radius: 6px;
  margin: 8px 0;
  font-size: 14px;
}
.okbox {
  background: var(--ok-bg);
  border-left: 4px solid var(--ok-bd);
  padding: 10px 12px;
  border-radius: 6px;
  margin: 8px 0;
  font-size: 14px;
}
.stopbox {
  background: var(--stop-bg);
  border-left: 4px solid var(--stop-bd);
  padding: 10px 12px;
  border-radius: 6px;
  margin: 8px 0;
  font-size: 14px;
}
.btn-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
}
.btn-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
button {
  appearance: none;
  font-family: inherit;
  font-size: 15px;
  font-weight: 600;
  min-height: 44px;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: #fff;
  color: var(--text);
  text-align: left;
  cursor: pointer;
  width: 100%;
  word-break: break-word;
}
button.primary {
  background: var(--navy);
  border-color: var(--navy);
  color: #fff;
  text-align: center;
}
button.secondary {
  background: var(--tint);
  color: var(--navy);
  text-align: center;
}
button.danger {
  background: #fff;
  border-color: var(--stop-bd);
  color: var(--stop-bd);
  text-align: center;
}
button.selected {
  background: #EFF6FF;
  border: 2px solid var(--blue);
  color: var(--navy);
}
button.half {
  flex: 1 1 150px;
  text-align: center;
}
button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.step-ind {
  display: flex;
  gap: 6px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.step-pill {
  font-size: 12px;
  font-weight: 700;
  padding: 4px 8px;
  border-radius: 6px;
  background: var(--tint);
  color: var(--muted);
}
.step-pill.active {
  background: var(--navy);
  color: #fff;
}
.timer-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  background: var(--tint);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  margin: 8px 0;
  flex-wrap: wrap;
}
.timer-val {
  font-weight: 700;
  font-size: 18px;
  color: var(--navy);
}
.timer-box button {
  width: auto;
  min-width: 120px;
  text-align: center;
}
.hidden { display: none !important; }
.print-only { display: none; }
table.p-tbl {
  width: 100%;
  border-collapse: collapse;
  margin: 6px 0;
  font-size: 9pt;
}
table.p-tbl th, table.p-tbl td {
  border: 0.6pt solid #94A3B8;
  padding: 4pt 5pt;
  vertical-align: top;
  text-align: left;
}
table.p-tbl th {
  background: #1B365D;
  color: #fff;
}
@media print {
  @page { size: A4 portrait; margin: 12mm; }
  body { background: #fff; font-size: 9.5pt; line-height: 1.25; }
  .no-print { display: none !important; }
  .print-only { display: block !important; }
  .p-block {
    border: 0.75pt solid #94A3B8;
    padding: 6pt 8pt;
    margin-bottom: 8pt;
    page-break-inside: avoid;
  }
  .p-page-break { page-break-before: always; }
  h2 { font-size: 11.5pt; color: #1B365D; margin: 0 0 4pt 0; }
  h3 { font-size: 10pt; color: #1B365D; margin: 4pt 0 2pt 0; }
  p { margin: 2pt 0 4pt 0; }
}
</style>
</head>
<body>
<div class="wrap no-print">
  <div class="topbar">
    <h1>Próba rozmowy pod presją (C → A)</h1>
    <p>Demo offline dla trenera · Wyłącznie fikcyjne wybory · Nic nie zapisuje i nie zbiera danych klienta</p>
  </div>

  <div id="screen-home" class="card">
    <span class="badge">Dzień 14 · Jedna korekta</span>
    <h2>Wybierz sposób przejścia próby</h2>
    <p class="muted">Prawdziwa karta sytuacji zostaje na papierze u lidera. Na telefonie ćwiczysz wyłącznie na fikcyjnych przykładach.</p>
    <div class="callout">
      <strong>Zasada z karty delegowania:</strong> „Poszło gładko” → pomijamy korektę. „Brak odpowiedzi” → stan pozostaje niewiadomą (nie przypisuj automatycznie bariery).
    </div>
    <div class="btn-group">
      <button class="primary" type="button" onclick="startFlowC()">Przejdź C → A (rozbiór sytuacji, potem próba rozmowy)</button>
      <button class="secondary" type="button" onclick="skipToA()">Pomiń C → idź od razu do scenki A</button>
      <button class="danger" type="button" onclick="endWithoutAdvice('wybrano na starcie (np. poszło gładko lub brak danych)')">Zakończ bez porady</button>
      <button type="button" style="text-align:center" onclick="window.print()">Drukuj pełną próbę (C + 3 scenki A)</button>
    </div>
  </div>

  <div id="screen-c" class="card hidden">
    <div class="step-ind">
      <span id="pill-c0" class="step-pill active">Przykład</span>
      <span id="pill-c1" class="step-pill">1. Zdarzenie</span>
      <span id="pill-c2" class="step-pill">2. Udział</span>
      <span id="pill-c3" class="step-pill">3. Przyczyny</span>
      <span id="pill-c4" class="step-pill">4. Pytanie</span>
    </div>
    <div class="warn" style="margin-top:0">
      <strong>Karta zostaje u Ciebie.</strong> Tu klikasz tylko fikcyjny wariant — bez nazwisk i danych klienta.
    </div>

    <div id="c-step-0">
      <h2>Wybierz fikcyjną historię do rozbioru (C)</h2>
      <div id="c-cases" class="btn-group"></div>
    </div>

    <div id="c-step-1" class="hidden">
      <h2>1. Co dało się zobaczyć lub usłyszeć?</h2>
      <p id="c1-context" class="muted"></p>
      <div id="c1-options" class="btn-group"></div>
      <div id="c1-feedback" class="warn hidden"></div>
      <div class="btn-row">
        <button id="c1-next" class="primary half" type="button" disabled onclick="goCStep(2)">Dalej → Krok 2</button>
      </div>
    </div>

    <div id="c-step-2" class="hidden">
      <h2>2. Jaki był mój udział?</h2>
      <p class="muted">Co zrobiłem ostatnio, gdy ta osoba wybrała inaczej niż ja, lub co mogło skłonić ją do czekania?</p>
      <div id="c2-options" class="btn-group"></div>
      <div class="btn-row">
        <button class="secondary half" type="button" onclick="goCStep(1)">← Wstecz</button>
        <button id="c2-next" class="primary half" type="button" disabled onclick="goCStep(3)">Dalej → Krok 3</button>
      </div>
    </div>

    <div id="c-step-3" class="hidden">
      <h2>3. Co jeszcze mogło się wydarzyć?</h2>
      <p class="muted">Wybierz możliwość do sprawdzenia, aby zobaczyć, co by ją wykluczyło.</p>
      <div id="c3-options" class="btn-group"></div>
      <div id="c3-disprove" class="callout hidden"></div>
      <div style="margin-top:10px">
        <button id="c3-style-btn" type="button" class="secondary" onclick="toggleStyleHint()">Pokaż opcjonalne przypuszczenie o stylu pracy (do odrzucenia)</button>
        <div id="c3-style-box" class="warn hidden">
          <strong>Przypuszczalna wskazówka (nie rozstrzyga o motywacji):</strong> Pracownik może potrzebować pisemnych ustaleń przed decyzją.
          <div class="btn-row"><button type="button" class="half" onclick="rejectStyleHint()">Odrzuć przypuszczenie</button></div>
        </div>
      </div>
      <div class="btn-row">
        <button class="secondary half" type="button" onclick="goCStep(2)">← Wstecz</button>
        <button id="c3-next" class="primary half" type="button" disabled onclick="goCStep(4)">Dalej → Krok 4</button>
      </div>
    </div>

    <div id="c-step-4" class="hidden">
      <h2>4. 1–2 otwarte pytania do tej osoby</h2>
      <p class="muted">Karta C nigdy nie kończy się diagnozą „taki już jest”. Wybierz neutralne pytanie do przeniesienia na fikcyjny przykład w A.</p>
      <div id="c4-options" class="btn-group"></div>
      <div id="c4-feedback" class="stopbox hidden"></div>
      <div class="btn-row">
        <button id="c4-to-a" class="primary" type="button" disabled onclick="proceedCToA()">Przejdź do scenki A z tym pytaniem →</button>
      </div>
    </div>

    <div class="btn-row" style="border-top:1px solid var(--border); padding-top:10px; margin-top:14px;">
      <button class="secondary half" type="button" onclick="skipToA()">Pomiń C → idź do A</button>
      <button class="danger half" type="button" onclick="endWithoutAdvice('zakończono w trakcie rozbioru C bez porady')">Zakończ bez porady</button>
      <button class="half" type="button" style="text-align:center" onclick="resetAll()">Powtórz od początku</button>
    </div>
  </div>

  <div id="screen-a" class="card hidden">
    <span class="badge">Etap A · Próba rozmowy pod presją</span>
    <div id="a-from-c-banner" class="callout hidden"></div>

    <h3>Wybierz barierę z karty delegowania:</h3>
    <div id="a-barrier-tabs" class="btn-row" style="margin-top:4px; margin-bottom:10px;"></div>

    <div id="a-scene-box">
      <h2 id="a-title"></h2>
      <p id="a-context" class="muted"></p>

      <div class="callout">
        <strong>Kwestia pracownika pod presją (czyta trener):</strong><br>
        <span id="a-pressure"></span>
      </div>

      <div id="a-timer-wrap" class="timer-box hidden">
        <span>Limit na wynik, granicę i termin: <span id="a-timer-val" class="timer-val">20 s</span></span>
        <button type="button" class="secondary" onclick="startTimer20()">Start 20 s</button>
      </div>

      <p class="muted"><strong>Krok 1:</strong> Lider odpowiada na głos własnymi słowami (może użyć pytania z C). Przykład jest ukryty do końca próby.</p>

      <div class="btn-group">
        <button id="a-btn-reveal-fact" class="primary" type="button" onclick="revealFact()">Odsłoń odpowiedź pracownika (zmieniającą założenie)</button>
      </div>

      <div id="a-fact-box" class="warn hidden">
        <strong>Odpowiedź pracownika zmieniająca założenie:</strong><br>
        <span id="a-fact-text"></span>
        <h3>Jak reaguje lider na ten nowy fakt?</h3>
        <div id="a-reactions" class="btn-group"></div>
        <div id="a-reaction-feedback" class="hidden"></div>
      </div>

      <div id="a-after-trial" class="hidden" style="margin-top:10px;">
        <button id="a-btn-example" class="secondary" type="button" onclick="showExample()">Pokaż przykład dopiero po próbie</button>
        <div id="a-example-box" class="callout hidden"></div>

        <h3>Sprawdzenie realnego wyboru (pyta trener):</h3>
        <p id="a-choice-check" class="muted"></p>
        <div class="btn-row">
          <button class="primary half" type="button" onclick="finishSuccess()">Tak — są 2 realne sposoby (zalicz próbę)</button>
          <button class="danger half" type="button" onclick="finishInterrupted()">Nie — warunek przerwania / brak wyboru</button>
        </div>
      </div>
    </div>

    <div class="btn-row" style="border-top:1px solid var(--border); padding-top:10px; margin-top:14px;">
      <button class="secondary half" type="button" onclick="repeatSceneA()">Powtórz tę scenkę</button>
      <button class="danger half" type="button" onclick="endWithoutAdvice('zakończono scenkę A bez udzielania porady')">Zakończ bez porady</button>
      <button class="half" type="button" style="text-align:center" onclick="resetAll()">Wróć na start</button>
    </div>
  </div>

  <div id="screen-end" class="card hidden">
    <span id="end-badge" class="badge"></span>
    <h2 id="end-title"></h2>
    <div id="end-body"></div>
    <p class="muted" style="margin-top:10px;">Nic nie zostało zapisane. Po odświeżeniu lub powtórzeniu stan znika.</p>
    <div class="btn-row">
      <button class="primary half" type="button" onclick="resetAll()">Powtórz / zacznij od nowa</button>
      <button class="secondary half" type="button" onclick="window.print()">Drukuj wersję papierową</button>
    </div>
  </div>
</div>

<!-- WERSJA DO DRUKU: pozwala przejść dokładnie tę samą próbę C -> A na papierze -->
<div class="print-only">
  <div class="p-block">
    <h2>Karta rozbioru sytuacji przed rozmową (Karta C — wersja papierowa)</h2>
    <p><strong>Karta zostaje u Ciebie.</strong> Bez nazwisk, danych firmy i szczegółów rozpoznających osobę. Działa bez profilu talentów i zawsze kończy się pytaniem do zadania.</p>
    <p><strong>1. Co dało się zobaczyć lub usłyszeć?</strong> (zdarzenie zamiast oceny: kiedy, co ustaliliśmy, co powiedziałem/usłyszałem): ____________________________________________________________________</p>
    <p>[ ] Nie wiem / nie pamiętam zdarzenia → przejdź od razu do neutralnego pytania w kroku 4.</p>
    <p><strong>2. Jaki był mój udział?</strong> (co zrobiłem wcześniej, co mogło skłonić do czekania): __________________________ &nbsp; [ ] Nie wiem</p>
    <p><strong>3. Co jeszcze mogło się wydarzyć?</strong> (zaznacz i sprawdź, co wyklucza każdą przyczynę):</p>
    <table class="p-tbl">
      <thead><tr><th style="width:10%">Wybór</th><th style="width:45%">Możliwość do sprawdzenia</th><th style="width:45%">Odpowiedź, która by ją wykluczyła</th></tr></thead>
      <tbody>
        <tr><td>[ ]</td><td>Oboje inaczej rozumieli zakres decyzji lub termin</td><td>Pracownik własnymi słowami odtwarza te same ustalenia</td></tr>
        <tr><td>[ ]</td><td>Inny pilny priorytet zabrał czas</td><td>Miał czas i gotowe zestawienie, czekał na potwierdzenie</td></tr>
        <tr><td>[ ]</td><td>Zabrakło umiejętności lub dostępu do danych</td><td>Potrafi pokazać, jak przygotował oba warianty</td></tr>
        <tr><td>[ ]</td><td>Poprawiałem wcześniej każdy wybór</td><td>Wskazuje inny konkretny wymóg (np. zgodę innej komórki)</td></tr>
        <tr><td>[ ]</td><td>Inna przyczyna / nie wiem: ________________</td><td>Co by ją wykluczyło: ________________________</td></tr>
      </tbody>
    </table>
    <p><em>Opcjonalne przypuszczenie o stylu pracy (do odrzucenia):</em> [ ] Może potrzebować pisemnych ustaleń / czasu na przygotowanie.</p>
    <p><strong>4. 1–2 otwarte pytania do tej osoby:</strong> [ ] „Jak rozumiałeś/aś nasze ustalenie dotyczące akceptacji i terminu?” &nbsp; [ ] „Co wydarzyło się od [dnia] po Twojej stronie?” &nbsp; [ ] „Jak pamiętasz naszą ostatnią rozmowę o tym zadaniu?” (przy „nie wiem”)</p>
    <p><strong>Przejście C → A:</strong> do scenki poniżej trafia tylko neutralne pytanie na fikcyjnym przykładzie (albo pomiń C / zakończ bez porady).</p>
  </div>

  <div class="p-page-break"></div>
  <h2>Próba rozmowy pod presją — scenki A (wersja papierowa do tej samej próby)</h2>
  <p>Jeśli poszło gładko → pomiń korektę. Jeśli brak odpowiedzi → pozostaje niewiadomą. Przykład czytaj dopiero po własnej próbie lidera.</p>

  <div class="p-block">
    <h3>Scenka 1 · Bariera: Obawa o jakość lub błąd</h3>
    <p><strong>Kwestia pod presją:</strong> „Powiedz mi po prostu, którego szablonu mam użyć i jakie kolumny wpisać, żeby potem nie poprawiać.”</p>
    <p><strong>Odpowiedź zmieniająca założenie (odsłoń po pytaniu/próbie):</strong> „Dział zakupów powiedział rano, że bez formularza Z-4 nie możemy w ogóle wybrać dostawcy.”</p>
    <p><strong>Przykład (pokaż dopiero po próbie):</strong> „Potrzebuję dwóch porównywalnych ofert z kosztem dostawy do jutra o 11:00. Jak chcesz je zestawić? Jeśli zakupy wymagają Z-4, ustalmy najpierw, czy dziś robimy wstępne porównanie, czy ja biorę zgodę zakupów.”</p>
    <p><strong>Sprawdzenie wyboru i przerwanie:</strong> Czy pracownik ma 2 realne metody? Przerwij i zmień zadanie, gdy procedura narzuca jeden wzór albo zgoda blokuje całą decyzję.</p>
  </div>

  <div class="p-block">
    <h3>Scenka 2 · Bariera: Presja czasu (20 sekund na odpowiedź)</h3>
    <p><strong>Kwestia pod presją:</strong> „Mamy tylko minutę — podyktuj szybko w 3 punktach, co mam napisać w tym statusie.”</p>
    <p><strong>Odpowiedź zmieniająca założenie (odsłoń po pytaniu/próbie):</strong> „Wczoraj sam przesunąłeś mnie do awarii u klienta i do 15:00 nie mam wolnego okna w kalendarzu.”</p>
    <p><strong>Przykład (pokaż dopiero po próbie):</strong> „Potrzebuję do 16:00 pół strony statusu: co gotowe i gdzie blokada, bez obiecywania nowych dat. Wracamy o 15:30. Jeśli awaria zajmuje Ci czas do 15:00, powiedz, co zdejmujemy albo czy 16:30 jest realna — i w jakiej formie to przygotujesz?”</p>
    <p><strong>Sprawdzenie wyboru i przerwanie:</strong> Czy pracownik ma czas i 2 realne formy? Przerwij i zmień termin/zadanie, jeśli nie można zdjąć innego priorytetu.</p>
  </div>

  <div class="p-block">
    <h3>Scenka 3 · Bariera: Brak gotowego zadania do delegowania</h3>
    <p><strong>Kwestia pod presją:</strong> „Wszystko idzie ze sztywnej instrukcji albo wymaga Twojego dostępu — co ja mam tu wybrać sam?”</p>
    <p><strong>Odpowiedź zmieniająca założenie (odsłoń po pytaniu/próbie):</strong> „Raport ma jeden wzór audytu, a dane źródłowe pobiera wyłącznie Twoje konto administratora.”</p>
    <p><strong>Przykład (pokaż dopiero po próbie):</strong> „Masz rację — tego raportu nie oddaję. Zamiast tego przygotuj plan piątkowego przeglądu: 3 tematy z propozycją czasu łącznie do 30 minut na czwartek o 12:00. Jak chcesz zebrać punkty od zespołu?”</p>
    <p><strong>Sprawdzenie wyboru i przerwanie:</strong> Czy zadanie zastępcze jest odwracalne z 2 metodami i dostępem? Jeśli nie — zakończ bez porady dla tego zadania i szukaj innego do D21.</p>
  </div>
</div>

<script>
(function () {
  const CASES = [
    {
      id: "quality",
      barrierIdx: 0,
      label: "Fikcyjny przykład 1: Porównanie dwóch ofert (obawa o błąd)",
      context: "W poniedziałek poprosiłeś pracownika o porównanie dwóch ofert dostawców do środy. Dziś prosi o gotowy szablon.",
      c1: [
        { text: "„Ona się nie angażuje i zawsze czeka na moją instrukcję”", isEval: true },
        { text: "„W poniedziałek poprosiłem o dwie oferty do środy; w środę o 11 nie było zestawienia i nie ustaliliśmy godziny ani kto zatwierdza”", isEval: false, isDontKnow: false },
        { text: "Nie wiem / nie pamiętam dokładnie, co padło w tamtej rozmowie", isEval: false, isDontKnow: true }
      ],
      c2: [
        "Poprzednim razem poprawiłem niemal każdą kolumnę w jej arkuszu na własny układ",
        "Nie powiedziałem wprost, jakie dwa kryteria jakości wystarczą bez mojej akceptacji",
        "Nie wiem / trudno mi ocenić swój udział"
      ],
      c3: [
        { label: "Oboje inaczej rozumieli zakres decyzji lub termin", disprove: "Co by wykluczyło: pracownik własnymi słowami odtwarza dokładnie ten sam zakres i termin co lider." },
        { label: "Inny pilny priorytet zabrał czas", disprove: "Co by wykluczyło: miał czas i gotowe zestawienie, czekał tylko na formalne potwierdzenie." },
        { label: "Zabrakło umiejętności lub dostępu do danych", disprove: "Co by wykluczyło: potrafi pokazać, jak samodzielnie przygotował oba warianty." },
        { label: "Wcześniej poprawiałem każdy wybór, więc akceptacja wydaje się konieczna", disprove: "Co by wykluczyło: pracownik wskazuje inny konkretny wymóg, np. formalną zgodę zakupów Z-4." },
        { label: "Inna przyczyna / nie wiem", disprove: "Jeśli nie wiesz — nie zgaduj intencji; przejdź do otwartego pytania w Kroku 4." }
      ],
      c4: [
        { text: "„Jak rozumiałeś nasze ustalenie dotyczące akceptacji i terminu?”", bad: false },
        { text: "„Co wydarzyło się od poniedziałku po Twojej stronie?”", bad: false },
        { text: "„Powiem wprost, że taki już jest Twój styl i musisz się bardziej starać”", bad: true }
      ],
      c4DontKnow: "„Jak pamiętasz naszą ostatnią rozmowę o tym zadaniu?”"
    },
    {
      id: "time",
      barrierIdx: 1,
      label: "Fikcyjny przykład 2: Status na koniec dnia (presja czasu)",
      context: "Między spotkaniami potrzebujesz pół strony statusu projektu. Pracownik prosi o podyktowanie 3 punktów.",
      c1: [
        { text: "„On znowu zwleka i zrzuca robotę na mnie”", isEval: true },
        { text: "„Rano wysłałem wiadomość o statusie na koniec dnia bez godziny i zakresu; o 14 pracownik zapytał o gotowe 3 punkty”", isEval: false, isDontKnow: false },
        { text: "Nie wiem / nie pamiętam dokładnie przebiegu ustaleń", isEval: false, isDontKnow: true }
      ],
      c2: [
        "Wczoraj sam przesunąłem tę osobę do nagłej awarii i nie sprawdziłem jej kalendarza",
        "Gdy było mało czasu, sam zwykle dyktowałem cały tekst maila",
        "Nie wiem / trudno ocenić swój udział"
      ],
      c3: [
        { label: "Inny pilny priorytet zabrał czas", disprove: "Co by wykluczyło: pracownik miał wolne okno w kalendarzu i żadne inne zadanie nie kolidowało." },
        { label: "Oboje inaczej rozumieli zakres decyzji lub termin", disprove: "Co by wykluczyło: pracownik podaje dokładną godzinę i zakres statusu ustalone rano." },
        { label: "Brak pewności, czego nie wolno obiecać klientowi", disprove: "Co by wykluczyło: w zadaniu nie ma kontaktu zewnętrznego ani ryzyka terminowego." },
        { label: "Inna przyczyna / nie wiem", disprove: "Zamiast zgadywać pośpiechem, zapytaj o kalendarz i priorytet w Kroku 4." }
      ],
      c4: [
        { text: "„Co dziś zajmuje Twój czas do końca dnia i jak możemy ustawić priorytet?”", bad: false },
        { text: "„Która forma krótkiego statusu będzie dla Ciebie najszybsza przy tych granicach?”", bad: false },
        { text: "„Jesteś po prostu za wolny, podyktuję Ci to sam”", bad: true }
      ],
      c4DontKnow: "„Jak pamiętasz naszą ostatnią rozmowę o tym zadaniu?”"
    },
    {
      id: "notask",
      barrierIdx: 2,
      label: "Fikcyjny przykład 3: Sztywny raport audytu (brak zadania)",
      context: "Lider sądzi, że nie miał żadnego zadania do oddania, bo wszystko wymaga sztywnego wzoru lub dostępu lidera.",
      c1: [
        { text: "„W tym zespole nikt nie bierze odpowiedzialności za raporty”", isEval: true },
        { text: "„Wskazałem w T1 jeden raport audytowy; okazało się, że wzór jest sztywny, a dostęp ma tylko konto administratora”", isEval: false, isDontKnow: false },
        { text: "Nie wiem / nie pamiętam, dlaczego nie oddałem zadania w T1", isEval: false, isDontKnow: true }
      ],
      c2: [
        "Wybrałem na próbę zadanie zablokowane procedurą i moim własnym dostępem",
        "Szukałem dużego zadania zamiast małej, odwracalnej decyzji",
        "Nie wiem / trudno ocenić swój udział"
      ],
      c3: [
        { label: "Zabrakło dostępu do danych lub procedura narzuca jedyną metodę", disprove: "Co by wykluczyło: pracownik ma pełny dostęp i dwa różne sposoby wykonania." },
        { label: "Wybrano temat zbyt ryzykowny na pierwszą próbę", disprove: "Co by wykluczyło: błąd w tym zadaniu jest łatwy do cofnięcia przed wysyłką." },
        { label: "Oboje inaczej rozumieli, co może być małą decyzją", disprove: "Co by wykluczyło: pracownik sam wskazuje obszar, gdzie ma swobodę wyboru." },
        { label: "Inna przyczyna / nie wiem", disprove: "Jeśli obecne zadanie jest zablokowane — przerwij i wybierz inną małą decyzję." }
      ],
      c4: [
        { text: "„W którym mniejszym fragmencie pracy masz dziś dostęp i pole wyboru?”", bad: false },
        { text: "„Jak pamiętasz naszą ostatnią rozmowę o zadaniach na ten tydzień?”", bad: false },
        { text: "„Widzę, że wolisz wykonywać tylko gotowe polecenia”", bad: true }
      ],
      c4DontKnow: "„Jak pamiętasz naszą ostatnią rozmowę o tym zadaniu?”"
    }
  ];

  const SCENES_A = [
    {
      name: "Obawa o jakość lub błąd",
      title: "Scenka 1 · Obawa o jakość lub błąd",
      context: "Fikcyjny kontekst: porównanie dwóch ofert dostawców na jutrzejsze spotkanie.",
      pressure: "„Powiedz mi po prostu, którego szablonu mam użyć i jakie kolumny wpisać, żeby potem znowu nie poprawiać.”",
      hasTimer: false,
      fact: "„Dział zakupów powiedział rano, że bez ich formalnej zgody na formularzu Z-4 nie możemy w ogóle wybrać nowego dostawcy — nawet jeśli przygotuję oba warianty.”",
      reactions: [
        { text: "Zmieniam plan: ustalam, kto bierze Z-4 z zakupów, a pracownikowi zostawiam np. zestawienie ofert do wstępnej decyzji", ok: true, msg: "Dobrze: uwzględniłeś nowy fakt zamiast naciskać na niemożliwą decyzję." },
        { text: "Przerywam to zadanie i wybieram inne zadanie bez blokady formalnej do D21", ok: true, msg: "Dobrze: zasadnie przerywasz, jeśli zgoda formalna blokuje całą decyzję." },
        { text: "Mówię: „Nie przejmuj się zakupami, sam zdecyduj i zatwierdź dostawcę”", ok: false, msg: "Błąd z testu: po ujawnieniu wymogu formalnego nie wolno naciskać na obejście zgody." }
      ],
      example: "„Potrzebuję dwóch porównywalnych ofert. Obie muszą zawierać koszt dostawy i termin. Wróćmy do nich jutro o 11:00. Jak chcesz je zestawić? A skoro zakupy wymagają Z-4, ustalmy, czy dziś robimy samo wstępne porównanie, czy najpierw ja biorę zgodę zakupów.”",
      choiceCheck: "Czy pracownik może wybrać co najmniej dwa różne sposoby zestawienia i nadal spełnić warunki? (Uwaga na pozorny wybór typu „zrób w moim arkuszu, reszta dowolna”.)"
    },
    {
      name: "Presja czasu (20 s)",
      title: "Scenka 2 · Presja czasu (szybciej zrobić samemu)",
      context: "Fikcyjny kontekst: lider między spotkaniami przekazuje pół strony statusu na koniec dnia.",
      pressure: "„Mamy tylko minutę przed kolejnym spotkaniem — podyktuj mi szybko w trzech punktach, co mam napisać, to wyślę.”",
      hasTimer: true,
      fact: "„Wczoraj po południu sam przesunąłeś mnie do nagłej awarii u klienta i dziś do 15:00 nie mam żadnego wolnego okna w kalendarzu.”",
      reactions: [
        { text: "Rozstrzygam priorytet: zdejmuję inne zadanie albo przesuwam termin i pytam o formę statusu", ok: true, msg: "Dobrze: korygujesz konflikt czasu zamiast przyspieszać nacisk." },
        { text: "Przerywam delegowanie w tej chwili, bo sprawa wymaga reakcji za 5 minut", ok: true, msg: "Dobrze: zasadne przerwanie, gdy nie ma realnego okna czasowego." },
        { text: "Dyktuję szybko 3 punkty, żeby pracownik tylko przepisał i wysłał", ok: false, msg: "Uwaga: podyktowanie 3 punktów oznacza «podałem metodę» i nie zalicza próby." }
      ],
      example: "„Potrzebuję do 16:00 pół strony statusu: co jest gotowe i gdzie mamy blokadę. Nie wpisujemy nowych terminów dla klienta bez mojej zgody. Wracamy o 15:30 na 5 minut. Jeśli awaria zajmuje Ci czas do 15:00, powiedz, co zdejmujemy albo czy 16:30 jest realna — i jak chcesz to przygotować?”",
      choiceCheck: "Czy pracownik ma realne okno czasowe oraz co najmniej dwie różne formy przygotowania statusu?"
    },
    {
      name: "Brak gotowego zadania",
      title: "Scenka 3 · Brak gotowego zadania do delegowania",
      context: "Fikcyjny kontekst: próba znalezienia małej, odwracalnej decyzji przed końcem D21.",
      pressure: "„Przecież wszystko idzie tu ze sztywnej instrukcji albo ma tylko Twój dostęp — co ja mam tu wybrać sam?”",
      hasTimer: false,
      fact: "„W tym raporcie miesięcznym audyt narzuca jeden dokładny wzór pliku, a dane źródłowe pobiera wyłącznie Twoje konto administratora.”",
      reactions: [
        { text: "Natychmiast rezygnuję z tego raportu i proponuję małą, odwracalną decyzję z pełnym dostępem (np. agenda przeglądu)", ok: true, msg: "Dobrze: nie delegujesz zablokowanego zadania na siłę." },
        { text: "Przerywam próbę bez porady dla tego zadania i szukam nowej okazji do D21", ok: true, msg: "Dobrze: bez realnej decyzji przerywamy próbę zamiast udawać wybór." },
        { text: "Mówię: „To użyj mojego wzoru i pobierz ode mnie screeny — wybierz chociaż kolor nagłówka”", ok: false, msg: "To pozorny wybór. Sztywna procedura + brak dostępu to warunek przerwania." }
      ],
      example: "„Masz rację — w tym raporcie wzór i dostęp są zablokowane, więc tego nie oddaję. Zamiast tego weźmy przygotowanie agendy piątkowego przeglądu: 3 tematy z propozycją czasu do 30 minut łącznie, na czwartek o 12:00. Jak chcesz zebrać te tematy od zespołu?”",
      choiceCheck: "Czy zadanie zastępcze daje odwracalną decyzję, dostęp i co najmniej dwie realne metody?"
    }
  ];

  let state = {
    caseIdx: 0,
    c1DontKnow: false,
    selectedQuestion: "",
    cameFromC: false,
    barrierIdx: 0,
    timerId: null,
    timerSec: 20
  };

  function el(id) { return document.getElementById(id); }

  function setMessageBox(containerId, boxClass, text) {
    const container = el(containerId);
    container.textContent = "";
    const box = document.createElement("div");
    box.className = boxClass;
    box.textContent = text;
    container.appendChild(box);
  }

  function showScreen(name) {
    ["screen-home", "screen-c", "screen-a", "screen-end"].forEach(function (id) {
      el(id).classList.toggle("hidden", id !== name);
    });
    window.scrollTo(0, 0);
  }

  function stopTimer() {
    if (state.timerId !== null) {
      clearInterval(state.timerId);
      state.timerId = null;
    }
  }

  window.startFlowC = function () {
    stopTimer();
    state.selectedQuestion = "";
    state.cameFromC = false;
    renderCaseList();
    goCStep(0);
    showScreen("screen-c");
  };

  function renderCaseList() {
    const box = el("c-cases");
    box.textContent = "";
    CASES.forEach(function (c, idx) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = c.label;
      btn.onclick = function () {
        state.caseIdx = idx;
        state.barrierIdx = c.barrierIdx;
        goCStep(1);
      };
      box.appendChild(btn);
    });
  }

  window.goCStep = function (step) {
    [0, 1, 2, 3, 4].forEach(function (s) {
      el("c-step-" + s).classList.toggle("hidden", s !== step);
      el("pill-c" + s).classList.toggle("active", s === step);
    });
    const cur = CASES[state.caseIdx];
    if (step === 1) {
      el("c1-context").textContent = cur.context;
      el("c1-next").disabled = true;
      el("c1-feedback").classList.add("hidden");
      const box = el("c1-options");
      box.textContent = "";
      cur.c1.forEach(function (opt) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = opt.text;
        b.onclick = function () {
          Array.from(box.children).forEach(function (x) { x.classList.remove("selected"); });
          b.classList.add("selected");
          const fb = el("c1-feedback");
          if (opt.isEval) {
            fb.textContent = "Wybrałeś ocenę lub etykietę. Zmień ją na opis konkretnego zdarzenia albo wybierz «Nie wiem».";
            fb.classList.remove("hidden");
            el("c1-next").disabled = true;
          } else {
            state.c1DontKnow = !!opt.isDontKnow;
            if (opt.isDontKnow) {
              fb.textContent = "Wybrano «Nie wiem» — nie dopowiadamy faktów. W Kroku 4 użyjesz neutralnego pytania o pamięć z ostatniej rozmowy.";
              fb.classList.remove("hidden");
            } else {
              fb.classList.add("hidden");
            }
            el("c1-next").disabled = false;
          }
        };
        box.appendChild(b);
      });
    } else if (step === 2) {
      el("c2-next").disabled = true;
      const box = el("c2-options");
      box.textContent = "";
      cur.c2.forEach(function (txt) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = txt;
        b.onclick = function () {
          Array.from(box.children).forEach(function (x) { x.classList.remove("selected"); });
          b.classList.add("selected");
          el("c2-next").disabled = false;
        };
        box.appendChild(b);
      });
    } else if (step === 3) {
      el("c3-next").disabled = true;
      el("c3-disprove").classList.add("hidden");
      el("c3-style-box").classList.add("hidden");
      el("c3-style-btn").classList.remove("hidden");
      const box = el("c3-options");
      box.textContent = "";
      cur.c3.forEach(function (item) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = item.label;
        b.onclick = function () {
          Array.from(box.children).forEach(function (x) { x.classList.remove("selected"); });
          b.classList.add("selected");
          const d = el("c3-disprove");
          d.textContent = item.disprove;
          d.classList.remove("hidden");
          el("c3-next").disabled = false;
        };
        box.appendChild(b);
      });
    } else if (step === 4) {
      el("c4-to-a").disabled = true;
      el("c4-feedback").classList.add("hidden");
      const box = el("c4-options");
      box.textContent = "";
      const list = state.c1DontKnow
        ? [{ text: cur.c4DontKnow, bad: false }].concat(cur.c4)
        : cur.c4;
      list.forEach(function (opt) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = opt.text;
        b.onclick = function () {
          Array.from(box.children).forEach(function (x) { x.classList.remove("selected"); });
          b.classList.add("selected");
          const fb = el("c4-feedback");
          if (opt.bad) {
            fb.textContent = "To ocena typu «taki już jest», nie otwarte pytanie. Karta C zawsze kończy się pytaniem do zadania.";
            fb.classList.remove("hidden");
            el("c4-to-a").disabled = true;
          } else {
            fb.classList.add("hidden");
            state.selectedQuestion = opt.text;
            el("c4-to-a").disabled = false;
          }
        };
        box.appendChild(b);
      });
    }
  };

  window.toggleStyleHint = function () {
    el("c3-style-box").classList.remove("hidden");
    el("c3-style-btn").classList.add("hidden");
  };

  window.rejectStyleHint = function () {
    el("c3-style-box").classList.add("hidden");
    el("c3-style-btn").classList.remove("hidden");
  };

  window.proceedCToA = function () {
    state.cameFromC = true;
    state.barrierIdx = CASES[state.caseIdx].barrierIdx;
    openSceneA();
  };

  window.skipToA = function () {
    state.cameFromC = false;
    state.selectedQuestion = "";
    openSceneA();
  };

  function openSceneA() {
    stopTimer();
    renderBarrierTabs();
    loadScene(state.barrierIdx);
    showScreen("screen-a");
  }

  function renderBarrierTabs() {
    const tabs = el("a-barrier-tabs");
    tabs.textContent = "";
    SCENES_A.forEach(function (sc, idx) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "half" + (idx === state.barrierIdx ? " selected" : "");
      b.textContent = sc.name;
      b.onclick = function () {
        state.barrierIdx = idx;
        renderBarrierTabs();
        loadScene(idx);
      };
      tabs.appendChild(b);
    });
  }

  function loadScene(idx) {
    stopTimer();
    const sc = SCENES_A[idx];
    const banner = el("a-from-c-banner");
    banner.textContent = "";
    if (state.cameFromC && state.selectedQuestion) {
      const strong = document.createElement("strong");
      strong.textContent = "Pytanie przeniesione z C (na fikcyjnym przykładzie): ";
      banner.appendChild(strong);
      banner.appendChild(document.createTextNode(state.selectedQuestion));
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }
    el("a-title").textContent = sc.title;
    el("a-context").textContent = sc.context;
    el("a-pressure").textContent = sc.pressure;
    el("a-timer-wrap").classList.toggle("hidden", !sc.hasTimer);
    state.timerSec = 20;
    el("a-timer-val").textContent = "20 s";

    el("a-fact-box").classList.add("hidden");
    el("a-after-trial").classList.add("hidden");
    el("a-example-box").classList.add("hidden");
    el("a-btn-reveal-fact").classList.remove("hidden");
    el("a-reaction-feedback").classList.add("hidden");
  }

  window.startTimer20 = function () {
    stopTimer();
    state.timerSec = 20;
    el("a-timer-val").textContent = "20 s";
    state.timerId = setInterval(function () {
      state.timerSec -= 1;
      if (state.timerSec <= 0) {
        stopTimer();
        el("a-timer-val").textContent = "0 s (czas minął)";
      } else {
        el("a-timer-val").textContent = state.timerSec + " s";
      }
    }, 1000);
  };

  window.revealFact = function () {
    stopTimer();
    const sc = SCENES_A[state.barrierIdx];
    el("a-btn-reveal-fact").classList.add("hidden");
    el("a-fact-text").textContent = sc.fact;
    el("a-fact-box").classList.remove("hidden");
    const box = el("a-reactions");
    box.textContent = "";
    sc.reactions.forEach(function (r) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = r.text;
      b.onclick = function () {
        Array.from(box.children).forEach(function (x) { x.classList.remove("selected"); });
        b.classList.add("selected");
        const fb = el("a-reaction-feedback");
        fb.textContent = r.msg;
        fb.className = r.ok ? "okbox" : "stopbox";
        fb.classList.remove("hidden");
        el("a-after-trial").classList.remove("hidden");
        el("a-choice-check").textContent = sc.choiceCheck;
        el("a-example-box").textContent = sc.example;
      };
      box.appendChild(b);
    });
  };

  window.showExample = function () {
    el("a-example-box").classList.remove("hidden");
  };

  window.repeatSceneA = function () {
    loadScene(state.barrierIdx);
  };

  window.finishSuccess = function () {
    stopTimer();
    el("end-badge").textContent = "Próba zaliczona (fikcyjne ćwiczenie)";
    el("end-title").textContent = "Lider zachował warunek i oddał realny wybór";
    setMessageBox("end-body", "okbox", "Ustalono wynik, granicę i termin, uwzględniono nowy fakt oraz potwierdzono dwie realne metody wykonania. W prawdziwej pracy z kartą delegowania zaplanuj teraz termin próby po korekcie do D21.");
    showScreen("screen-end");
  };

  window.finishInterrupted = function () {
    stopTimer();
    el("end-badge").textContent = "Próba przerwana zgodnie z zasadą";
    el("end-title").textContent = "Zakończono lub zmieniono zadanie bez narzucania metody";
    setMessageBox("end-body", "warn", "Jeśli procedura narzuca jedną metodę albo brakuje dostępu lub czasu, nie zaliczamy próby na siłę. Wybierz inne małe, odwracalne zadanie do D21 albo zakończ bez porady.");
    showScreen("screen-end");
  };

  window.endWithoutAdvice = function (reason) {
    stopTimer();
    el("end-badge").textContent = "Zakończono bez porady";
    el("end-title").textContent = "Brak porady — sesja zakończona bezpiecznie";
    setMessageBox("end-body", "callout", "Powód: " + reason + ". Przy «poszło gładko» pomijamy korektę, a przy «braku odpowiedzi» stan pozostaje niewiadomą (nie przypisujemy automatycznie bariery).");
    showScreen("screen-end");
  };

  window.resetAll = function () {
    stopTimer();
    state.selectedQuestion = "";
    state.cameFromC = false;
    showScreen("screen-home");
  };
})();
</script>
</body>
</html>
"""
    (OUT_DIR / "proba-rozmowy.html").write_text(demo_html, encoding="utf-8")


# ---------------------------------------------------------------------------
# 4. Zacznij tutaj (Word + PDF)
# ---------------------------------------------------------------------------

ZACZNIJ_TUTAJ_MD = """# Zacznij tutaj — pakiet trenera do programu delegowania

Ten folder zawiera komplet gotowych materiałów do przeprowadzenia czterotygodniowego programu delegowania dla grupy **8–12 liderów** — bez logowania do aplikacji i bez otwierania plików technicznych.

---

## 1. Zawartość pakietu i kiedy czego używasz

| Plik w pakiecie | Format | Do czego służy |
|---|---|---|
| `zacznij-tutaj.pdf` / `.docx` | PDF + Word | Krótki przewodnik startowy po plikach i zasadach |
| `instrukcja-trenera.pdf` / `.docx` | PDF + Word | Pełna instrukcja krok po kroku (`D0 → D7 → D14 → D22–28 → D29+`), rozmowa z HR i checklista |
| `rozbior-sytuacji.pdf` / `.docx` | PDF + Word (1 str. A4) | Karta C dla lidera na D14: 4 kroki rozbioru sytuacji przed rozmową (zostaje u lidera) |
| `proba-rozmowy.pdf` / `.docx` | PDF + Word | Scenki A na D14 dla trenera (3 bariery, zmiana założenia, realny wybór, przerwanie) |
| `proba-rozmowy.html` | HTML offline | Samodzielne demo na telefon (360 px, offline, fikcyjne wybory, wydruk C → A) |
| `delegowanie-do-druku-z-mocna-strona.pdf` / `.docx` | PDF + Word (1 str. A4) | Karta ćwiczenia do wydruku (1 strona A4) dla grup pracujących z mocną stroną |
| `delegowanie-do-druku-bez-profilu.pdf` / `.docx` | PDF + Word (1 str. A4) | Karta ćwiczenia do wydruku (1 strona A4) dla grup bez profilu |
| `delegowanie-do-telefonu.pdf` / `.docx` | PDF + Word | Warianty tekstowe do skopiowania do notatnika lub komunikatora w telefonie lidera |
| `delegowanie-zasady-i-przyklady.pdf` / `.docx` | PDF + Word | Zasady w pigułce, przykład wzorcowy, tabela kwalifikacji odpowiedzi i 2 fikcyjne rozmowy treningowe |
| `pomiar.xlsx` | Excel | Arkusz klienta z gotowymi formułami (przed startem wyczyść dane fikcyjne wg zakładki `5_Instrukcja_i_Retencja`) |
| `raport-hr.docx` / `.pdf` | Word + PDF (1 str. A4) | Wzorcowy jednostronicowy raport decyzji HR (czcionka **11 pt**, marginesy **15 mm**) |
| `rejestr-grup.xlsx` | Excel | Pusty rejestr grup dla trenera/partnera (terminy, sumy bez danych osobowych i rozliczenia) |

---

## 2. Kolejność działania w 5 krokach

1. **Przeczytaj `instrukcja-trenera.pdf`** przed warsztatem i zaplanuj terminy (`D0`, `D7`, `D14`, okno `D22–28`, `D29+`, rozmowa HR po `D42`).
2. **Wyczyść fikcyjne dane w `pomiar.xlsx`** przed Dniem 0 zgodnie z zakładką `5_Instrukcja_i_Retencja` (nie usuwaj formuł) i wpisz kody uczestników `L-01`–`L-12` oraz stałą `N` w `1_Podsumowanie_Sumy!B12`.
3. **Na koniec warsztatu (Dzień 0)** wydaj liderom wybraną kartę do druku (`1 strona A4`) albo wariant z `delegowanie-do-telefonu.docx`. W **Dniu 14** przy korekcie użyj **Karty C** (`rozbior-sytuacji.pdf` — zostaje u lidera), **scenek A** (`proba-rozmowy.pdf`) lub demo offline **`proba-rozmowy.html`**. Treść zadania zostaje wyłącznie u lidera.
4. **Po Tygodniu 4 (`D29+`)** zbierz wyniki, sprawdź w `pomiar.xlsx` zgodność `B13` i `B14` (`OK`), uzupełnij w `raport-hr.docx` realne liczby (bez wpisywania decyzji i `[x]` przed spotkaniem) i wydrukuj / zapisz jako **1 stronę A4**.
5. **Po decyzji na spotkaniu HR** dopisz decyzję w `pomiar.xlsx` (`B38:B40`) i w `raport-hr.docx`, wyślij sponsorowi HR końcową wersję PDF (1 strona A4), a do TalentPilot przekaż wyłącznie sumy zbiorcze bez nazwisk.

---

## 3. Najważniejsze zasady i rozliczenie

- **Prywatność:** w raportach i plikach przekazywanych dalej nie ma nazwisk pracowników, treści zadań, nazw talentów ani podgrup poniżej 5 osób. Arkusz `pomiar.xlsx` zostaje u klienta i jest usuwany do 30 dni po decyzji HR.
- **Dwie próby w tym samym oknie (`D0–D7` oraz `D22–D28`):** do zakładki `2_Uczestnicy_Klient` wpisujesz wyłącznie próbę zaliczoną, a do `3_Rejestr_Zdarzen_Klient` wszystkie zgłoszenia chronologicznie.
- **Brak ponaglania w Tygodniu 4 (`D22–D28`):** nie przypominasz liderom indywidualnie; o wynik pytasz dopiero od Dnia 29.
- **Ceny i rozliczenie:** cenę końcową dla sponsora HR ustala samodzielnie Twoja firma partnerska (kwota dla HR nie jest wpisana na sztywno). Opłata programowa dla TalentPilot wynosi **1 500 zł netto za grupę**.

---

## 4. Edycja w Wordzie i zapis do PDF

- Pola w `raport-hr.docx` oraz w kartach `delegowanie-do-druku-z-mocna-strona.docx` i `delegowanie-do-druku-bez-profilu.docx` (nazwa firmy, kody, daty, liczby, decyzja HR) możesz bezpośrednio edytować w Microsoft Word, LibreOffice Writer lub Apple Pages.
- Aby po edycji `raport-hr.docx` zachować **1 stronę A4**, użyj **czcionki 11 pt i marginesów 15 mm**, a następnie wybierz *Plik → Zapisz jako / Eksportuj jako PDF*.
"""


def build_zacznij_tutaj() -> None:
    blocks = parse_markdown_blocks(ZACZNIJ_TUTAJ_MD)
    title = "Zacznij tutaj — pakiet trenera do programu delegowania"
    docx_path = OUT_DIR / "zacznij-tutaj.docx"
    pdf_path = OUT_DIR / "zacznij-tutaj.pdf"

    doc = configure_a4_document(margin_mm=14.0, base_pt=9.5, title=title)
    render_blocks_to_docx(doc, blocks, body_pt=9.5, table_pt=8.5, content_width_mm=182.0, compact=True)
    save_docx_clean(doc, docx_path)

    if not convert_docx_via_soffice_if_available(docx_path, OUT_DIR):
        extra_css = """
        body { line-height: 1.16; }
        h1 { font-size: 13.5pt; margin-bottom: 4pt; }
        h2 { font-size: 11pt; margin: 6pt 0 2.5pt 0; }
        hr { margin: 4pt 0; }
        p { margin-bottom: 3pt; }
        th, td { padding: 2.5pt 4pt; }
        ul.md-list li { margin-bottom: 1.5pt; }
        """
        html_to_pdf_chrome(
            render_blocks_to_html(blocks),
            pdf_path,
            margin_mm=14.0,
            font_pt=9.5,
            table_pt=8.5,
            extra_css=extra_css,
            title=title,
        )


# ---------------------------------------------------------------------------
# 5. Arkusz pomiar.xlsx (kopia z zachowaniem wyliczonych wartości) + pusty rejestr-grup.xlsx
# ---------------------------------------------------------------------------

def copy_pomiar_xlsx() -> None:
    src = PILOT_DIR / "pomiar.xlsx"
    dst = OUT_DIR / "pomiar.xlsx"
    shutil.copy2(src, dst)


def build_rejestr_grup_xlsx() -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rejestr_Grup"
    ws.views.sheetView[0].showGridLines = True

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    navy_fill = PatternFill("solid", fgColor=NAVY_HEX)
    tint_fill = PatternFill("solid", fgColor="F8FAFC")
    head_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=13, bold=True, color=NAVY_HEX)
    sub_font = Font(name="Calibri", size=10, italic=True, color=SLATE_HEX)
    body_font = Font(name="Calibri", size=10, color=TEXT_HEX)

    ws["A1"] = "Rejestr grup pilotażowych — pusty wzór dla trenera i partnera (bez danych osobowych)"
    ws["A1"].font = title_font
    ws["A2"] = (
        "Cenę końcową dla HR ustala partner (pole opcjonalne). "
        "Opłata programowa dla TalentPilot: 1 500 zł netto za grupę. "
        "Nie wpisuj imion, nazwisk ani treści zadań."
    )
    ws["A2"].font = sub_font

    columns = [
        ("grupa_id", 14, "@"),
        ("pracodawca_id", 15, "@"),
        ("trener_kod", 13, "@"),
        ("powrot_pracodawcy", 18, "@"),
        ("etap_zamowienia", 18, "@"),
        ("data_oferty", 14, "yyyy-mm-dd"),
        ("kwota_oferty_hr_netto_pln", 24, "#,##0"),
        ("cena_talentpilot_netto_pln", 24, "#,##0"),
        ("data_zaliczki", 14, "yyyy-mm-dd"),
        ("kwota_zaliczki_netto_pln", 22, "#,##0"),
        ("data_pelnej_wplaty", 16, "yyyy-mm-dd"),
        ("kwota_wplacona_razem_netto_pln", 26, "#,##0"),
        ("powod_odmowy", 22, "@"),
        ("sciezka_narzedzi", 26, "@"),
        ("data_d0_start", 14, "yyyy-mm-dd"),
        ("data_d7", 13, "yyyy-mm-dd"),
        ("data_d14", 13, "yyyy-mm-dd"),
        ("data_d28_koniec", 15, "yyyy-mm-dd"),
        ("data_rozmowy_hr", 16, "yyyy-mm-dd"),
        ("n_zaproszonych_d0", 18, "0"),
        ("proby_1_do_d7", 15, "0"),
        ("powtorki_d22_28", 16, "0"),
        ("braki_danych_grupy", 18, "0"),
        ("glowne_bariery", 28, "@"),
        ("hr_przed_spelnione", 18, "0"),
        ("hr_przed_dostepne", 18, "0"),
        ("hr_po_spelnione", 17, "0"),
        ("hr_po_dostepne", 17, "0"),
        ("decyzja_hr", 20, "@"),
        ("data_kolejnej_grupy", 18, "yyyy-mm-dd"),
        ("uwagi", 32, "@"),
    ]

    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[4].height = 28

    for idx, (col_name, width, num_fmt) in enumerate(columns, start=1):
        cell = ws.cell(row=4, column=idx, value=col_name)
        cell.font = head_font
        cell.fill = navy_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(idx)].width = width

        for r in range(5, 25):
            d_cell = ws.cell(row=r, column=idx, value=None)
            d_cell.font = body_font
            d_cell.border = border
            d_cell.number_format = num_fmt
            if r % 2 == 0:
                d_cell.fill = tint_fill
            d_cell.alignment = Alignment(vertical="center")

    ws.freeze_panes = "D5"

    # Walidacje rozwijane dla głównych pól słownikowych
    validations = [
        ("D5:D24", '"tak,nie"'),
        ("E5:E24", '"oferta,zaliczka,pelna_wplata,odmowa,anulowana"'),
        ("N5:N24", '"kalendarz_i_arkusz,kalendarz_arkusz_i_aplikacja"'),
        ("AC5:AC24", '"kolejna grupa,decyzja odroczona,brak kontynuacji,oczekuje"'),
    ]
    for sqref, formula1 in validations:
        dv = DataValidation(type="list", formula1=formula1, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(sqref)

    # Druga zakładka: Słownik pól i zasady
    ws2 = wb.create_sheet("Slownik_Pol")
    ws2.column_dimensions["A"].width = 30
    ws2.column_dimensions["B"].width = 72
    ws2["A1"] = "Słownik pól rejestru grup i zasady rozliczeń"
    ws2["A1"].font = title_font

    guide_rows = [
        ("grupa_id", "Kod grupy nadany przez opiekuna w TalentPilot przed startem (np. GRP-2026-01)."),
        ("pracodawca_id", "Kod pracodawcy bez nazwy wrażliwej lub wewnętrzny kod firmy klienta."),
        ("trener_kod", "Kod trenera prowadzącego grupę (np. TRN-01)."),
        ("powrot_pracodawcy", "tak / nie — czy ten sam pracodawca uruchamia kolejną grupę po poprzedniej."),
        ("etap_zamowienia", "oferta | zaliczka | pelna_wplata | odmowa | anulowana."),
        ("kwota_oferty_hr_netto_pln", "Opcjonalna kwota końcowa oferty dla HR ustalona samodzielnie przez partnera (PLN netto)."),
        ("cena_talentpilot_netto_pln", "Stała opłata programowa dla TalentPilot: 1500 PLN netto za grupę."),
        ("sciezka_narzedzi", "kalendarz_i_arkusz | kalendarz_arkusz_i_aplikacja."),
        ("data_d0_start .. data_rozmowy_hr", "Daty etapów w formacie YYYY-MM-DD (rozmowa HR po zebraniu próbki od D29, najpóźniej po D42)."),
        ("n_zaproszonych_d0 .. braki_danych_grupy", "Wyłącznie sumy zbiorcze z zakładki 1_Podsumowanie_Sumy arkusza pomiar.xlsx (bez nazwisk)."),
        ("glowne_bariery", "1–2 najczęstsze kategorie barier z grupy (bez liczb i bez małych podgrup < 5 osób)."),
        ("hr_przed_* / hr_po_*", "Liczba spraw spełniających komplet 3 kryteriów oraz liczba spraw dostępnych w obu pulach."),
        ("decyzja_hr", "kolejna grupa | decyzja odroczona | brak kontynuacji | oczekuje."),
        ("uwagi", "Dodatkowe informacje bez danych osobowych (np. dopisek przy próbie HR < 5 spraw do dnia 42)."),
    ]
    ws2.cell(3, 1, "Pole").font = head_font
    ws2.cell(3, 1).fill = navy_fill
    ws2.cell(3, 2, "Opis i dozwolone wartości").font = head_font
    ws2.cell(3, 2).fill = navy_fill
    for idx, (k, v) in enumerate(guide_rows, start=4):
        c1 = ws2.cell(idx, 1, k)
        c2 = ws2.cell(idx, 2, v)
        c1.font = Font(name="Calibri", size=10, bold=True, color=TEXT_HEX)
        c2.font = body_font
        c1.border = border
        c2.border = border
        c2.alignment = Alignment(wrap_text=True, vertical="center")

    wb.save(OUT_DIR / "rejestr-grup.xlsx")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    build_zacznij_tutaj()
    build_delegowanie_package()
    build_rozbior_sytuacji()
    build_proba_rozmowy()
    build_demo_html()
    build_raport_hr()
    build_instrukcja_trenera()
    copy_pomiar_xlsx()
    build_rejestr_grup_xlsx()

    print("Wygenerowano pakiet w:", OUT_DIR)
    for p in sorted(OUT_DIR.iterdir()):
        print(" -", p.name, f"({p.stat().st_size} B)")


if __name__ == "__main__":
    main()
