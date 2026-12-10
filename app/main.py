from typing import List, Optional, Tuple
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from app.schemas import DiagnosticResponse
from app.llm_client import run_diagnostic_llm

app = FastAPI(
    title="IronBench AI",
    description="Universal Multimodal Automotive & Restoration Diagnostic Engine",
    version="0.2.0"
)


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "IronBench AI", "version": "0.2.0"}


@app.post("/diagnose", response_model=DiagnosticResponse)
async def diagnose_vehicle(
    vehicle_info: str = Form(..., description="e.g., '1986 Land Cruiser Prado 70 Series', '1984 Mercedes W123 240D', '2007 Suzuki Cultus', '2023 Haval H6'"),
    symptom_description: str = Form(..., description="Describe the issue in English or Roman Urdu"),
    obd_codes: Optional[str] = Form(None, description="Optional OBD-II codes & freeze frame, e.g., 'P0171, STFT +18%'"),
    previous_test_result: Optional[str] = Form(None, description="Optional result from a verification test"),
    photos: Optional[List[UploadFile]] = File(None, description="Up to 3 photos of engine bay, rust, smoke, or parts")
):
    user_text = f"""
    Vehicle: {vehicle_info}
    Reported Symptom: {symptom_description}
    OBD-II Codes / Live Data: {obd_codes or "None (No OBD port or not scanned)"}
    Verification Test Result: {previous_test_result or "Not performed yet"}
    """.strip()

    images: List[Tuple[bytes, str]] = []
    if photos:
        for photo in photos[:3]:
            raw_bytes = await photo.read()
            if raw_bytes:
                mime_type = photo.content_type or "image/jpeg"
                images.append((raw_bytes, mime_type))

    try:
        return run_diagnostic_llm(user_text=user_text, images=images)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Diagnostic engine error: {str(exc)}")
