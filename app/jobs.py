from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.gemini_analyzer import analyze_sheet_music_image
from app.models import SheetMusicScore
from app.omr_analyzer import analyze_multipage_with_homr
from app.preprocessor import stitch_pages_vertically
from app.storage import compute_image_hash, load_score_record, save_score
from app.validator import validate_score


@dataclass
class AnalysisJob:
    job_id: str
    status: str = "queued"  # queued | running | completed | failed
    stage: str = "queued"
    percent: int = 0
    message: str = "작업 대기 중..."
    lines: List[Dict[str, Any]] = field(default_factory=list)
    cached: bool = False
    record: Optional[Dict[str, Any]] = None
    validation: Optional[Dict[str, Any]] = None
    metrics: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "stage": self.stage,
            "percent": self.percent,
            "message": self.message,
            "lines": self.lines,
            "cached": self.cached,
            "record": self.record,
            "validation": self.validation,
            "metrics": self.metrics,
            "error": self.error,
            "created_at": self.created_at,
        }


class JobManager:
    """In-memory async job store for non-blocking line-by-line sheet music analysis."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, AnalysisJob] = {}

    def get_job(self, job_id: str) -> Optional[AnalysisJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def submit_analysis(
        self,
        pages_bytes: List[bytes],
        filename: str,
        mime_type: str,
        ext: str,
        model: Optional[str],
        thinking_level: str,
        api_key: Optional[str],
        force_reanalyze: bool = False,
    ) -> AnalysisJob:
        job_id = uuid.uuid4().hex[:12]
        # Deterministic hash across all pages in order
        combined_for_hash = b"".join(pages_bytes)
        score_id = compute_image_hash(combined_for_hash)

        # Fast-path: return cached full score immediately without spawning a thread
        if not force_reanalyze:
            existing = load_score_record(score_id)
            if existing:
                score = SheetMusicScore.model_validate(existing["score"])
                report = validate_score(score)
                job = AnalysisJob(
                    job_id=job_id,
                    status="completed",
                    stage="cached",
                    percent=100,
                    message="캐시된 악보 데이터를 불러왔습니다! (재판독 생략)",
                    cached=True,
                    record=existing,
                    validation=report.model_dump(),
                    metrics=existing.get("metrics"),
                )
                with self._lock:
                    self._jobs[job_id] = job
                return job

        page_label = f"{len(pages_bytes)}페이지 " if len(pages_bytes) > 1 else ""
        job = AnalysisJob(
            job_id=job_id,
            status="running",
            stage="starting",
            percent=2,
            message=f"{page_label}악보 판독 작업을 시작합니다...",
        )
        with self._lock:
            self._jobs[job_id] = job

        def _worker() -> None:
            def _on_progress(ev: Dict[str, Any]) -> None:
                with self._lock:
                    job.stage = ev.get("stage", job.stage)
                    job.percent = int(ev.get("percent", job.percent))
                    job.message = ev.get("message", job.message)
                    if ev.get("lines"):
                        job.lines = list(ev["lines"])

            try:
                stitched_preview = (
                    stitch_pages_vertically(pages_bytes) if len(pages_bytes) > 1 else pages_bytes[0]
                )
                save_ext = ".png" if len(pages_bytes) > 1 else ext

                if (model or "").strip() == "homr-local":
                    score, actual_model, metrics = analyze_multipage_with_homr(
                        pages_bytes=pages_bytes,
                        source_filename=filename or f"{score_id}{save_ext}",
                        progress_callback=_on_progress,
                    )
                else:
                    score, actual_model, metrics = analyze_sheet_music_image(
                        image_bytes=stitched_preview,
                        mime_type="image/png" if len(pages_bytes) > 1 else mime_type,
                        model=model,
                        api_key=api_key,
                        thinking_level=thinking_level,
                        use_line_cache=(not force_reanalyze),
                        progress_callback=_on_progress,
                    )
                record = save_score(
                    score_id=score_id,
                    score=score,
                    source_filename=filename or f"{score_id}{save_ext}",
                    model_used=actual_model,
                    image_ext=save_ext,
                    image_bytes=stitched_preview,
                )
                report = validate_score(score)
                with self._lock:
                    job.status = "completed"
                    job.stage = "completed"
                    job.percent = 100
                    job.message = (
                        f"악보 판독 완료 ({metrics.model_used} · {metrics.systems_detected}줄 · "
                        f"{metrics.total_seconds}초 · API {metrics.api_calls}회)"
                    )
                    job.record = record
                    job.validation = report.model_dump()
                    job.metrics = metrics.model_dump()
            except Exception as exc:
                print(f"[Job {job_id} FAILED] {type(exc).__name__}: {exc}", flush=True)
                with self._lock:
                    job.status = "failed"
                    job.stage = "failed"
                    job.error = str(exc)
                    job.message = f"판독 오류: {exc}"

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        return job


job_manager = JobManager()
