from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import DATA_DIR, SCORES_DIR, UPLOADS_DIR
from app.models import SheetMusicScore

PLAYLIST_PATH = DATA_DIR / "playlist.json"


def compute_image_hash(image_bytes: bytes) -> str:
    return hashlib.sha256(image_bytes).hexdigest()[:16]


def score_json_path(score_id: str) -> Path:
    return SCORES_DIR / f"{score_id}.json"


def save_score(
    score_id: str,
    score: SheetMusicScore,
    source_filename: Optional[str] = None,
    model_used: Optional[str] = None,
    image_ext: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Persist parsed score JSON so subsequent BPM/key/instrument changes never re-call Gemini."""
    image_rel: Optional[str] = None
    if image_bytes and image_ext:
        safe_ext = image_ext.lower().lstrip(".")
        if safe_ext not in {"png", "jpg", "jpeg", "webp"}:
            safe_ext = "png"
        img_path = UPLOADS_DIR / f"{score_id}.{safe_ext}"
        if not img_path.exists():
            img_path.write_bytes(image_bytes)
        image_rel = f"/uploads/{score_id}.{safe_ext}"
    else:
        # Preserve existing image_url if updating an existing score
        existing = load_score_record(score_id)
        if existing:
            image_rel = existing.get("image_url")
            source_filename = source_filename or existing.get("source_filename")
            model_used = model_used or existing.get("model_used")

    now = datetime.now(timezone.utc).isoformat()
    record: Dict[str, Any] = {
        "score_id": score_id,
        "source_filename": source_filename or f"{score_id}.json",
        "model_used": model_used or "manual",
        "image_url": image_rel,
        "updated_at": now,
        "score": score.model_dump(),
    }
    score_json_path(score_id).write_text(
        json.dumps(record, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return record


def load_score_record(score_id: str) -> Optional[Dict[str, Any]]:
    path = score_json_path(score_id)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def delete_score(score_id: str) -> bool:
    """Delete a saved score JSON and its associated uploaded preview image, if present."""
    safe_id = Path(score_id).name
    path = score_json_path(safe_id)
    if not path.is_file():
        return False
    path.unlink(missing_ok=True)
    for img_file in UPLOADS_DIR.glob(f"{safe_id}.*"):
        img_file.unlink(missing_ok=True)
    for sys_file in UPLOADS_DIR.glob(f"{safe_id}_sys_*.png"):
        sys_file.unlink(missing_ok=True)
    return True


def list_saved_scores() -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for path in sorted(SCORES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            score = data.get("score", {})
            records.append(
                {
                    "score_id": data.get("score_id", path.stem),
                    "title": score.get("title", "제목 없음"),
                    "key_signature": score.get("key_signature", "C major"),
                    "time_signature": score.get("time_signature", "4/4"),
                    "bpm": score.get("bpm", 90),
                    "measure_count": len(score.get("measures", [])),
                    "model_used": data.get("model_used", "unknown"),
                    "updated_at": data.get("updated_at"),
                    "image_url": data.get("image_url"),
                }
            )
        except Exception:
            continue
    return records


# ---------------------------------------------------------------------------
# Playlist storage for /play mobile background player
# ---------------------------------------------------------------------------

def load_playlist() -> List[Dict[str, Any]]:
    if not PLAYLIST_PATH.is_file():
        return []
    try:
        data = json.loads(PLAYLIST_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_playlist(items: List[Dict[str, Any]]) -> None:
    PLAYLIST_PATH.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def upsert_playlist_item(item: Dict[str, Any]) -> Dict[str, Any]:
    items = load_playlist()
    # Replace existing entry with same score_id (or render_id) so duplicates don't pile up
    key = item.get("score_id") or item.get("item_id")
    items = [it for it in items if (it.get("score_id") or it.get("item_id")) != key]
    items.insert(0, item)
    save_playlist(items)
    return item


def delete_playlist_item(item_id: str) -> bool:
    items = load_playlist()
    new_items = [it for it in items if it.get("item_id") != item_id and it.get("score_id") != item_id]
    if len(new_items) == len(items):
        return False
    save_playlist(new_items)
    return True
