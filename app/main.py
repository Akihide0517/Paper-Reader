"""Paper Reader, no LLM required. Self-hostable on a low-memory web server."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.extract_pdf import extract_pdf
from app.parse_tei import parse_tei
from app.translate import make_chunks, translate_text

ROOT = Path(__file__).resolve().parent
GROBID_URL = os.getenv("GROBID_URL", "").rstrip("/")
EXTRACTION_ENGINE = os.getenv("EXTRACTION_ENGINE", "pypdf").strip().lower()
TRANSLATION_PROVIDER = os.getenv("TRANSLATION_PROVIDER", "browser").strip().lower()
LIBRETRANSLATE_URL = os.getenv("LIBRETRANSLATE_URL", "").rstrip("/")
LIBRETRANSLATE_API_KEY = os.getenv("LIBRETRANSLATE_API_KEY", "")
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_TEXT_CHARS = 600_000
logger = logging.getLogger("paper-reader")
app = FastAPI(title="Paper Reader (No LLM)", version="2.0.0", docs_url="/api/docs", redoc_url=None)

class TranslateRequest(BaseModel):
    title: str = Field(default="", max_length=2000)
    body: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")

@app.get("/styles.css")
async def styles():
    return FileResponse(ROOT / "static" / "styles.css", media_type="text/css")

@app.get("/app.js")
async def js():
    return FileResponse(ROOT / "static" / "app.js", media_type="application/javascript")

@app.get("/api/config")
async def config():
    return {"extraction_engine": EXTRACTION_ENGINE, "translation_provider": TRANSLATION_PROVIDER,
            "libretranslate_configured": bool(LIBRETRANSLATE_URL), "max_upload_mb": 30}

@app.get("/api/health")
async def health():
    extract_ok = EXTRACTION_ENGINE == "pypdf"
    translate_ok = TRANSLATION_PROVIDER == "browser"
    async with httpx.AsyncClient(timeout=4.0) as client:
        if EXTRACTION_ENGINE == "grobid" and GROBID_URL:
            try:
                r = await client.get(f"{GROBID_URL}/api/isalive")
                extract_ok = r.is_success
            except httpx.HTTPError:
                extract_ok = False
        if LIBRETRANSLATE_URL:
            try:
                r = await client.get(f"{LIBRETRANSLATE_URL}/languages")
                translate_ok = r.is_success
            except httpx.HTTPError:
                translate_ok = False
    return {"extraction": extract_ok, "backend_translation": translate_ok if LIBRETRANSLATE_URL else False,
            "extraction_engine": EXTRACTION_ENGINE}

@app.post("/api/extract")
async def extract(pdf: UploadFile = File(...)):
    if not (pdf.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDFファイルを選択してください。")
    data = await pdf.read(MAX_PDF_BYTES + 1)
    await pdf.close()
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDFは30MB以下にしてください。")
    if not data.lstrip().startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="PDF形式のファイルではありません。")
    if EXTRACTION_ENGINE == "grobid":
        if not GROBID_URL:
            raise HTTPException(status_code=503, detail="GROBID_URLが設定されていません。")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0)) as client:
                response = await client.post(
                    f"{GROBID_URL}/api/processFulltextDocument",
                    files={"input": ("paper.pdf", data, "application/pdf")},
                    data={"consolidateHeader": "0", "consolidateCitations": "0", "dehyphenate": "1"},
                )
                response.raise_for_status()
            result = parse_tei(response.content)
            result["engine"] = "GROBID"
            return result
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"GROBIDと通信できません: {type(exc).__name__}") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if EXTRACTION_ENGINE != "pypdf":
        raise HTTPException(status_code=503, detail="不明なPDF解析方式が設定されています。")
    try:
        # PDF parsing is CPU-bound and should not block the web event loop.
        return await asyncio.to_thread(extract_pdf, data)
    except Exception as exc:
        logger.info("PDF parse failed: %s", type(exc).__name__)
        raise HTTPException(status_code=422, detail=f"PDFを抽出できません: {exc}") from exc


def _line(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False) + "\n"

@app.post("/api/translate")
async def translate(request: Request, payload: TranslateRequest):
    if not LIBRETRANSLATE_URL:
        raise HTTPException(status_code=503, detail="LibreTranslateの接続先が未設定です。ブラウザ翻訳を利用してください。")
    chunks = make_chunks(payload.body)

    async def stream():
        yield _line({"type": "start", "total": len(chunks), "provider": "LibreTranslate"})
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=8.0)) as client:
                if payload.title.strip():
                    title = await translate_text(client, base_url=LIBRETRANSLATE_URL,
                                                 api_key=LIBRETRANSLATE_API_KEY, text=payload.title)
                    yield _line({"type": "title", "text": title})
                for i, part in enumerate(chunks):
                    if await request.is_disconnected():
                        return
                    translation = await translate_text(client, base_url=LIBRETRANSLATE_URL,
                                                       api_key=LIBRETRANSLATE_API_KEY, text=part)
                    yield _line({"type": "chunk", "index": i, "total": len(chunks), "text": translation})
                yield _line({"type": "complete", "total": len(chunks)})
        except asyncio.CancelledError:
            return
        except httpx.HTTPError as exc:
            logger.exception("Translation API request failed")
            yield _line({"type": "error", "message": f"翻訳APIに接続できません: {type(exc).__name__}"})
        except Exception as exc:
            logger.exception("Translation failed")
            yield _line({"type": "error", "message": f"翻訳に失敗しました: {exc}"})

    return StreamingResponse(stream(), media_type="application/x-ndjson; charset=utf-8",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Content-Type-Options": "nosniff"})
