from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from google import genai
from google.genai import types

from app.config import DATA_DIR, get_default_gemini_model, get_gemini_api_key
from app.models import (
    AnalysisMetrics,
    CompactLineResponse,
    CompactMeasure,
    GlobalMetadata,
    Measure,
    NoteEvent,
    SheetMusicScore,
    UncertainNoteFlag,
)
from app.preprocessor import SystemSlice, make_detail_zoom_png, preprocess_sheet_music
from app.validator import (
    cross_check_pitches_and_ties,
    midi_to_pitch_name,
    normalize_score,
    parse_time_signature,
)

LINES_CACHE_DIR = DATA_DIR / "line_cache"
LINES_CACHE_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_MODELS = {
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-hydrogen",
}

FALLBACK_ORDER = [
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-hydrogen",
]

ALLOWED_THINKING_LEVELS = {"low", "medium", "high"}

# Approximate USD per 1M tokens (input, output) for cost telemetry estimation
MODEL_PRICING_PER_1M: Dict[str, Tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-4-hydrogen": (0.30, 1.20),
    "gemini-4-neon": (1.25, 5.00),
    "gemini-4-carbon": (2.50, 10.00),
}

HEADER_SYSTEM_INSTRUCTION = """You are a music engraving specialist.
Inspect the full sheet music image and extract ONLY the global header metadata:
- title (song title)
- key_signature (count the exact number of sharps or flats next to the treble clef, e.g., 4 sharps = 'E major', 1 flat = 'F major', 1 sharp = 'G major', 0 = 'C major')
- time_signature (e.g. '4/4', '3/4', '2/4', '6/8')
- bpm (reasonable tempo for a Korean worship/praise song if not printed, typically 70-96)
- notes_comment (brief note on repeat signs or pickup bars if present).
"""

LINE_SYSTEM_INSTRUCTION = """You are an expert music sight-reader and melody transcriber.
You are given ONE cropped staff line (system) from a sheet music image.
Transcribe EVERY measure in this single line from left to right using ultra-compact pitch-letter tokens in `tokens`:
- Format: space-separated `<pitch>:<beats>` tokens (add trailing `~` ONLY when tied to the next note of the SAME pitch).
- Use `r` for rests. Example: `r:2 G#4:0.5 F#4:0.5 G#4:0.5 A4:0.5~`
- Write explicit sharps/flats from the key signature on every affected pitch (e.g. in E major write F#4, G#4, C#5, D#4).
- If a beat has harmony/two voices (화음), transcribe ONLY the highest note (top voice / 주선율).

STRICT TREBLE CLEF STAFF-LINE POSITIONS (5 lines, 1=bottom to 5=top):
- Space below Line 1 = D4 (or D#4 in E/B major)
- Line 1 (bottom) = E4
- Space 1 = F4 (or F#4)
- Line 2 = G4 (or G#4)
- Space 2 = A4 (or Ab4)
- Line 3 (middle) = B4 (or Bb4)
- Space 3 = C5 (or C#5)
- Line 4 = D5 (or D#5)
- Space 4 = E5

RULES:
1. Apply the song's key signature to EVERY affected pitch unless cancelled by an accidental (♯, ♭, ♮).
2. Cross-check noteheads against printed chord symbols above the staff (e.g. E, A/E, C#m, Bsus4).
3. Durations in quarter-note beats: whole=4, dotted half=3, half=2, dotted quarter=1.5, quarter=1, dotted eighth=0.75, eighth=0.5, sixteenth=0.25.
4. Ties (`~`): ONLY when a tie arc connects TWO consecutive notes of the SAME pitch. Never tie rests or different pitches.
5. Repeat signs: set `rep` to `"start"`, `"end"`, or `"both"` if a repeat barline appears on that measure.
6. Flag visually ambiguous tokens by 0-based index in `u`.
7. Ensure each measure's beat sum matches the time signature. NEVER invent filler notes.
"""

ProgressCallback = Callable[[Dict[str, Any]], None]


def _estimate_cost(model: str, in_tok: int, out_tok: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.30, 1.20))
    return round((in_tok * in_rate + out_tok * out_rate) / 1_000_000.0, 6)


def _call_gemini_structured(
    api_key: str,
    primary_model: str,
    thinking_level: str,
    system_instruction: str,
    prompt_text: str,
    png_bytes: bytes,
    schema_cls: type,
    timeout_sec: float = 45.0,
) -> Tuple[Any, str, int, int]:
    """Call Gemini Interactions API with fast fail-over across models.

    Returns (parsed_pydantic_obj, actual_model_used, input_tokens, output_tokens).
    """
    candidates = [primary_model] + [m for m in FALLBACK_ORDER if m != primary_model]
    b64_png = base64.b64encode(png_bytes).decode("utf-8")

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )

    last_error: Optional[Exception] = None
    for round_idx in range(2):
        for candidate in candidates:
            t0 = time.perf_counter()
            try:
                gen_config: Dict[str, Any] = {
                    "max_output_tokens": 16384,
                    "thinking_level": thinking_level,
                }
                interaction = client.interactions.create(
                    model=candidate,
                    system_instruction=system_instruction,
                    input=[
                        {"type": "text", "text": prompt_text},
                        {
                            "type": "image",
                            "data": b64_png,
                            "mime_type": "image/png",
                        },
                    ],
                    generation_config=gen_config,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": schema_cls.model_json_schema(),
                    },
                    store=False,
                    timeout=timeout_sec,
                )
                if not interaction.output_text:
                    raise RuntimeError("Gemini API에서 비어 있는 응답을 반환했습니다.")

                parsed = schema_cls.model_validate_json(interaction.output_text)
                usage = getattr(interaction, "usage", None)
                in_tok = int(getattr(usage, "total_input_tokens", 0) or 0)
                out_tok = int(getattr(usage, "total_output_tokens", 0) or 0)
                elapsed = time.perf_counter() - t0
                print(
                    f"[Gemini] OK model={candidate} ({elapsed:.1f}s, in={in_tok}, out={out_tok})",
                    flush=True,
                )
                return parsed, candidate, in_tok, out_tok

            except Exception as exc:
                elapsed = time.perf_counter() - t0
                err_str = str(exc).lower()
                is_transient = (
                    "503" in err_str
                    or "404" in err_str
                    or "429" in err_str
                    or "not_found" in err_str
                    or "service_unavailable" in err_str
                    or "high demand" in err_str
                    or "overloaded" in err_str
                    or "timeout" in err_str
                    or "timed out" in err_str
                )
                print(
                    f"[Gemini] ERR model={candidate} ({elapsed:.1f}s, fallback={is_transient}): {str(exc)[:180]}",
                    flush=True,
                )
                last_error = exc
                if not is_transient:
                    raise
        if round_idx == 0:
            time.sleep(2.5)

    assert last_error is not None
    raise last_error


_PITCH_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _pitch_name_to_midi(token: str) -> Optional[int]:
    """Deterministically convert pitch token like 'G#4', 'Bb4', 'C5', or 'r' to MIDI int."""
    s = token.strip()
    if not s or s.lower() in {"r", "rest", "null", "none"}:
        return None
    if s.isdigit():
        return max(21, min(108, int(s)))
    s = s.replace("♯", "#").replace("♭", "b")
    letter = s[0].upper()
    if letter not in _PITCH_BASE:
        return None
    rest = s[1:]
    acc = 0
    while rest and rest[0] in ("#", "b"):
        acc += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    octave = int(rest) if rest.lstrip("-").isdigit() else 4
    midi = (octave + 1) * 12 + _PITCH_BASE[letter] + acc
    return max(21, min(108, midi))


def _compact_measures_to_measures(
    compact_list: List[CompactMeasure],
    start_measure_num: int,
    system_index: Optional[int] = None,
) -> List[Measure]:
    """Convert compact pitch-letter token strings into standard Measure objects."""
    measures: List[Measure] = []
    for offset, cm in enumerate(compact_list):
        uncertain_set = set(cm.u or [])
        notes: List[NoteEvent] = []
        raw_tokens = (cm.tokens or "").strip().split()
        for idx, tok in enumerate(raw_tokens):
            tie_flag = tok.endswith("~")
            clean_tok = tok.rstrip("~")
            if ":" not in clean_tok:
                continue
            p_str, b_str = clean_tok.split(":", 1)
            try:
                beats_val = float(b_str)
            except ValueError:
                continue
            if beats_val <= 0:
                continue
            midi_val = _pitch_name_to_midi(p_str)
            notes.append(
                NoteEvent(
                    midi=midi_val,
                    pitch_name=midi_to_pitch_name(midi_val),
                    beats=round(beats_val, 4),
                    tie_to_next=tie_flag if midi_val is not None else False,
                    uncertain=(idx in uncertain_set),
                )
            )
        measures.append(
            Measure(
                number=start_measure_num + offset,
                time_signature=cm.ts,
                repeat=cm.rep,
                system=system_index,
                notes=notes,
            )
        )
    return measures


def _find_line_beat_errors(
    measures: List[Measure],
    active_ts: str,
    is_first_system: bool,
    is_last_system: bool,
) -> List[str]:
    """Return human-readable beat mismatch messages for measures in a single system.

    Never mutates or fabricates notes.
    """
    errors: List[str] = []
    cur_ts = active_ts
    total = len(measures)
    for idx, m in enumerate(measures):
        if m.time_signature:
            cur_ts = m.time_signature
        _, _, expected = parse_time_signature(cur_ts)
        actual = round(sum(n.beats for n in m.notes), 4)
        diff = abs(actual - expected)
        if diff <= 0.02:
            continue
        # Allow pickup on very first measure of song or incomplete final measure
        is_pickup = is_first_system and idx == 0 and 0 < actual < expected
        is_ending = is_last_system and idx == total - 1 and 0 < actual < expected
        if is_pickup or is_ending:
            continue
        delta = round(actual - expected, 4)
        sign = "+" if delta > 0 else ""
        errors.append(
            f"마디 {m.number}: 기대 {expected:g}박({cur_ts}), 판독 {actual:g}박 (차이 {sign}{delta:g}박)"
        )
    return errors


def _line_cache_path(image_hash: str, system_index: int, model: str, thinking: str) -> Path:
    key = f"{image_hash}_s{system_index}_{model}_{thinking}"
    return LINES_CACHE_DIR / f"{key}.json"


def analyze_sheet_music_image(
    image_bytes: bytes,
    mime_type: str = "image/png",
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    thinking_level: str = "medium",
    max_rereads_per_line: int = 2,
    use_line_cache: bool = True,
    progress_callback: Optional[ProgressCallback] = None,
) -> Tuple[SheetMusicScore, str, AnalysisMetrics]:
    """Full line-by-line sheet music transcription pipeline with auto-validation & targeted re-reading."""
    resolved_key = (api_key or "").strip() or get_gemini_api_key()
    if not resolved_key:
        raise ValueError(
            "GEMINI_API_KEY가 설정되지 않았습니다. .env 파일에 GEMINI_API_KEY를 설정하거나 화면에서 API 키를 입력해 주세요."
        )

    resolved_model = (model or "").strip() or get_default_gemini_model()
    if resolved_model not in ALLOWED_MODELS:
        resolved_model = "gemini-4-carbon"

    resolved_thinking = (thinking_level or "medium").strip().lower()
    if resolved_thinking not in ALLOWED_THINKING_LEVELS:
        resolved_thinking = "medium"

    t_start = time.perf_counter()
    image_hash = hashlib.sha256(image_bytes).hexdigest()[:16]

    def emit(stage: str, percent: int, message: str, line_statuses: Optional[List[Dict[str, Any]]] = None) -> None:
        if progress_callback:
            progress_callback(
                {
                    "stage": stage,
                    "percent": percent,
                    "message": message,
                    "lines": line_statuses or [],
                }
            )

    # 1. Image Preprocessing: lossless PNG + automatic 5-line staff detection & line slicing
    emit("preprocessing", 5, "이미지 전처리 및 오선지 줄 자동 분리 중...")
    prep = preprocess_sheet_music(image_bytes)
    num_systems = len(prep.systems)

    line_statuses: List[Dict[str, Any]] = [
        {"system": s.index, "status": "pending", "measures": 0, "rereads": 0, "message": "대기 중"}
        for s in prep.systems
    ]
    emit(
        "header",
        12,
        f"오선지 {num_systems}개 줄 감지 완료 — 제목·조표·박자표 분석 중...",
        line_statuses,
    )

    api_calls = 0
    reread_calls = 0
    total_in = 0
    total_out = 0
    active_model = resolved_model

    # 2. Pass 0: Global metadata from full lossless PNG
    header_prompt = (
        "이 전체 악보 이미지에서 제목(title), 조표(key_signature), 박자표(time_signature), 권장 BPM을 추출해 주세요."
    )
    meta, active_model, in_t, out_t = _call_gemini_structured(
        api_key=resolved_key,
        primary_model=active_model,
        thinking_level="low",  # Header is simple; low thinking is fast & accurate
        system_instruction=HEADER_SYSTEM_INSTRUCTION,
        prompt_text=header_prompt,
        png_bytes=prep.full_png_bytes,
        schema_cls=GlobalMetadata,
        timeout_sec=35.0,
    )
    api_calls += 1
    total_in += in_t
    total_out += out_t

    # 3. Pass 1 & 2: Line-by-line transcription + automatic beat validation & targeted re-read
    all_measures: List[Measure] = []
    next_measure_num = 1
    active_ts = meta.time_signature or "4/4"

    for s_idx, sys_slice in enumerate(prep.systems):
        base_pct = 18 + int((s_idx / max(1, num_systems)) * 75)
        line_statuses[s_idx]["status"] = "running"
        line_statuses[s_idx]["message"] = f"{sys_slice.index}/{num_systems}줄 판독 중..."
        emit(
            "transcribing",
            base_pct,
            f"{sys_slice.index}/{num_systems}줄 악보 판독 중 ({active_model})...",
            line_statuses,
        )

        cache_file = _line_cache_path(image_hash, sys_slice.index, active_model, resolved_thinking)
        line_measures: Optional[List[Measure]] = None

        if use_line_cache and cache_file.is_file():
            try:
                cached_raw = json.loads(cache_file.read_text(encoding="utf-8"))
                line_measures = [Measure.model_validate(m) for m in cached_raw]
                # Re-number cleanly relative to previous lines
                for off, m in enumerate(line_measures):
                    m.number = next_measure_num + off
                line_statuses[s_idx]["status"] = "cached"
                line_statuses[s_idx]["measures"] = len(line_measures)
                line_statuses[s_idx]["message"] = f"캐시 재사용 ({len(line_measures)}마디)"
            except Exception:
                line_measures = None

        if line_measures is None:
            line_prompt = (
                f"전체 악보 중 {sys_slice.index}/{num_systems}번째 줄입니다.\n"
                f"- 원곡 제목: {meta.title}\n"
                f"- 조표: {meta.key_signature} (이 조표의 ♯/♭을 모든 음표에 정확히 적용하세요)\n"
                f"- 박자표: {active_ts}\n"
                f"- 시작 마디 번호: {next_measure_num}\n"
                f"이 줄에 보이는 모든 마디를 왼쪽에서 오른쪽 순서대로 `<음이름>:<박자>` 형식(예: `r:2 G#4:0.5 F#4:0.5 A4:0.5~`)으로 정확히 판독하세요."
            )

            compact_resp, active_model, in_t, out_t = _call_gemini_structured(
                api_key=resolved_key,
                primary_model=active_model,
                thinking_level=resolved_thinking,
                system_instruction=LINE_SYSTEM_INSTRUCTION,
                prompt_text=line_prompt,
                png_bytes=sys_slice.png_bytes,
                schema_cls=CompactLineResponse,
                timeout_sec=45.0,
            )
            api_calls += 1
            total_in += in_t
            total_out += out_t

            line_measures = _compact_measures_to_measures(
                compact_resp.measures, next_measure_num, system_index=sys_slice.index
            )

            # Targeted Auto-Validation & Re-read (ONLY if beat mismatch exists; never insert dummy notes!)
            for attempt in range(1, max_rereads_per_line + 1):
                beat_errors = _find_line_beat_errors(
                    measures=line_measures,
                    active_ts=active_ts,
                    is_first_system=(s_idx == 0),
                    is_last_system=(s_idx == num_systems - 1),
                )
                if not beat_errors:
                    break

                reread_calls += 1
                line_statuses[s_idx]["rereads"] = attempt
                line_statuses[s_idx]["message"] = f"박자 불일치 재판독 중 ({attempt}/{max_rereads_per_line})..."
                emit(
                    "rereading",
                    min(94, base_pct + 5),
                    f"{sys_slice.index}/{num_systems}줄 박자 불일치 마디 재판독 ({attempt}/{max_rereads_per_line})...",
                    line_statuses,
                )

                prev_summary = json.dumps(
                    [
                        {
                            "m": m.number,
                            "tokens": " ".join(
                                f"{'r' if n.midi is None else (n.pitch_name or n.midi)}:{n.beats:g}{'~' if n.tie_to_next else ''}"
                                for n in m.notes
                            ),
                        }
                        for m in line_measures
                    ],
                    ensure_ascii=False,
                )
                reread_prompt = (
                    f"이 줄({sys_slice.index}/{num_systems}번째 줄, 조표 {meta.key_signature}, 박자표 {active_ts}, "
                    f"시작 마디 {next_measure_num})의 1차 판독에서 아래 박자 불일치가 발견되었습니다:\n"
                    + "\n".join(f"- {e}" for e in beat_errors)
                    + f"\n\n이전 판독 결과: {prev_summary}\n"
                    "임의의 음표를 추가하지 말고, 악보 이미지를 다시 정밀하게 확인하여 "
                    "오선지 위 음표·쉼표·점음표·붙임줄 길이를 정확하게 다시 판독해 주세요."
                )

                # Zoom closer (up to 2400px lossless PNG) on mismatched/uncertain line for precision re-read
                detail_png = make_detail_zoom_png(sys_slice.png_bytes, scale=1.5)
                retry_resp, active_model, in_t, out_t = _call_gemini_structured(
                    api_key=resolved_key,
                    primary_model=active_model,
                    thinking_level="high",
                    system_instruction=LINE_SYSTEM_INSTRUCTION,
                    prompt_text=reread_prompt,
                    png_bytes=detail_png,
                    schema_cls=CompactLineResponse,
                    timeout_sec=50.0,
                )
                api_calls += 1
                total_in += in_t
                total_out += out_t

                candidate_measures = _compact_measures_to_measures(
                    retry_resp.measures, next_measure_num, system_index=sys_slice.index
                )
                new_errors = _find_line_beat_errors(
                    measures=candidate_measures,
                    active_ts=active_ts,
                    is_first_system=(s_idx == 0),
                    is_last_system=(s_idx == num_systems - 1),
                )
                # Keep the candidate if it has fewer or equal beat errors
                if len(new_errors) <= len(beat_errors):
                    line_measures = candidate_measures

            # Save successful line result to line cache
            try:
                cache_file.write_text(
                    json.dumps([m.model_dump() for m in line_measures], ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

            line_statuses[s_idx]["status"] = "done"
            line_statuses[s_idx]["measures"] = len(line_measures)
            line_statuses[s_idx]["message"] = f"완료 ({len(line_measures)}마디)"

        for m in line_measures:
            if m.time_signature:
                active_ts = m.time_signature
        all_measures.extend(line_measures)
        next_measure_num += len(line_measures)

    # 4. Assemble full score & run pitch/tie cross-check
    emit("validating", 96, "전체 마디 박자 검증 및 음높이·붙임줄 교차 검증 중...", line_statuses)
    score = normalize_score(
        SheetMusicScore(
            title=meta.title,
            key_signature=meta.key_signature,
            time_signature=meta.time_signature,
            bpm=meta.bpm,
            measures=all_measures,
            notes_comment=meta.notes_comment,
        )
    )
    score.uncertain_notes = cross_check_pitches_and_ties(score)

    total_sec = round(time.perf_counter() - t_start, 2)
    metrics = AnalysisMetrics(
        model_used=active_model,
        thinking_level=resolved_thinking,
        systems_detected=num_systems,
        api_calls=api_calls,
        reread_calls=reread_calls,
        total_seconds=total_sec,
        input_tokens=total_in,
        output_tokens=total_out,
        total_tokens=total_in + total_out,
        estimated_cost_usd=_estimate_cost(active_model, total_in, total_out),
    )

    emit("completed", 100, f"악보 판독 완료 ({total_sec}초, {len(score.measures)}마디)", line_statuses)
    return score, active_model, metrics
