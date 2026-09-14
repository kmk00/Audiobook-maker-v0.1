"""
audiobooks.py

Zakładka "AUDIOBOOKS": lista wygenerowanych audiobooków (audio + SRT + FCPXML),
osobno cache nameplates (PNG) oraz "surowych" skryptów timeline'u.

Grupowanie po task_id: `audiobook_{task_id}.wav` w audiobooks/output/ oraz
`captions_{task_id}.srt` / `nameplates_{task_id}.fcpxml` w audiobooks/timelines/.

Nazwy wyświetlane przechowywane są w audiobooks/audiobook_names.json
(task_id -> nazwa), żeby rename nie łamał powiązań plików.
"""

import json
import os
from datetime import datetime
from typing import Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(
    prefix="/audiobooks",
    tags=["audiobooks"],
    responses={404: {"description": "Not found"}},
)

OUTPUT_DIR = "audiobooks/output"
TIMELINE_DIR = "audiobooks/timelines"
NAMEPLATE_DIR = "audiobooks/nameplates"
NAMES_FILE = "audiobooks/audiobook_names.json"

AUDIO_PREFIX = "audiobook_"
SRT_PREFIX = "captions_"
FCPXML_PREFIX = "nameplates_"


def _load_names() -> Dict[str, str]:
    if not os.path.exists(NAMES_FILE):
        return {}
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_names(names: Dict[str, str]) -> None:
    os.makedirs(os.path.dirname(NAMES_FILE), exist_ok=True)
    with open(NAMES_FILE, "w", encoding="utf-8") as f:
        json.dump(names, f, ensure_ascii=False, indent=2)


def _task_id_from(filename: str, prefix: str, suffix: str) -> Optional[str]:
    if filename.startswith(prefix) and filename.endswith(suffix):
        return filename[len(prefix):-len(suffix)]
    return None


def _fmt_date(mtime: float) -> str:
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")


def _safe_name(filename: str) -> str:
    base = os.path.basename(filename)
    if base != filename:
        raise HTTPException(status_code=400, detail="Niedozwolona ścieżka pliku")
    return base


@router.get("/")
def list_audiobooks():
    names = _load_names()

    audiobooks = []
    if os.path.isdir(OUTPUT_DIR):
        for fn in sorted(os.listdir(OUTPUT_DIR)):
            task_id = _task_id_from(fn, AUDIO_PREFIX, ".wav")
            if not task_id:
                continue
            path = os.path.join(OUTPUT_DIR, fn)
            srt_path = os.path.join(TIMELINE_DIR, f"{SRT_PREFIX}{task_id}.srt")
            fcpxml_path = os.path.join(TIMELINE_DIR, f"{FCPXML_PREFIX}{task_id}.fcpxml")
            size = os.path.getsize(path)
            audiobooks.append({
                "task_id": task_id,
                "name": names.get(task_id, f"audiobook_{task_id[:8]}"),
                "audio_url": f"http://127.0.0.1:8000/output/{fn}",
                "size_mb": round(size / (1024 * 1024), 1),
                "created": _fmt_date(os.path.getmtime(path)),
                "srt_url": (
                    f"http://127.0.0.1:8000/timelines/{SRT_PREFIX}{task_id}.srt"
                    if os.path.exists(srt_path) else None
                ),
                "fcpxml_url": (
                    f"http://127.0.0.1:8000/timelines/{FCPXML_PREFIX}{task_id}.fcpxml"
                    if os.path.exists(fcpxml_path) else None
                ),
            })

    audiobooks.sort(key=lambda a: a["created"], reverse=True)

    audiobook_task_ids = {a["task_id"] for a in audiobooks}

    scripts = []
    if os.path.isdir(TIMELINE_DIR):
        for fn in sorted(os.listdir(TIMELINE_DIR)):
            kind = None
            task_id = _task_id_from(fn, SRT_PREFIX, ".srt")
            if task_id:
                kind = "srt"
            else:
                task_id = _task_id_from(fn, FCPXML_PREFIX, ".fcpxml")
                kind = "fcpxml"
            if not task_id:
                continue
            path = os.path.join(TIMELINE_DIR, fn)
            scripts.append({
                "task_id": task_id,
                "kind": kind,
                "filename": fn,
                "name": names.get(task_id, f"{kind}_{task_id[:8]}"),
                "url": f"http://127.0.0.1:8000/timelines/{fn}",
                "size_kb": round(os.path.getsize(path) / 1024, 1),
                "created": _fmt_date(os.path.getmtime(path)),
                "has_audiobook": task_id in audiobook_task_ids,
            })

    scripts.sort(key=lambda s: s["created"], reverse=True)

    nameplates = []
    if os.path.isdir(NAMEPLATE_DIR):
        for fn in sorted(os.listdir(NAMEPLATE_DIR)):
            if not fn.startswith("nameplate_") or not fn.endswith(".png"):
                continue
            path = os.path.join(NAMEPLATE_DIR, fn)
            nameplates.append({
                "filename": fn,
                "name": fn.replace("nameplate_", "").rsplit(".", 1)[0],
                "url": f"http://127.0.0.1:8000/nameplates/{fn}",
                "size_kb": round(os.path.getsize(path) / 1024, 1),
                "created": _fmt_date(os.path.getmtime(path)),
            })

    return {"audiobooks": audiobooks, "scripts": scripts, "nameplates": nameplates}


class RenameRequest(BaseModel):
    name: str


@router.put("/{task_id}/name")
def rename_audiobook(task_id: str, req: RenameRequest):
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Nazwa nie może być pusta")

    # Walidacja, że task_id istnieje w output lub timelines
    exists = any([
        os.path.exists(os.path.join(OUTPUT_DIR, f"{AUDIO_PREFIX}{task_id}.wav")),
        os.path.exists(os.path.join(TIMELINE_DIR, f"{SRT_PREFIX}{task_id}.srt")),
        os.path.exists(os.path.join(TIMELINE_DIR, f"{FCPXML_PREFIX}{task_id}.fcpxml")),
    ])
    if not exists:
        raise HTTPException(status_code=404, detail="Nie znaleziono projektu o tym task_id")

    names = _load_names()
    names[task_id] = name
    _save_names(names)
    return {"task_id": task_id, "name": name}


@router.delete("/{task_id}")
def delete_audiobook(task_id: str):
    candidates = [
        os.path.join(OUTPUT_DIR, f"{AUDIO_PREFIX}{task_id}.wav"),
        os.path.join(TIMELINE_DIR, f"{SRT_PREFIX}{task_id}.srt"),
        os.path.join(TIMELINE_DIR, f"{FCPXML_PREFIX}{task_id}.fcpxml"),
    ]
    removed = []
    for path in candidates:
        if os.path.exists(path):
            os.remove(path)
            removed.append(os.path.basename(path))

    if not removed:
        raise HTTPException(status_code=404, detail="Nie znaleziono plików dla tego task_id")

    names = _load_names()
    names.pop(task_id, None)
    _save_names(names)
    return {"removed": removed}


@router.delete("/script/{filename}")
def delete_script(filename: str):
    safe = _safe_name(filename)
    path = os.path.join(TIMELINE_DIR, safe)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Nie znaleziono pliku")
    os.remove(path)
    return {"removed": safe}


@router.delete("/nameplate/{filename}")
def delete_nameplate(filename: str):
    safe = _safe_name(filename)
    path = os.path.join(NAMEPLATE_DIR, safe)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Nie znaleziono pliku")
    os.remove(path)
    return {"removed": safe}