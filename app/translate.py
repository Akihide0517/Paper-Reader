"""Optional non-LLM machine translation via a user-configured LibreTranslate API."""
from __future__ import annotations

import re
from collections.abc import Iterator
import httpx

MAX_CHUNK_CHARS = 850


def _split_large(text: str, limit: int) -> Iterator[str]:
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        candidates = [window.rfind(sep, int(limit * .55)) for sep in ("。", "！", "？", ". ", "? ", "! ", "; ", "、", ", ", " ")]
        point = max(candidates)
        cut = point + 1 if point >= 0 else limit
        if cut < int(limit * .55):
            cut = limit
        yield remaining[:cut].strip()
        remaining = remaining[cut:].strip()
    if remaining:
        yield remaining


def make_chunks(body: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    if not isinstance(body, str):
        raise TypeError("body must be str")
    if max_chars < 100:
        raise ValueError("max_chars too small")
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    chunks = []
    current = []
    size = 0
    for paragraph in paragraphs:
        for segment in _split_large(paragraph, max_chars):
            extra = len(segment) + (2 if current else 0)
            if current and size + extra > max_chars:
                chunks.append("\n\n".join(current))
                current = []
                size = 0
            current.append(segment)
            size += extra
    if current:
        chunks.append("\n\n".join(current))
    return chunks


async def translate_text(client: httpx.AsyncClient, *, base_url: str, api_key: str, text: str) -> str:
    body = {"q": text, "source": "en", "target": "ja", "format": "text"}
    if api_key:
        body["api_key"] = api_key
    r = await client.post(f"{base_url.rstrip('/')}/translate", json=body)
    r.raise_for_status()
    result = r.json().get("translatedText")
    if not isinstance(result, str) or not result.strip():
        raise ValueError("翻訳APIが有効な訳文を返しませんでした。")
    return result.strip()
