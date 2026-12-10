import hashlib
import os
import re
from pathlib import Path
from typing import List, Optional
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pypdf import PdfReader
from app.database import ManualChunk, ManualDocument, SessionLocal, init_db

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
MANUALS_DIR = BASE_DIR / "manuals"
MANUALS_DIR.mkdir(exist_ok=True)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def extract_vehicle_tags(filename: str) -> str:
    stem = Path(filename).stem.lower()
    tokens = re.findall(r"[a-z0-9]{2,}", stem)
    ignore = {"fsm", "manual", "service", "repair", "workshop", "guide", "pdf"}
    clean = [t for t in tokens if t not in ignore]
    return " ".join(dict.fromkeys(clean))


def embed_text(text_input: str) -> Optional[List[float]]:
    if not client or not text_input.strip():
        return None
    try:
        res = client.models.embed_content(
            model="gemini-embedding-001",
            contents=text_input[:4000],
            config=types.EmbedContentConfig(output_dimensionality=768)
        )
        return res.embeddings[0].values
    except Exception as exc:
        print(f"[IronBench Ingest] Embedding fallback (keyword mode active): {exc}")
        return None


def ingest_single_pdf(pdf_path: Path, db) -> dict:
    file_hash = _sha256(pdf_path)
    existing = db.query(ManualDocument).filter_by(filename=pdf_path.name).first()

    if existing and existing.file_hash == file_hash:
        return {"status": "skipped", "filename": pdf_path.name}

    if existing:
        db.delete(existing)
        db.commit()

    tags = extract_vehicle_tags(pdf_path.name)
    reader = PdfReader(str(pdf_path))
    doc = ManualDocument(
        filename=pdf_path.name,
        file_hash=file_hash,
        vehicle_tags=tags,
        total_pages=len(reader.pages)
    )
    db.add(doc)
    db.flush()

    print(f"[IronBench Ingest] Indexing {pdf_path.name} ({len(reader.pages)} pages) | tags='{tags}'...")
    chunk_count = 0
    for page_num, page in enumerate(reader.pages, start=1):
        raw = page.extract_text() or ""
        cleaned = re.sub(r"\s+", " ", raw).strip()
        if len(cleaned) < 40:
            continue

        vec = embed_text(f"Vehicle: {tags}\n{cleaned}")
        chunk = ManualChunk(
            document_id=doc.id,
            page_number=page_num,
            vehicle_tags=tags,
            content=cleaned[:4000],
            embedding=vec
        )
        db.add(chunk)
        chunk_count += 1

    db.commit()
    return {"status": "indexed", "filename": pdf_path.name, "pages": len(reader.pages), "chunks": chunk_count}


def ingest_all_manuals() -> dict:
    init_db()
    db = SessionLocal()
    summary = {"indexed": [], "skipped": [], "total_chunks": 0}
    try:
        for pdf_path in sorted(MANUALS_DIR.glob("*.pdf")):
            res = ingest_single_pdf(pdf_path, db)
            if res["status"] == "skipped":
                summary["skipped"].append(res["filename"])
            else:
                summary["indexed"].append(res)
                summary["total_chunks"] += res["chunks"]
        return summary
    finally:
        db.close()


if __name__ == "__main__":
    print("Ingestion complete:", ingest_all_manuals())
