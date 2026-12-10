from pathlib import Path
from typing import List, Optional, Tuple, Union
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.schemas import DiagnosticResponse
from app.llm_client import run_diagnostic_llm

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="IronBench AI",
    description="Universal Multimodal Automotive & Restoration Diagnostic Engine",
    version="0.3.0"
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_ui():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "IronBench AI", "version": "0.3.0"}


@app.post("/diagnose", response_model=DiagnosticResponse)
async def diagnose_vehicle(
    vehicle_info: str = Form(..., description="e.g., '1986 Land Cruiser Prado 70 Series', '1984 Mercedes W123 240D', '2007 Suzuki Cultus', '2023 Haval H6'"),
    symptom_description: str = Form(..., description="Describe the issue in English or Roman Urdu"),
    obd_codes: Optional[str] = Form(None, description="Optional OBD-II codes & freeze frame, e.g., 'P0171, STFT +18%'"),
    previous_test_result: Optional[str] = Form(None, description="Optional result from a verification test"),
    photos: Optional[List[Union[UploadFile, str]]] = File(None, description="Up to 3 photos of engine bay, rust, smoke, or parts")
):
    clean_obd = obd_codes.strip() if obd_codes and obd_codes.strip() not in ("", "string") else None
    clean_test = previous_test_result.strip() if previous_test_result and previous_test_result.strip() not in ("", "string") else None

    user_text = f"""
    Vehicle: {vehicle_info}
    Reported Symptom: {symptom_description}
    OBD-II Codes / Live Data: {clean_obd or "None (No OBD port or not scanned)"}
    Verification Test Result: {clean_test or "Not performed yet"}
    """.strip()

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
        return run_diagnostic_llm(user_text=user_text, images=images)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Diagnostic engine error: {str(exc)}")
