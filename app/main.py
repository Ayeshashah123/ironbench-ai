import re
from pathlib import Path
from typing import List, Optional, Tuple, Union
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.schemas import DiagnosticResponse
from app.llm_client import MODEL_CHAIN, run_diagnostic_llm
from app.database import DiagnosticLog, ManualChunk, ManualDocument, SessionLocal, init_db
from app.ingest_manuals import MANUALS_DIR, embed_text, ingest_single_pdf

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="IronBench AI",
    description="Universal Multimodal Automotive & Restoration Diagnostic Engine with PostgreSQL pgvector RAG",
    version="0.6.0"
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def on_startup():
    init_db()


def retrieve_from_postgres(vehicle_info: str, symptom: str, obd_codes: str = "", top_k: int = 3) -> Tuple[str, List[str]]:
    db = SessionLocal()
    try:
        all_docs = db.query(ManualDocument).all()
        if not all_docs:
            return "", []

        v_tokens = set(re.findall(r"[a-z0-9]{2,}", vehicle_info.lower()))
        matched_doc_ids = [
            d.id for d in all_docs
            if v_tokens & set(d.vehicle_tags.split())
        ]
        target_ids = matched_doc_ids if matched_doc_ids else [d.id for d in all_docs]
        matched_names = [d.filename for d in all_docs if d.id in target_ids]

        query_vec = embed_text(f"{vehicle_info} {symptom} {obd_codes}")
        hits = []

        if query_vec is not None:
            rows = (
                db.query(ManualChunk, ManualDocument.filename)
                .join(ManualDocument, ManualChunk.document_id == ManualDocument.id)
                .filter(ManualChunk.document_id.in_(target_ids))
                .filter(ManualChunk.embedding.isnot(None))
                .order_by(ManualChunk.embedding.cosine_distance(query_vec))
                .limit(top_k)
                .all()
            )
            hits = [(fname, chunk.page_number, chunk.content) for chunk, fname in rows]

        if not hits:
            q_tokens = [t for t in re.findall(r"[a-z0-9\-]{2,}", f"{symptom} {obd_codes}".lower()) if len(t) > 2]
            candidates = (
                db.query(ManualChunk, ManualDocument.filename)
                .join(ManualDocument, ManualChunk.document_id == ManualDocument.id)
                .filter(ManualChunk.document_id.in_(target_ids))
                .all()
            )
            scored = []
            for chunk, fname in candidates:
                txt = chunk.content.lower()
                score = sum(txt.count(t) for t in q_tokens)
                if score > 0:
                    scored.append((score, fname, chunk.page_number, chunk.content))
            scored.sort(key=lambda x: x[0], reverse=True)
            hits = [(fname, pnum, content) for _, fname, pnum, content in scored[:top_k]]

        if not hits:
            return "", matched_names

        blocks = ["OEM_MANUAL_EXCERPTS:"]
        for fname, pnum, content in hits:
            blocks.append(f"[{fname} | p.{pnum}] {content[:1200]}")
        return "\n".join(blocks), matched_names
    finally:
        db.close()


@app.get("/", include_in_schema=False)
def serve_ui():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "IronBench AI",
        "database": "PostgreSQL + pgvector",
        "model_fallback_chain": MODEL_CHAIN,
        "version": "0.6.0"
    }


@app.get("/manuals")
def get_manuals():
    db = SessionLocal()
    try:
        docs = db.query(ManualDocument).order_by(ManualDocument.created_at.desc()).all()
        return {
            "manuals": [
                {
                    "id": d.id,
                    "filename": d.filename,
                    "vehicle_tags": d.vehicle_tags,
                    "total_pages": d.total_pages,
                    "indexed_at": d.created_at.isoformat()
                }
                for d in docs
            ]
        }
    finally:
        db.close()


@app.post("/manuals/upload")
async def upload_manual(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF factory service manuals are supported.")
    safe_name = Path(file.filename).name
    dest = MANUALS_DIR / safe_name
    dest.write_bytes(await file.read())

    db = SessionLocal()
    try:
        return ingest_single_pdf(dest, db)
    finally:
        db.close()


@app.post("/diagnose", response_model=DiagnosticResponse)
async def diagnose_vehicle(
    response: Response,
    vehicle_info: str = Form(..., description="e.g., '1986 Land Cruiser Prado 70 Series', '1984 Mercedes W123 240D'"),
    symptom_description: str = Form(..., description="Describe the issue in English or Roman Urdu"),
    obd_codes: Optional[str] = Form(None, description="Optional OBD-II codes & freeze frame"),
    previous_test_result: Optional[str] = Form(None, description="Optional result from a verification test"),
    photos: Optional[List[Union[UploadFile, str]]] = File(None, description="Up to 3 inspection photos")
):
    clean_obd = obd_codes.strip() if obd_codes and obd_codes.strip() not in ("", "string") else None
    clean_test = previous_test_result.strip() if previous_test_result and previous_test_result.strip() not in ("", "string") else None

    manual_context, matched_files = retrieve_from_postgres(
        vehicle_info=vehicle_info,
        symptom=symptom_description,
        obd_codes=clean_obd or ""
    )

    lines = [
        f"VEHICLE: {vehicle_info}",
        f"SYMPTOM: {symptom_description}",
    ]
    if clean_obd:
        lines.append(f"OBD_DATA: {clean_obd}")
    if clean_test:
        lines.append(f"PREVIOUS_TEST: {clean_test}")
    if matched_files:
        lines.append(f"AVAILABLE_MANUALS: {', '.join(matched_files)}")
    if manual_context:
        lines.append(manual_context)

    user_text = "\n".join(lines)

    images: List[Tuple[bytes, str]] = []
    if photos:
        for item in photos:
            if isinstance(item, str) or not getattr(item, "filename", None):
                continue
            raw_bytes = await item.read()
            if raw_bytes:
                mime_type = item.content_type or "image/jpeg"
                images.append((raw_bytes, mime_type))
            if len(images) >= 3:
                break

    try:
        diagnosis, model_used, latency_ms = run_diagnostic_llm(user_text=user_text, images=images)
        response.headers["X-Model-Used"] = model_used
        response.headers["X-Latency-Ms"] = str(latency_ms)

        db = SessionLocal()
        try:
            db.add(DiagnosticLog(
                vehicle_info=vehicle_info,
                symptom_description=symptom_description,
                stage=diagnosis.stage,
                response_json=diagnosis.model_dump_json()
            ))
            db.commit()
        finally:
            db.close()
        return diagnosis
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Diagnostic engine error: {str(exc)}")
