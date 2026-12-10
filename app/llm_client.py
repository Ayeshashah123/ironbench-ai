from typing import List, Tuple
from google import genai
from google.genai import types
from app.config import settings
from app.schemas import DiagnosticResponse
from app.prompts import SYSTEM_PROMPT


def _call_gemini(
    model_name: str,
    user_text: str,
    images: List[Tuple[bytes, str]]
) -> DiagnosticResponse:
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is missing in your .env file.")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)

    contents = [user_text]
    for raw_bytes, mime_type in images:
        contents.append(
            types.Part.from_bytes(data=raw_bytes, mime_type=mime_type)
        )

    response = client.models.generate_content(
        model=model_name,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=DiagnosticResponse,
            temperature=0.2,
        ),
    )

    return DiagnosticResponse.model_validate_json(response.text)


def run_diagnostic_llm(
    user_text: str,
    images: List[Tuple[bytes, str]]
) -> DiagnosticResponse:
    """
    Provider-agnostic entry point with automatic primary -> backup fallback.
    """
    if settings.LLM_PROVIDER == "gemini":
        try:
            return _call_gemini(settings.PRIMARY_MODEL, user_text, images)
        except Exception as primary_err:
            print(f"[IronBench Fallback] {settings.PRIMARY_MODEL} failed ({primary_err}). Retrying with {settings.BACKUP_MODEL}...")
            return _call_gemini(settings.BACKUP_MODEL, user_text, images)

    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.LLM_PROVIDER}")
