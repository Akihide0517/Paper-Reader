"""Extract journal article title and body from GROBID TEI XML.

No direct PDF text extraction is attempted here: GROBID performs layout analysis.
"""
from __future__ import annotations

import re
from lxml import etree

TEI = "http://www.tei-c.org/ns/1.0"
NS = {"tei": TEI}
IGNORED_ANCESTORS = {"figure", "table", "note", "listBibl", "biblStruct", "formula"}


def normalize(text: str) -> str:
    """Collapse runs of whitespace, preserving punctuation."""
    return re.sub(r"\s+", " ", text or "").strip()


def _node_text(node: etree._Element) -> str:
    return normalize("".join(node.itertext()))


def _is_ignored(node: etree._Element, body: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None and parent is not body:
        if etree.QName(parent).localname in IGNORED_ANCESTORS:
            return True
        parent = parent.getparent()
    return False


def parse_tei(xml_bytes: bytes) -> dict:
    # GROBID does not need DTD declarations; reject them to avoid entity attacks.
    if b"<!DOCTYPE" in xml_bytes.upper() or b"<!ENTITY" in xml_bytes.upper():
        raise ValueError("DOCTYPE/ENTITY宣言を含むXMLは受け付けません。")
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        recover=False,
    )
    root = etree.fromstring(xml_bytes, parser=parser)
    titles = root.xpath(
        ".//tei:teiHeader/tei:fileDesc/tei:titleStmt/tei:title[@level='a']",
        namespaces=NS,
    )
    if not titles:
        titles = root.xpath(
            ".//tei:teiHeader/tei:fileDesc/tei:titleStmt/tei:title",
            namespaces=NS,
        )
    title = next((_node_text(n) for n in titles if _node_text(n)), "")

    bodies = root.xpath(".//tei:text/tei:body", namespaces=NS)
    if not bodies:
        raise ValueError("GROBIDから本文（tei:body）を取得できませんでした。")
    body = bodies[0]
    blocks = []
    for node in body.iter():
        local = etree.QName(node).localname
        if local not in {"head", "p", "item", "quote"}:
            continue
        if _is_ignored(node, body):
            continue
        # Exclude paragraphs embedded within quotes and items to avoid duplication.
        if local == "p" and any(
            etree.QName(anc).localname in {"quote", "item"}
            for anc in node.iterancestors()
            if anc is not body
        ):
            continue
        text = _node_text(node)
        if not text:
            continue
        kind = "heading" if local == "head" else "paragraph"
        if local == "head":
            number = (node.get("n") or "").strip()
            if number and not text.startswith(number):
                text = f"{number} {text}"
        blocks.append({"kind": kind, "text": text})

    body_text = "\n\n".join(block["text"] for block in blocks)
    if not title and not body_text:
        raise ValueError("タイトルと本文を抽出できませんでした。スキャンPDFの可能性があります。")

    return {
        "title": title,
        "body": body_text,
        "blocks": blocks,
        "characters": len(body_text),
        "paragraph_count": sum(block["kind"] == "paragraph" for block in blocks),
    }
