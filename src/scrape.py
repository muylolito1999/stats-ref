"""Enumerate and download all Giudice Sportivo 2025/26 bulletins from federugby.it.

The federugby.it document browser is backed by a WordPress custom post type
(``iqs_documenti``) and taxonomy (``categorie_documenti``) exposed over the public
REST API, so no headless browser is needed. We:

  1. Walk the category taxonomy to find "Giudice Sportivo" -> "Stagione Sportiva 2025/26"
     and collect its child categories (Serie B, Serie A maschile, Under 18, ...).
  2. List every document in each category.
  3. Resolve each document's attached PDF (via the media endpoint, with an HTML fallback).
  4. Download PDFs into data/pdfs/ (idempotent cache) and write data/manifest.json.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Iterable

import requests

from . import config as cfg


@dataclass
class DocEntry:
    doc_id: int
    category: str
    category_id: int
    title: str
    date: str
    link: str
    pdf_url: str | None
    pdf_path: str | None


_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        s.headers.update(cfg.HEADERS)
        _session = s
    return _session


def _get(url: str, params: dict | None = None) -> requests.Response:
    """GET with retry/backoff and polite throttling."""
    last_exc: Exception | None = None
    for attempt in range(cfg.MAX_RETRIES):
        try:
            resp = session().get(url, params=params, timeout=cfg.REQUEST_TIMEOUT)
            time.sleep(cfg.THROTTLE_SECONDS)
            if resp.status_code == 200:
                return resp
            # 5xx -> retry; 4xx -> give up immediately
            if resp.status_code < 500:
                resp.raise_for_status()
        except requests.RequestException as exc:  # noqa: PERF203
            last_exc = exc
        time.sleep(1.5 * (attempt + 1))
    if last_exc:
        raise last_exc
    raise RuntimeError(f"GET failed after retries: {url}")


def _clean_title(html: str) -> str:
    """Decode the handful of HTML entities WordPress returns in rendered titles."""
    import html as _html

    return re.sub(r"\s+", " ", _html.unescape(html)).strip()


def fetch_all_categories() -> list[dict]:
    cats: list[dict] = []
    page = 1
    while True:
        resp = _get(
            f"{cfg.API}/{cfg.TAX_CATEGORIES}",
            params={"per_page": 100, "page": page},
        )
        batch = resp.json()
        if not batch:
            break
        cats.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return cats


def find_season_categories(cats: list[dict]) -> list[dict]:
    """Return the leaf category dicts under Giudice Sportivo -> Stagione Sportiva 2025/26."""
    by_id = {c["id"]: c for c in cats}

    def is_season_node(c: dict) -> bool:
        parent = by_id.get(c["parent"])
        return (
            c["name"].strip() == cfg.SEASON_FOLDER_NAME
            and parent is not None
            and parent["name"].strip() == cfg.ROOT_FOLDER_NAME
        )

    season_nodes = [c for c in cats if is_season_node(c)]
    if not season_nodes:
        raise RuntimeError(
            f"Could not locate '{cfg.ROOT_FOLDER_NAME} -> {cfg.SEASON_FOLDER_NAME}' "
            "in the category tree. The site structure may have changed."
        )
    season_ids = {n["id"] for n in season_nodes}
    leaves = [c for c in cats if c["parent"] in season_ids]
    return sorted(leaves, key=lambda c: c["name"])


def list_documents(category_id: int) -> list[dict]:
    docs: list[dict] = []
    page = 1
    while True:
        resp = _get(
            f"{cfg.API}/{cfg.CPT_DOCUMENTS}",
            params={
                cfg.TAX_CATEGORIES: category_id,
                "per_page": 100,
                "page": page,
                "orderby": "date",
                "order": "asc",
            },
        )
        batch = resp.json()
        if not batch:
            break
        docs.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return docs


def resolve_pdf_url(doc: dict) -> str | None:
    """Find the document's PDF: first the attached media, then the post HTML."""
    # 1) attached media (preferred)
    try:
        resp = _get(f"{cfg.API}/media", params={"parent": doc["id"], "per_page": 20})
        for att in resp.json():
            src = str(att.get("source_url", ""))
            if src.lower().endswith(".pdf"):
                return src
    except requests.RequestException:
        pass

    # 2) fallback: scrape the document page for a .pdf link
    link = doc.get("link")
    if link:
        try:
            html = _get(link).text
            m = re.search(r'href="([^"]+\.pdf)"', html, re.IGNORECASE)
            if m:
                return m.group(1)
        except requests.RequestException:
            pass
    return None


def _pdf_filename(url: str, doc_id: int) -> str:
    base = url.rsplit("/", 1)[-1].split("?")[0]
    return base or f"doc_{doc_id}.pdf"


def download_pdf(url: str, dest) -> bool:
    """Download ``url`` to ``dest`` unless already present. Returns True if a valid PDF."""
    from pathlib import Path

    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return True
    resp = _get(url)
    content = resp.content
    if not content.startswith(b"%PDF"):
        return False
    dest.write_bytes(content)
    return True


def scrape(only_category: str | None = None, limit: int | None = None) -> list[DocEntry]:
    """Run enumeration + download. Returns and persists the manifest."""
    print("Fetching category tree ...")
    cats = fetch_all_categories()
    leaves = find_season_categories(cats)
    if only_category:
        leaves = [c for c in leaves if only_category.lower() in c["name"].lower()]
    print(f"Targeting {len(leaves)} categor{'y' if len(leaves) == 1 else 'ies'}:")
    for c in leaves:
        print(f"  - {c['name']} (id={c['id']}, ~{c.get('count')} docs)")

    entries: list[DocEntry] = []
    for cat in leaves:
        docs = list_documents(cat["id"])
        if limit:
            docs = docs[:limit]
        print(f"\n[{cat['name']}] {len(docs)} documents")
        for doc in docs:
            title = _clean_title(doc["title"]["rendered"])
            pdf_url = resolve_pdf_url(doc)
            pdf_path = None
            if pdf_url:
                fname = _pdf_filename(pdf_url, doc["id"])
                dest = cfg.PDF_DIR / fname
                ok = download_pdf(pdf_url, dest)
                pdf_path = str(dest) if ok else None
                flag = "ok" if ok else "NO-PDF"
            else:
                flag = "NO-URL"
            print(f"   [{flag:6}] {title}")
            entries.append(
                DocEntry(
                    doc_id=doc["id"],
                    category=cat["name"],
                    category_id=cat["id"],
                    title=title,
                    date=doc.get("date", ""),
                    link=doc.get("link", ""),
                    pdf_url=pdf_url,
                    pdf_path=pdf_path,
                )
            )

    cfg.MANIFEST_PATH.write_text(
        json.dumps([asdict(e) for e in entries], ensure_ascii=False, indent=2)
    )
    have = sum(1 for e in entries if e.pdf_path)
    print(f"\nManifest written: {cfg.MANIFEST_PATH} ({have}/{len(entries)} PDFs available)")
    return entries


def load_manifest() -> list[DocEntry]:
    raw = json.loads(cfg.MANIFEST_PATH.read_text())
    return [DocEntry(**d) for d in raw]


if __name__ == "__main__":
    scrape()
