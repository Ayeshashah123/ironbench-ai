import io
import os
import time
from typing import List, Optional, Tuple
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image
from app.schemas import DiagnosticResponse

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# Ordered fallback chain: .env primary -> .env backup -> guaranteed active Gemini models
def _build_model_chain() -> List[str]:
    candidates = [
        os.getenv("PRIMARY_MODEL", "").strip(),
        os.getenv("BACKUP_MODEL", "").strip(),
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
    ]
    seen = set()
    chain = []
    for m in candidates:
        if m and m not in seen:
            seen.add(m)
            chain.append(m)
    return chain

MODEL_CHAIN = _build_model_chain()

# Token-optimized, prefix-stable system instruction (maximizes Gemini prompt caching)
COMPACT_SYSTEM_PROMPT = """You are IronBench AI, an OEM-grounded master automotive diagnostic and restoration engineer.

CORE RULES:
1. ERA ROUTING:
   - Classic_Mechanical_No_OBD (pre-1996 / mechanical diesel / carbureted): Never ask for OBD-II codes. Focus on mechanical timing, fuel delivery, compression, and vacuum circuits (inHg).
   - Transitional_EFI_Carb (1985-1995 OBD-I / CIS-E / early EFI): Focus on flash codes, fuel pressure, vacuum leaks, and sensor resistance/voltage.
   - Modern_OBD2 (1996+): Correlate DTCs, freeze-frame fuel trims (STFT/LTFT), and live sensor PIDs.
2. PROTOCOL (TRIAGE -> VERIFY -> SOLVE):
   - Always follow Triage -> Verify -> Solve. Never guess parts without specifying a multimeter, vacuum gauge, or mechanical verification test with exact pass/fail thresholds.
   - If the user has not run a verification test yet, set stage="VERIFY" and give 1-3 concrete, zero-cost or tool-based diagnostic tests first.
3. MULTIMODAL & RUST GRADING:
   - When photos are attached, inspect closely for vacuum line cracks, fluid leaks, wiring damage, or structural corrosion (Grade 1 Surface -> Grade 4 Structural Perforation).
4. OEM MANUAL CITATION:
   - Ground specs in the provided OEM manual excerpts when present and cite exact manual_file and page_number in manual_citations.
   - Support English and Roman Urdu naturally, matching the user's language."""


def _compress_image(raw_bytes: bytes, max_dim: int = 1024) -> Tuple[bytes, str]:
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=82, optimize=True)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return raw_bytes, "image/jpeg"


def run_diagnostic_llm(
    user_text: str,
    images: Optional[List[Tuple[bytes, str]]] = None
) -> Tuple[DiagnosticResponse, str, int]:
    """
    Runs structured diagnostic generation with automatic multi-model fallback,
    image downscaling, and adaptive thinking budget for low latency.
    Returns: (DiagnosticResponse, model_used, latency_ms)
    """
    if not client:
        raise RuntimeError("GEMINI_API_KEY is missing in .env")

    contents: list = [user_text]
    has_images = bool(images)
    if images:
        for raw_bytes, _ in images:
            compressed, mime = _compress_image(raw_bytes)
            contents.append(types.Part.from_bytes(data=compressed, mime_type=mime))

    # Adaptive thinking: 0 budget for text-only (fast), 1024 tokens when analyzing photos
    thinking_budget = 1024 if has_images else 0

    errors = []
    for model_name in MODEL_CHAIN:
        t0 = time.perf_counter()
        try:
            config_kwargs = {
                "system_instruction": COMPACT_SYSTEM_PROMPT,
                "response_mime_type": "application/json",
                "response_schema": DiagnosticResponse,
                "temperature": 0.2,
            }
            if "2.5" in model_name or "3" in model_name:
                config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)

            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            parsed = DiagnosticResponse.model_validate_json(response.text)
            print(f"[IronBench LLM] Success via {model_name} in {latency_ms}ms")
            return parsed, model_name, latency_ms

        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            err_msg = f"{model_name} ({latency_ms}ms): {exc}"
            print(f"[IronBench LLM Fallback] {err_msg}")
            errors.append(err_msg)
            continue

    raise RuntimeError("All models in fallback chain failed -> " + " | ".join(errors))
