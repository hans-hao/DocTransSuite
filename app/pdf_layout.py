from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import median

from pdf_ocr_engine import OcrLine, PageOcrResult


HEADER_RATIO = 0.12
FOOTER_BOTTOM_MARGIN = 76.0

LINE_GAP_FACTOR = 1.45
INDENT_THRESHOLD = 12.0

CHAPTER_RE = re.compile(r"^\s*Chapter\s*\d+\s*$", re.IGNORECASE)
PAGE_NUM_RE = re.compile(
    r"^\s*(?:[—-]?\s*)?(?:\d+[-–])?\d{1,4}(?:\s*[—-])?\s*$"
)
DOC_ID_RE = re.compile(
    r"^\s*ATP\s*\d+[-/]?\d*(?:/MCTP\s*\d+[-/]?\d+[A-Z]?)?\s*$",
    re.IGNORECASE,
)
DATE_RE = re.compile(r"\b\d{1,2}\s*[A-Za-z]+\s*\d{4}\b")
NUMBERED_HEADING_RE = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+[A-Z]")
SENTENCE_END_RE = re.compile(r"[.!?。！？]\s*$")
BULLET_ONLY_RE = re.compile(r"^\s*[•●·▪◦]\s*$")
BULLET_PREFIX_RE = re.compile(r"^\s*(?:[•●·▪◦]|\d+[.)])\s+")

GLUE_PATTERNS = [
    (re.compile(r"\bChapter(\d+)\b"), r"Chapter \1"),
    (re.compile(r"\bATP(\d)"), r"ATP \1"),
    (re.compile(r"\bMCTP(\d)"), r"MCTP \1"),
    (re.compile(r"\b(\d{1,2})([A-Za-z]+)(\d{4})\b"), r"\1 \2 \3"),
]


@dataclass
class LayoutBlock:
    block_id: str
    page_index: int
    kind: str
    text: str
    bbox: tuple[float, float, float, float]
    confidence: float
    lines: list[OcrLine] = field(default_factory=list)
    skip_translation: bool = False


@dataclass
class PageLayout:
    page_index: int
    width: float
    height: float
    blocks: list[LayoutBlock] = field(default_factory=list)


def line_height(line: OcrLine) -> float:
    return max(1.0, line.bbox[3] - line.bbox[1])


def line_left(line: OcrLine) -> float:
    return line.bbox[0]


def line_right(line: OcrLine) -> float:
    return line.bbox[2]


def clean_text(text: str) -> str:
    t = text.strip()
    t = re.sub(r"\s+", " ", t)
    for pat, rep in GLUE_PATTERNS:
        t = pat.sub(rep, t)
    return t.strip()


def join_lines(lines: list[OcrLine]) -> str:
    parts: list[str] = []

    for ln in lines:
        s = clean_text(ln.text)
        if not s:
            continue

        if not parts:
            parts.append(s)
            continue

        prev = parts[-1]
        if SENTENCE_END_RE.search(prev):
            parts.append(s)
        else:
            parts[-1] = prev + " " + s

    return " ".join(parts).strip()


def merge_bboxes(
    lines: list[OcrLine],
) -> tuple[float, float, float, float]:
    return (
        min(l.bbox[0] for l in lines),
        min(l.bbox[1] for l in lines),
        max(l.bbox[2] for l in lines),
        max(l.bbox[3] for l in lines),
    )


def avg_conf(lines: list[OcrLine]) -> float:
    if not lines:
        return 0.0
    return sum(l.confidence for l in lines) / len(lines)


def is_header_line(line: OcrLine, page_height: float) -> bool:
    return line.bbox[1] < page_height * HEADER_RATIO


def is_footer_line(line: OcrLine, page_height: float) -> bool:
    return line.bbox[3] >= page_height - FOOTER_BOTTOM_MARGIN


def looks_like_chapter(text: str) -> bool:
    return bool(CHAPTER_RE.match(clean_text(text)))


def looks_like_heading(text: str) -> bool:
    t = clean_text(text)
    if not t:
        return False
    if looks_like_chapter(t):
        return True
    if NUMBERED_HEADING_RE.match(t):
        return True

    letters = [c for c in t if c.isalpha()]
    if letters:
        upper_ratio = sum(c.isupper() for c in letters) / len(letters)
        if upper_ratio > 0.85 and len(t) <= 90:
            return True

    return False


def looks_like_doc_id(text: str) -> bool:
    return bool(DOC_ID_RE.match(clean_text(text)))


def looks_like_date(text: str) -> bool:
    return bool(DATE_RE.search(clean_text(text)))


def looks_like_page_number(text: str) -> bool:
    t = clean_text(text)
    if not t:
        return False

    if re.fullmatch(r"\d{1,4}", t):
        return True

    if re.fullmatch(r"[—–-]\s*\d{1,4}\s*[—–-]", t):
        return True

    return False


def is_bullet_only(line: OcrLine) -> bool:
    return bool(BULLET_ONLY_RE.match(clean_text(line.text)))


def split_trailing_heading_lines(
    lines: list[OcrLine],
) -> tuple[list[OcrLine], list[OcrLine]]:
    if not lines:
        return lines, []

    last = lines[-1]
    raw = clean_text(last.text)
    if not raw:
        return lines, []

    if (
        looks_like_doc_id(raw)
        or looks_like_date(raw)
        or looks_like_page_number(raw)
        or looks_like_chapter(raw)
    ):
        return lines, []

    letters = [c for c in raw if c.isalpha()]
    if letters:
        upper_ratio = sum(c.isupper() for c in letters) / len(letters)
        if (
            upper_ratio > 0.85
            and len(raw) >= 12
            and not SENTENCE_END_RE.search(raw)
        ):
            return lines[:-1], [last]

    return lines, []


def group_body_lines(
    lines: list[OcrLine],
) -> list[list[OcrLine]]:
    sorted_lines = sorted(lines, key=lambda l: (l.bbox[1], l.bbox[0]))

    merged: list[list[OcrLine]] = []
    pending_bullet: OcrLine | None = None

    for ln in sorted_lines:
        if is_bullet_only(ln):
            pending_bullet = ln
            continue

        if pending_bullet is not None:
            dy = ln.bbox[1] - pending_bullet.bbox[1]
            dx = ln.bbox[0] - pending_bullet.bbox[0]
            if -5 <= dy <= 18 and dx >= 0:
                ln.text = "• " + ln.text
                pending_bullet = None
            else:
                pending_bullet.text = ""
                pending_bullet = None

        if not merged:
            merged.append([ln])
            continue

        current = merged[-1]
        ref_h = median([line_height(x) for x in current])
        prev = current[-1]
        gap = ln.bbox[1] - prev.bbox[3]
        indent_delta = line_left(ln) - line_left(prev)

        same_paragraph = (
            gap <= ref_h * LINE_GAP_FACTOR
            and indent_delta < INDENT_THRESHOLD
        )

        if SENTENCE_END_RE.search(clean_text(prev.text)) and indent_delta > 4:
            same_paragraph = False

        if same_paragraph:
            current.append(ln)
        else:
            merged.append([ln])

    if pending_bullet is not None:
        pending_bullet.text = ""

    for g in merged:
        g.sort(key=lambda l: (l.bbox[1], l.bbox[0]))

    return merged


def build_page_layout(
    page: PageOcrResult,
    page_width: float,
    page_height: float,
) -> PageLayout:
    layout = PageLayout(
        page_index=page.page_index,
        width=page_width,
        height=page_height,
    )

    header_lines: list[OcrLine] = []
    footer_lines: list[OcrLine] = []
    body_lines: list[OcrLine] = []

    for ln in page.lines:
        if is_header_line(ln, page_height):
            header_lines.append(ln)
        elif is_footer_line(ln, page_height):
            footer_lines.append(ln)
        else:
            body_lines.append(ln)

    header_lines.sort(key=lambda l: (l.bbox[1], l.bbox[0]))
    for ln in header_lines:
        text = clean_text(ln.text)
        if not text:
            continue

        if looks_like_chapter(text):
            kind = "heading"
            skip = False
        else:
            kind = "header"
            skip = True

        layout.blocks.append(
            LayoutBlock(
                block_id=f"p{page.page_index + 1:03d}-h{len(layout.blocks) + 1:03d}",
                page_index=page.page_index,
                kind=kind,
                text=text,
                bbox=ln.bbox,
                confidence=ln.confidence,
                lines=[ln],
                skip_translation=skip,
            )
        )

    for g in group_body_lines(body_lines):
        body_part, heading_part = split_trailing_heading_lines(g)

        if body_part:
            text = join_lines(body_part)
            if text:
                kind = "heading" if looks_like_heading(text) else "body"
                layout.blocks.append(
                    LayoutBlock(
                        block_id=f"p{page.page_index + 1:03d}-b{len(layout.blocks) + 1:03d}",
                        page_index=page.page_index,
                        kind=kind,
                        text=text,
                        bbox=merge_bboxes(body_part),
                        confidence=avg_conf(body_part),
                        lines=body_part,
                        skip_translation=False,
                    )
                )

        if heading_part:
            text = join_lines(heading_part)
            if text:
                layout.blocks.append(
                    LayoutBlock(
                        block_id=f"p{page.page_index + 1:03d}-t{len(layout.blocks) + 1:03d}",
                        page_index=page.page_index,
                        kind="heading",
                        text=text,
                        bbox=merge_bboxes(heading_part),
                        confidence=avg_conf(heading_part),
                        lines=heading_part,
                        skip_translation=False,
                    )
                )

    footer_lines.sort(key=lambda l: (l.bbox[1], l.bbox[0]))
    for ln in footer_lines:
        text = clean_text(ln.text)
        if not text:
            continue

        layout.blocks.append(
            LayoutBlock(
                block_id=f"p{page.page_index + 1:03d}-f{len(layout.blocks) + 1:03d}",
                page_index=page.page_index,
                kind="footer",
                text=text,
                bbox=ln.bbox,
                confidence=ln.confidence,
                lines=[ln],
                skip_translation=True,
            )
        )

    layout.blocks.sort(key=lambda b: (b.bbox[1], b.bbox[0]))
    return layout


def build_layouts(
    pages: list[tuple[PageOcrResult, float, float]],
) -> list[PageLayout]:
    return [
        build_page_layout(p, w, h)
        for p, w, h in pages
    ]