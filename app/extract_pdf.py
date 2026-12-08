"""Small-footprint, offline extraction for born-digital academic PDFs.

This is deliberately a heuristic fallback, not a replacement for GROBID layout analysis.
"""
from __future__ import annotations

import io
import re
from collections import Counter

from pypdf import PdfReader

MAX_PAGES = 160
END_HEADING = re.compile(r"^(?:(?:\d+[.)]\s+)?(?:references|bibliography|works cited|literature cited|参考文献))\s*:?$", re.I)
START_HEADING = re.compile(r"^(?:(?:1[.)]?\s+|i[.)]?\s+)?introduction|背景|はじめに|序論)\s*:?$", re.I)
HEADING = re.compile(r"^(?:(?:[1-9]\d*(?:\.[1-9]\d*)*[.)]?|[IVX]+[.)])\s+)[A-Z\u3040-\u9fff].{1,110}$", re.I)
IGNORE_LINES = re.compile(r"^(?:doi:|https?://|©|copyright\b|published\b|received\b|accepted\b|keywords?\s*[:：]|corresponding author\b)", re.I)
ABSTRACT = re.compile(r"^(?:abstract|概要|要旨)\s*[:：]?\s*$", re.I)


def _lines(page) -> list[str]:
    try:
        content = page.extract_text(extraction_mode="layout")
    except (TypeError, ValueError):
        content = page.extract_text()
    return [" ".join(line.split()) for line in (content or "").splitlines() if line.strip()]


def _font_sizes(page) -> dict[str, float]:
    """Find typical font size of text fragments on the first page."""
    sizes = {}
    def collect(text, cm, tm, font_dict, size):
        value = " ".join((text or "").split())
        if value:
            sizes[value] = max(sizes.get(value, 0.0), float(size or 0.0))
    try:
        page.extract_text(visitor_text=collect)
    except Exception:
        pass
    return sizes


def _title(lines: list[str], metadata_title: str, fonts: dict[str, float]) -> str:
    # Ignore publication and author boilerplate before trying top-of-page lines.
    possible = []
    for i, line in enumerate(lines[:36]):
        if ABSTRACT.match(line) or START_HEADING.match(line):
            break
        if IGNORE_LINES.match(line) or re.match(r"^(?:article|research article|open access|original article|vol\.?|volume|issue|issn|journal of|preprint)\b", line, re.I):
            continue
        if re.search(r"\b(?:university|institute|department|@|orcid|https?://)\b", line, re.I):
            continue
        if re.fullmatch(r"\d+(?:\s*[-–]\s*\d+)?", line):
            continue
        if 12 <= len(line) <= 190:
            possible.append((i, line))
    if possible:
        # Prefer large type over authors, affiliations and journal metadata.
        # Font metadata is advisory: some PDFs do not expose it reliably.
        candidates = [(i, t, fonts.get(t, 0)) for i, t in possible]
        sizes = [v for v in fonts.values() if v > 0]
        if sizes:
            ordered = sorted(sizes)
            mid = ordered[len(ordered) // 2]
            best = max(candidates, key=lambda item: item[2])
            if best[2] >= mid + 2.0 and best[2] >= 11.0:
                i0, t0, selected_size = best
                title_lines = [t0]
                last_i = i0
                for i, t, fs in candidates:
                    if i <= i0: continue
                    if i > last_i + 1 or fs < selected_size * .83: break
                    title_lines.append(t)
                    last_i = i
                return " ".join(title_lines)
        # Fallback for untagged PDFs: take the first title-like line.
        first_i, first = possible[0]
        title_lines = [first]
        for i, line in possible[1:]:
            if i > first_i + 2 or len(" ".join(title_lines)) + len(line) > 230:
                break
            if len(line) < 10 or len(line.split()) > 25 or "@" in line:
                break
            title_lines.append(line)
            first_i = i
        return " ".join(title_lines).strip()
    return (metadata_title or "").strip()


def extract_pdf(pdf_bytes: bytes) -> dict:
    reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
    if reader.is_encrypted:
        raise ValueError("暗号化されたPDFには対応していません。")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError(f"{MAX_PAGES}ページ以下のPDFを指定してください。")
    pages = [_lines(page) for page in reader.pages]
    if not any(pages):
        raise ValueError("PDFに文字情報がありません。スキャンPDFにはOCRが必要です。")
    meta_title = str(reader.metadata.title or "") if reader.metadata else ""
    title = _title(pages[0], meta_title, _font_sizes(reader.pages[0]))
    # Remove repetitive running headers and footers (per-page repeated strings).
    repeated = Counter(line for page in pages for line in (page[:2] + page[-2:]) if len(line) < 100)
    boilerplate = {x for x, n in repeated.items() if n >= 3}
    lines = []
    for p in pages:
        for line in p:
            if line in boilerplate or re.fullmatch(r"(?:page\s*)?\d+", line, re.I):
                continue
            lines.append(line)

    # Start body at first Introduction heading; omit abstract and title page.
    start = next((i for i, line in enumerate(lines) if START_HEADING.match(line)), None)
    if start is None:
        abstract = next((i for i, line in enumerate(lines) if ABSTRACT.match(line)), None)
        if abstract is not None:
            start = next((i for i in range(abstract + 1, len(lines)) if HEADING.match(lines[i]) and not IGNORE_LINES.match(lines[i])), None)
    if start is None:
        # Last resort: preserve text, but warn that section segmentation is approximate.
        start = 0
    end = next((i for i in range(start + 1, len(lines)) if END_HEADING.match(lines[i])), len(lines))
    text_lines = lines[start:end]
    if start == 0 and title:
        for i in range(min(len(text_lines), 15)):
            if title.startswith(text_lines[i]):
                text_lines = text_lines[i+1:]
                break

    blocks = []
    paragraph = []
    def flush():
        if paragraph:
            blocks.append({"kind": "paragraph", "text": " ".join(paragraph).strip()})
            paragraph.clear()
    for line in text_lines:
        if ABSTRACT.match(line) and start == 0:
            continue
        if IGNORE_LINES.match(line):
            continue
        if START_HEADING.match(line) or HEADING.match(line):
            flush()
            blocks.append({"kind": "heading", "text": line})
        else:
            # Use one line per paragraph only when ended with punctuation; preserve continuity otherwise.
            paragraph.append(line)
            if len(" ".join(paragraph)) > 1500:
                flush()
    flush()
    body = "\n\n".join(b["text"] for b in blocks)
    if not body.strip():
        raise ValueError("本文を抽出できませんでした。")
    return {"title": title, "body": body, "blocks": blocks, "characters": len(body),
            "paragraph_count": sum(b["kind"] == "paragraph" for b in blocks),
            "engine": "pypdf", "warning": "軽量解析のため、2段組の読み順や本文境界は完全ではありません。"}
