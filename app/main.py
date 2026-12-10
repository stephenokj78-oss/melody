from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.audio_engine import GM_INSTRUMENTS, render_score_to_audio
from app.config import (
    BASE_DIR,
    RENDERS_DIR,
    UPLOADS_DIR,
    find_ffmpeg,
    find_fluidsynth,
    find_soundfont,
    get_default_gemini_model,
    get_gemini_api_key,
    save_gemini_api_key,
)
from app.gemini_analyzer import ALLOWED_MODELS, analyze_sheet_music_image
from app.jobs import job_manager
from app.models import Measure, NoteEvent, RenderOptions, SheetMusicScore
from app.omr_analyzer import analyze_sheet_music_with_homr, find_homr_cli
from app.preprocessor import preprocess_sheet_music
from app.storage import (
    compute_image_hash,
    delete_playlist_item,
    delete_score,
    list_saved_scores,
    load_playlist,
    load_score_record,
    save_score,
    upsert_playlist_item,
)
from app.validator import KEY_SIGNATURE_ACCIDENTALS, apply_key_signature, normalize_score, validate_score

app = FastAPI(
    title="Melody Studio — Gemini 악보 판독 & MP3 제작기",
    description="Gemini Vision으로 악보를 JSON 음표 데이터로 판독하고, Python 검증 + FluidSynth/SoundFont + FFmpeg로 정확한 MP3 연주를 생성합니다.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


class UpdateScoreRequest(BaseModel):
    score: SheetMusicScore


class ApiKeyRequest(BaseModel):
    api_key: str


class ApplyKeyRequest(BaseModel):
    key_signature: str


class RenderRequest(BaseModel):
    score_id: Optional[str] = None
    score: Optional[SheetMusicScore] = None
    options: RenderOptions = RenderOptions()


class PlaylistAddRequest(BaseModel):
    score_id: str
    options: Optional[RenderOptions] = None


def _build_sample_score() -> SheetMusicScore:
    """Built-in sample score (Amazing Grace, 3/4, F major) for instant testing without API call."""
    return normalize_score(
        SheetMusicScore(
            title="나 같은 죄인 살리신 (Amazing Grace - 샘플)",
            key_signature="F major",
            time_signature="3/4",
            bpm=84,
            notes_comment="3/4박자 못갖춘마디(1박)로 시작하는 단선율 찬송가 샘플입니다.",
            measures=[
                Measure(number=1, notes=[NoteEvent(midi=60, pitch_name="C4", beats=1.0, lyric="나")]),
                Measure(
                    number=2,
                    notes=[
                        NoteEvent(midi=65, pitch_name="F4", beats=2.0, lyric="같"),
                        NoteEvent(midi=69, pitch_name="A4", beats=0.5, lyric="은"),
                        NoteEvent(midi=65, pitch_name="F4", beats=0.5, lyric=""),
                    ],
                ),
                Measure(
                    number=3,
                    notes=[
                        NoteEvent(midi=69, pitch_name="A4", beats=2.0, lyric="죄"),
                        NoteEvent(midi=67, pitch_name="G4", beats=1.0, lyric="인"),
                    ],
                ),
                Measure(
                    number=4,
                    notes=[
                        NoteEvent(midi=65, pitch_name="F4", beats=2.0, lyric="살"),
                        NoteEvent(midi=62, pitch_name="D4", beats=1.0, lyric="리"),
                    ],
                ),
                Measure(
                    number=5,
                    notes=[
                        NoteEvent(midi=60, pitch_name="C4", beats=2.0, lyric="신"),
                        NoteEvent(midi=60, pitch_name="C4", beats=1.0, lyric="주"),
                    ],
                ),
                Measure(
                    number=6,
                    notes=[
                        NoteEvent(midi=65, pitch_name="F4", beats=2.0, lyric="은"),
                        NoteEvent(midi=69, pitch_name="A4", beats=0.5, lyric="혜"),
                        NoteEvent(midi=65, pitch_name="F4", beats=0.5, lyric=""),
                    ],
                ),
                Measure(
                    number=7,
                    notes=[
                        NoteEvent(midi=69, pitch_name="A4", beats=2.0, lyric="놀"),
                        NoteEvent(midi=67, pitch_name="G4", beats=1.0, lyric="라"),
                    ],
                ),
                Measure(
                    number=8,
                    notes=[
                        NoteEvent(midi=72, pitch_name="C5", beats=3.0, tie_to_next=True, lyric="워"),
                    ],
                ),
                Measure(
                    number=9,
                    notes=[
                        NoteEvent(midi=72, pitch_name="C5", beats=2.0, lyric=""),
                        NoteEvent(midi=None, pitch_name="REST", beats=1.0, lyric=""),
                    ],
                ),
            ],
        )
    )


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/play")
def serve_player() -> FileResponse:
    return FileResponse(STATIC_DIR / "play.html")


@app.get("/manifest.webmanifest")
def serve_manifest() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "manifest.webmanifest",
        media_type="application/manifest+json",
    )


@app.get("/sw.js")
def serve_sw() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.get("/api/status")
def get_system_status() -> Dict[str, Any]:
    fs = find_fluidsynth()
    sf = find_soundfont()
    ff = find_ffmpeg()
    homr = find_homr_cli()
    return {
        "gemini_api_key_configured": bool(get_gemini_api_key()),
        "homr_available": bool(homr),
        "default_model": "homr-local" if homr else get_default_gemini_model(),
        "allowed_models": (["homr-local"] if homr else []) + sorted(ALLOWED_MODELS),
        "fluidsynth_available": bool(fs),
        "fluidsynth_path": fs,
        "soundfont_available": bool(sf),
        "soundfont_name": Path(sf).name if sf else None,
        "ffmpeg_available": bool(ff),
        "synthesis_engine": "fluidsynth" if (fs and sf) else "numpy_piano",
        "instruments": GM_INSTRUMENTS,
    }


@app.get("/api/scores")
def get_scores() -> Dict[str, Any]:
    return {"scores": list_saved_scores()}


@app.post("/api/scores/sample")
def load_sample_score() -> Dict[str, Any]:
    score = _build_sample_score()
    score_id = "sample_amazing_grace"
    record = save_score(
        score_id=score_id,
        score=score,
        source_filename="amazing_grace_sample.json",
        model_used="built-in-sample",
    )
    report = validate_score(score)
    return {
        "cached": False,
        "record": record,
        "validation": report.model_dump(),
    }


@app.get("/api/scores/{score_id}")
def get_score(score_id: str) -> Dict[str, Any]:
    record = load_score_record(score_id)
    if not record:
        raise HTTPException(status_code=404, detail="저장된 악보 데이터를 찾을 수 없습니다.")
    score = SheetMusicScore.model_validate(record["score"])
    report = validate_score(score)
    return {
        "record": record,
        "validation": report.model_dump(),
    }


@app.get("/api/scores/{score_id}/systems")
def get_score_systems(score_id: str) -> Dict[str, Any]:
    """Return cached per-line (system) enlarged PNG crops for the score's original uploaded image."""
    safe_id = Path(score_id).name
    record = load_score_record(safe_id)
    if not record:
        raise HTTPException(status_code=404, detail="저장된 악보 데이터를 찾을 수 없습니다.")

    # Check if system PNGs are already cached
    existing_crops = sorted(
        UPLOADS_DIR.glob(f"{safe_id}_sys_*.png"),
        key=lambda p: int(p.stem.rsplit("_sys_", 1)[-1]) if p.stem.rsplit("_sys_", 1)[-1].isdigit() else 0,
    )
    if existing_crops:
        return {
            "systems": [
                {"index": idx + 1, "url": f"/uploads/{p.name}"}
                for idx, p in enumerate(existing_crops)
            ]
        }

    # Find original uploaded image
    orig_candidates = [
        p for p in UPLOADS_DIR.glob(f"{safe_id}.*")
        if "_sys_" not in p.name and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    ]
    if not orig_candidates:
        return {"systems": []}

    prep = preprocess_sheet_music(orig_candidates[0].read_bytes(), upscale_target_width=1400)
    out_list = []
    for s in prep.systems:
        crop_name = f"{safe_id}_sys_{s.index}.png"
        (UPLOADS_DIR / crop_name).write_bytes(s.png_bytes)
        out_list.append({"index": s.index, "url": f"/uploads/{crop_name}"})
    return {"systems": out_list}


@app.delete("/api/scores/{score_id}")
def remove_score(score_id: str) -> Dict[str, Any]:
    if not delete_score(score_id):
        raise HTTPException(status_code=404, detail="삭제할 악보 데이터를 찾을 수 없습니다.")
    return {"deleted": True, "score_id": score_id}


@app.put("/api/scores/{score_id}")
def update_score(score_id: str, payload: UpdateScoreRequest) -> Dict[str, Any]:
    normalized = normalize_score(payload.score)
    record = save_score(score_id=score_id, score=normalized)
    report = validate_score(normalized)
    return {
        "record": record,
        "validation": report.model_dump(),
    }


@app.post("/api/scores/{score_id}/apply-key")
def apply_key_to_score(score_id: str, payload: ApplyKeyRequest) -> Dict[str, Any]:
    record = load_score_record(score_id)
    if not record:
        raise HTTPException(status_code=404, detail="저장된 악보 데이터를 찾을 수 없습니다.")
    score = SheetMusicScore.model_validate(record["score"])
    try:
        updated = apply_key_signature(score, payload.key_signature)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    saved = save_score(score_id=score_id, score=updated)
    report = validate_score(updated)
    return {
        "record": saved,
        "validation": report.model_dump(),
    }


@app.post("/api/settings/api-key")
def save_api_key_endpoint(payload: ApiKeyRequest) -> Dict[str, Any]:
    key = payload.api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="API 키를 입력해 주세요.")
    save_gemini_api_key(key)
    return {"saved": True, "gemini_api_key_configured": True}


@app.post("/api/analyze/jobs")
async def create_analyze_job(
    file: Optional[UploadFile] = File(default=None),
    files: Optional[List[UploadFile]] = File(default=None),
    model: Optional[str] = Form(default=None),
    thinking_level: str = Form(default="medium"),
    api_key: Optional[str] = Form(default=None),
    force_reanalyze: bool = Form(default=False),
) -> Dict[str, Any]:
    if api_key and api_key.strip():
        save_gemini_api_key(api_key.strip())

    upload_list: List[UploadFile] = []
    if files:
        upload_list.extend(files)
    if file is not None:
        upload_list.append(file)
    if not upload_list:
        raise HTTPException(status_code=400, detail="업로드된 파일이 없습니다.")

    pages_bytes: List[bytes] = []
    total_size = 0
    for uf in upload_list:
        b = await uf.read()
        if not b:
            continue
        total_size += len(b)
        if total_size > 36 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="전체 이미지 크기는 36MB 이하만 지원합니다.")
        pages_bytes.append(b)

    if not pages_bytes:
        raise HTTPException(status_code=400, detail="업로드된 파일이 비어 있습니다.")

    if (model or "").strip() != "homr-local" and not ((api_key or "").strip() or get_gemini_api_key()):
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY가 설정되지 않았습니다. 로컬 OMR(homr-local)을 선택하거나 API 키를 입력해 주세요.",
        )

    first_file = upload_list[0]
    mime_type = first_file.content_type or "image/png"
    ext = Path(first_file.filename or "sheet.png").suffix or ".png"

    job = job_manager.submit_analysis(
        pages_bytes=pages_bytes,
        filename=first_file.filename or f"sheet{ext}",
        mime_type=mime_type,
        ext=ext,
        model=model,
        thinking_level=thinking_level,
        api_key=api_key,
        force_reanalyze=force_reanalyze,
    )
    return job.to_dict()


@app.get("/api/analyze/jobs/{job_id}")
def get_analyze_job(job_id: str) -> Dict[str, Any]:
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="분석 작업을 찾을 수 없습니다.")
    return job.to_dict()


@app.post("/api/analyze")
async def analyze_score(
    file: UploadFile = File(...),
    model: Optional[str] = Form(default=None),
    thinking_level: str = Form(default="medium"),
    api_key: Optional[str] = Form(default=None),
    force_reanalyze: bool = Form(default=False),
) -> Dict[str, Any]:
    if api_key and api_key.strip():
        save_gemini_api_key(api_key.strip())

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="업로드된 파일이 비어 있습니다.")
    if len(image_bytes) > 18 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="이미지 파일은 18MB 이하만 지원합니다.")

    score_id = compute_image_hash(image_bytes)

    # Return cached JSON without calling Gemini again (saves API cost!)
    if not force_reanalyze:
        existing = load_score_record(score_id)
        if existing:
            score = SheetMusicScore.model_validate(existing["score"])
            report = validate_score(score)
            return {
                "cached": True,
                "record": existing,
                "validation": report.model_dump(),
            }

    mime_type = file.content_type or "image/png"
    ext = Path(file.filename or "sheet.png").suffix or ".png"

    try:
        score, actual_model, metrics = await asyncio.to_thread(
            analyze_sheet_music_image,
            image_bytes=image_bytes,
            mime_type=mime_type,
            model=model,
            api_key=api_key,
            thinking_level=thinking_level,
            use_line_cache=(not force_reanalyze),
        )
    except ValueError as exc:
        print(f"[/api/analyze 400] {exc}", flush=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        print(f"[/api/analyze 502] {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(status_code=502, detail=f"Gemini 악보 판독 중 오류가 발생했습니다: {exc}") from exc

    record = save_score(
        score_id=score_id,
        score=score,
        source_filename=file.filename or f"{score_id}{ext}",
        model_used=actual_model,
        image_ext=ext,
        image_bytes=image_bytes,
    )
    report = validate_score(score)
    return {
        "cached": False,
        "record": record,
        "validation": report.model_dump(),
        "metrics": metrics.model_dump(),
    }


@app.post("/api/render")
def render_audio(payload: RenderRequest) -> Dict[str, Any]:
    score: Optional[SheetMusicScore] = None
    if payload.score is not None:
        score = normalize_score(payload.score)
    elif payload.score_id:
        record = load_score_record(payload.score_id)
        if not record:
            raise HTTPException(status_code=404, detail="악보 데이터를 찾을 수 없습니다.")
        score = SheetMusicScore.model_validate(record["score"])
    else:
        raise HTTPException(status_code=400, detail="score 또는 score_id가 필요합니다.")

    result = render_score_to_audio(score=score, options=payload.options)
    audio_ext = result.audio_format
    return {
        "render_id": result.render_id,
        "engine": result.engine,
        "audio_format": audio_ext,
        "duration_seconds": result.duration_seconds,
        "audio_url": f"/api/renders/{result.render_id}.{audio_ext}",
        "midi_url": f"/api/renders/{result.render_id}.mid",
        "wav_url": f"/api/renders/{result.render_id}.wav",
    }


@app.get("/api/playlist")
def get_playlist() -> Dict[str, Any]:
    return {"items": load_playlist()}


@app.post("/api/playlist")
def add_to_playlist(payload: PlaylistAddRequest) -> Dict[str, Any]:
    record = load_score_record(payload.score_id)
    if not record:
        raise HTTPException(status_code=404, detail="저장된 악보 데이터를 찾을 수 없습니다.")
    score = SheetMusicScore.model_validate(record["score"])
    opts = payload.options or RenderOptions(bpm=score.bpm or 80)
    result = render_score_to_audio(score=score, options=opts)
    audio_ext = result.audio_format

    from datetime import datetime, timezone

    item = {
        "item_id": f"{payload.score_id}_{result.render_id}",
        "score_id": payload.score_id,
        "title": score.title,
        "key_signature": score.key_signature,
        "time_signature": score.time_signature,
        "bpm": opts.bpm,
        "transpose": opts.transpose,
        "duration_seconds": result.duration_seconds,
        "audio_url": f"/api/renders/{result.render_id}.{audio_ext}",
        "wav_url": f"/api/renders/{result.render_id}.wav",
        "image_url": record.get("image_url"),
        "added_at": datetime.now(timezone.utc).isoformat(),
    }
    upsert_playlist_item(item)
    return {"item": item, "items": load_playlist()}


@app.delete("/api/playlist/{item_id}")
def remove_from_playlist(item_id: str) -> Dict[str, Any]:
    if not delete_playlist_item(item_id):
        raise HTTPException(status_code=404, detail="플레이리스트 항목을 찾을 수 없습니다.")
    return {"deleted": True, "items": load_playlist()}


@app.get("/api/renders/{filename}")
def download_render(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = RENDERS_DIR / safe_name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="생성된 오디오 파일을 찾을 수 없습니다.")
    media_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".mid": "audio/midi",
    }
    media_type = media_map.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(target, media_type=media_type, filename=safe_name)
