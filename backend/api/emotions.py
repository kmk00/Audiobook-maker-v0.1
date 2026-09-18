"""
emotions.py

Detekcja emocji / reżyserii głosu dla kwestii dubbingu przy pomocy Ollama
(lokalny model, domyślnie huihui_ai/gemma-4-abliterated:e4b).

Frontend wysyła uporządkowane linie dialogu z danej strony oraz indeks kwestii
docelowej. Backend dokleja krótki kontekst (sąsiednie kwestie), pyta model o
emocję i zwraca KRÓTKĄ angielską instrukcję głosową (voice direction), którą
frontend wstawia przed kwestią jako `<<VOICE DIRECTION>>` — dokładnie w formacie,
który rozumie `src/direction.py` i worker Breeze TTS.
"""

import json
import os
from typing import List, Optional

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(
    prefix="/emotions",
    tags=["emotions"],
)

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "huihui_ai/gemma-4-abliterated:e4b")
OLLAMA_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "240"))

CONTEXT_BEFORE = 2
CONTEXT_AFTER = 2
MAX_DIRECTION_LEN = 200
MAX_EMOTION_LEN = 40

LANGUAGE_NAMES = {
    "en": "English",
    "ja": "Japanese",
    "pl": "Polish",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
}


class Line(BaseModel):
    speaker: Optional[str] = None
    text: str


class AnalyzeRequest(BaseModel):
    lines: List[Line]
    target_index: int
    language: Optional[str] = "en"


class AnalyzeResponse(BaseModel):
    direction: str
    emotion: Optional[str] = None
    confidence: Optional[float] = None


def _build_prompt(context_text: str, language: str) -> str:
    lang_name = LANGUAGE_NAMES.get((language or "en").lower(), "English")
    return f"""You are a voice director for a manga/anime dubbing studio.
The dialogue excerpt below is in {lang_name}. Each line has the form "SPEAKER: text".
The line marked with ">>>" is the one you must analyze.

Dialogue:
{context_text}

Task: infer the emotion and the vocal delivery of the marked line, using the surrounding conversation as context.
Return ONLY a JSON object with exactly these keys:
{{"direction": "<short English voice direction, max 12 words, e.g. 'speaks softly, worried, with hesitation'>", "emotion": "<one English emotion word>", "confidence": <number between 0 and 1>}}

Rules:
- "direction" must be a concise English instruction for a TTS voice model.
- Never repeat or translate the original line inside "direction".
- Output JSON only, no commentary, no markdown."""


def _parse_json(raw: str) -> dict:
    if not raw:
        return {}
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").strip()
        if raw.lower().startswith("json"):
            raw = raw[4:].strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(raw[start:end + 1])
        except Exception:
            return {}
    return {}


def _clean(value, max_len: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:max_len].strip()


@router.get("/health")
def health():
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL.rstrip('/')}/api/tags", timeout=6)
        models = [m.get("name") for m in resp.json().get("models", [])]
        return {
            "status": "ok",
            "ollama_reachable": True,
            "model": OLLAMA_MODEL,
            "model_available": OLLAMA_MODEL in models,
            "models": models,
        }
    except Exception as e:
        return {
            "status": "ok",
            "ollama_reachable": False,
            "model": OLLAMA_MODEL,
            "error": str(e),
        }


@router.post("/analyze", response_model=AnalyzeResponse)
def analyze(req: AnalyzeRequest):
    if not req.lines:
        raise HTTPException(status_code=400, detail="Brak linii do analizy")
    if not (0 <= req.target_index < len(req.lines)):
        raise HTTPException(status_code=400, detail="target_index poza zakresem")
    if not req.lines[req.target_index].text.strip():
        raise HTTPException(status_code=400, detail="Wybrana kwestia jest pusta")

    start = max(0, req.target_index - CONTEXT_BEFORE)
    end = min(len(req.lines), req.target_index + CONTEXT_AFTER + 1)

    context_lines = []
    for i in range(start, end):
        line = req.lines[i]
        marker = ">>>" if i == req.target_index else "   "
        speaker = (line.speaker or "Narrator").strip() or "Narrator"
        context_lines.append(f"{marker} {speaker}: {line.text.strip()}")

    prompt = _build_prompt("\n".join(context_lines), req.language or "en")

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.3, "num_predict": 200},
    }

    url = f"{OLLAMA_BASE_URL.rstrip('/')}/api/generate"
    try:
        resp = requests.post(url, json=payload, timeout=OLLAMA_TIMEOUT)
    except requests.exceptions.ConnectionError as e:
        raise HTTPException(
            status_code=503,
            detail=f"Nie mogę połączyć się z Ollama ({OLLAMA_BASE_URL}): {e}",
        )
    except requests.exceptions.Timeout:
        raise HTTPException(status_code=504, detail="Ollama nie odpowiedziała w wyznaczonym czasie.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Błąd komunikacji z Ollama: {e}")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Ollama zwróciła błąd {resp.status_code}: {resp.text[:200]}",
        )

    parsed = _parse_json(resp.json().get("response", ""))
    direction = _clean(parsed.get("direction"), MAX_DIRECTION_LEN)
    emotion = _clean(parsed.get("emotion"), MAX_EMOTION_LEN)

    confidence = parsed.get("confidence")
    try:
        confidence = float(confidence) if confidence is not None else None
    except (TypeError, ValueError):
        confidence = None

    if not direction:
        raise HTTPException(
            status_code=502,
            detail="Model nie zwrócił poprawnej instrukcji głosowej (direction).",
        )

    return AnalyzeResponse(direction=direction, emotion=emotion or None, confidence=confidence)