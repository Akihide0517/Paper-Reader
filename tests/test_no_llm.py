import io
import json

import httpx
import pytest
from reportlab.pdfgen import canvas

from app.extract_pdf import extract_pdf
from app.main import app
import app.main as main
from app.translate import make_chunks


def sample_pdf():
    b = io.BytesIO()
    p = canvas.Canvas(b, pagesize=(595, 842))
    p.setTitle("Sample Museum Research")
    p.setFont("Helvetica-Bold", 17)
    p.drawString(48, 790, "Museum Information Accessibility Research")
    p.setFont("Helvetica", 9)
    p.drawString(48, 762, "Alice Brown, Bob Smith")
    p.drawString(48, 720, "Abstract")
    p.drawString(48, 703, "This is the abstract, which must not be included.")
    p.setFont("Helvetica-Bold", 12)
    p.drawString(48, 675, "1 Introduction")
    p.setFont("Helvetica", 10)
    p.drawString(48, 653, "This is the introduction of the research study.")
    p.setFont("Helvetica-Bold", 12)
    p.drawString(48, 622, "2 Methods")
    p.setFont("Helvetica", 10)
    p.drawString(48, 603, "We collected information from museum websites.")
    p.setFont("Helvetica-Bold", 12)
    p.drawString(48, 560, "References")
    p.setFont("Helvetica", 10)
    p.drawString(48, 535, "This reference list must not be included.")
    p.save()
    return b.getvalue()


def test_extract_pdf_separates_body_from_references_and_abstract():
    result = extract_pdf(sample_pdf())
    assert result["title"] == "Museum Information Accessibility Research"
    assert "This is the introduction" in result["body"]
    assert "collected information" in result["body"]
    assert "abstract, which must not" not in result["body"]
    assert "reference list must not" not in result["body"]
    assert result["engine"] == "pypdf"


@pytest.mark.asyncio
async def test_web_endpoints_and_pdf_upload():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        index = await client.get("/")
        cfg = await client.get("/api/config")
        r = await client.post("/api/extract", files={"pdf": ("paper.pdf", sample_pdf(), "application/pdf")})
    assert index.status_code == 200
    assert 'id="translationMode"' in index.text
    assert cfg.status_code == 200
    assert cfg.json()["extraction_engine"] in ("pypdf", "grobid")
    assert r.status_code == 200, r.text
    assert "Introduction" in r.json()["body"]


@pytest.mark.asyncio
async def test_no_external_translation_without_setup(monkeypatch):
    monkeypatch.setattr(main, "LIBRETRANSLATE_URL", "")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/translate", json={"title": "Hello", "body": "Hello world"})
    assert r.status_code == 503
    assert "LibreTranslate" in r.text


@pytest.mark.asyncio
async def test_libretranslate_stream(monkeypatch):
    async def stub_translate(client, *, base_url, api_key, text):
        return f"訳：{text}"
    monkeypatch.setattr(main, "LIBRETRANSLATE_URL", "http://fake.local")
    monkeypatch.setattr(main, "translate_text", stub_translate)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/translate", json={"title": "Title", "body": "Methods\\n\\nThis is the body."})
    events = [json.loads(line) for line in r.text.splitlines()]
    assert r.status_code == 200
    assert [i["type"] for i in events] == ["start", "title", "chunk", "complete"]
    assert events[1]["text"] == "訳：Title"


def test_chunks_within_limits():
    chunks = make_chunks("A sentence. " * 550)
    assert len(chunks) > 1
    assert all(len(c) <= 850 for c in chunks)


def test_relative_url_subpath_compatible():
    from pathlib import Path
    folder = Path(__file__).resolve().parents[1] / "app" / "static"
    html = (folder / "index.html").read_text(encoding="utf8")
    script = (folder / "app.js").read_text(encoding="utf8")
    assert 'href="styles.css"' in html
    assert 'src="app.js"' in html
    assert 'fetch("api/' in script
    assert 'fetch("/api/' not in script
    assert "LM Studio" not in html + script
