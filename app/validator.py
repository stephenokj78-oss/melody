from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from app.models import (
    Measure,
    MeasureValidation,
    NoteEvent,
    SheetMusicScore,
    UncertainNoteFlag,
    ValidationReport,
)

NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

# Diatonic pitch classes (mod 12) for common major & minor key signatures
MAJOR_SCALE_INTERVALS = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE_INTERVALS = (0, 2, 3, 5, 7, 8, 10, 11)  # natural + harmonic leading tone

KEY_ROOT_PC: Dict[str, int] = {
    "C": 0, "B#": 0,
    "C#": 1, "DB": 1,
    "D": 2,
    "D#": 3, "EB": 3,
    "E": 4, "FB": 4,
    "F": 5, "E#": 5,
    "F#": 6, "GB": 6,
    "G": 7,
    "G#": 8, "AB": 8,
    "A": 9,
    "A#": 10, "BB": 10,
    "B": 11, "CB": 11,
}


KEY_SIGNATURE_ACCIDENTALS: Dict[str, Dict[str, int]] = {
    "C major": {},
    "G major": {"F": 1},
    "D major": {"F": 1, "C": 1},
    "A major": {"F": 1, "C": 1, "G": 1},
    "E major": {"F": 1, "C": 1, "G": 1, "D": 1},
    "B major": {"F": 1, "C": 1, "G": 1, "D": 1, "A": 1},
    "F# major": {"F": 1, "C": 1, "G": 1, "D": 1, "A": 1, "E": 1},
    "F major": {"B": -1},
    "Bb major": {"B": -1, "E": -1},
    "Eb major": {"B": -1, "E": -1, "A": -1},
    "Ab major": {"B": -1, "E": -1, "A": -1, "D": -1},
    "Db major": {"B": -1, "E": -1, "A": -1, "D": -1, "G": -1},
}

_NATURAL_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def apply_key_signature(score: SheetMusicScore, target_key: str) -> SheetMusicScore:
    """Re-apply a key signature's sharps/flats to all diatonic notes in the score.

    Useful when local OMR reads staff-line note positions accurately but misses
    clustered key-signature sharps/flats (e.g., E major 4 sharps read as C major).
    """
    if target_key not in KEY_SIGNATURE_ACCIDENTALS:
        raise ValueError(f"지원하지 않는 조표입니다: {target_key}")

    target_acc = KEY_SIGNATURE_ACCIDENTALS[target_key]
    updated_measures: List[Measure] = []

    for m in score.measures:
        new_notes: List[NoteEvent] = []
        for n in m.notes:
            if n.midi is None:
                new_notes.append(n.model_copy())
                continue
            pname = (n.pitch_name or midi_to_pitch_name(n.midi)).strip()
            letter = pname[0].upper() if pname else "C"
            if letter not in _NATURAL_PC:
                new_notes.append(n.model_copy())
                continue
            # Extract octave from pitch_name or fall back to midi octave
            digits = "".join(ch for ch in pname[1:] if ch.isdigit() or ch == "-")
            octave = int(digits) if digits else ((n.midi // 12) - 1)
            alter = target_acc.get(letter, 0)
            new_midi = max(21, min(108, (octave + 1) * 12 + _NATURAL_PC[letter] + alter))
            acc_str = "#" if alter == 1 else ("b" if alter == -1 else "")
            new_pitch_name = f"{letter}{acc_str}{octave}"
            new_notes.append(
                NoteEvent(
                    midi=new_midi,
                    pitch_name=new_pitch_name,
                    beats=n.beats,
                    tie_to_next=n.tie_to_next,
                    lyric=n.lyric,
                    uncertain=n.uncertain,
                )
            )
        updated_measures.append(
            Measure(
                number=m.number,
                time_signature=m.time_signature,
                repeat=m.repeat,
                ending=m.ending,
                system=m.system,
                notes=new_notes,
            )
        )

    updated = normalize_score(
        SheetMusicScore(
            title=score.title,
            key_signature=target_key,
            time_signature=score.time_signature,
            bpm=score.bpm,
            measures=updated_measures,
            playback_order=score.playback_order,
            notes_comment=score.notes_comment,
        )
    )
    updated.uncertain_notes = cross_check_pitches_and_ties(updated)
    return updated


def get_scale_pitch_classes(key_signature: str) -> Optional[Set[int]]:
    """Return allowed diatonic pitch classes (0..11) for a key signature like 'E major' or 'D minor'."""
    parts = key_signature.strip().split()
    if not parts:
        return None
    root_token = parts[0].upper().replace("♯", "#").replace("♭", "B")
    root_pc = KEY_ROOT_PC.get(root_token)
    if root_pc is None:
        return None
    is_minor = len(parts) > 1 and "min" in parts[1].lower()
    intervals = MINOR_SCALE_INTERVALS if is_minor else MAJOR_SCALE_INTERVALS
    return {(root_pc + iv) % 12 for iv in intervals}


def midi_to_pitch_name(midi: Optional[int]) -> str:
    if midi is None:
        return "REST"
    octave = (midi // 12) - 1
    name = NOTE_NAMES[midi % 12]
    return f"{name}{octave}"


def parse_time_signature(time_signature: str) -> Tuple[int, int, float]:
    """Return (numerator, denominator, expected_quarter_beats_per_measure)."""
    try:
        parts = time_signature.strip().split("/")
        num = int(parts[0])
        den = int(parts[1])
        if num <= 0 or den <= 0:
            raise ValueError
    except Exception:
        num, den = 4, 4
    expected_quarter_beats = num * (4.0 / den)
    return num, den, expected_quarter_beats


def beats_to_seconds(beats: float, bpm: int) -> float:
    """Compute note duration in seconds: beats * (60 / BPM)."""
    return beats * (60.0 / float(bpm))


def cross_check_pitches_and_ties(score: SheetMusicScore) -> List[UncertainNoteFlag]:
    """Cross-check pitches against key signature, detect extreme leaps, and verify ties."""
    warnings: List[UncertainNoteFlag] = []
    scale_pcs = get_scale_pitch_classes(score.key_signature)

    flat_refs: List[Tuple[int, int, NoteEvent]] = []
    for m in score.measures:
        for idx, n in enumerate(m.notes):
            flat_refs.append((m.number, idx, n))
            if n.uncertain:
                warnings.append(
                    UncertainNoteFlag(
                        measure_number=m.number,
                        note_index=idx,
                        reason="AI가 시각적으로 불확실하다고 표시한 음표",
                    )
                )

    prev_midi: Optional[int] = None
    for i, (m_num, n_idx, note) in enumerate(flat_refs):
        if note.midi is not None:
            # 1. Key-signature scale check
            if scale_pcs is not None and (note.midi % 12) not in scale_pcs:
                warnings.append(
                    UncertainNoteFlag(
                        measure_number=m_num,
                        note_index=n_idx,
                        reason=f"조표({score.key_signature}) 밖의 음높이: {midi_to_pitch_name(note.midi)} (임시표 확인 필요)",
                    )
                )
            # 2. Extreme melodic leap check (> 12 semitones in monophonic vocal melody)
            if prev_midi is not None and abs(note.midi - prev_midi) > 12:
                warnings.append(
                    UncertainNoteFlag(
                        measure_number=m_num,
                        note_index=n_idx,
                        reason=f"큰 음정 도약 감지 ({midi_to_pitch_name(prev_midi)} → {midi_to_pitch_name(note.midi)})",
                    )
                )
            prev_midi = note.midi

        # 3. Tie consistency check
        if note.tie_to_next:
            if note.midi is None:
                warnings.append(
                    UncertainNoteFlag(
                        measure_number=m_num,
                        note_index=n_idx,
                        reason="쉼표에 붙임줄(tie)이 지정됨",
                    )
                )
            elif i + 1 < len(flat_refs):
                nxt_note = flat_refs[i + 1][2]
                if nxt_note.midi != note.midi:
                    warnings.append(
                        UncertainNoteFlag(
                            measure_number=m_num,
                            note_index=n_idx,
                            reason=(
                                f"붙임줄 대상 음높이 불일치 "
                                f"({midi_to_pitch_name(note.midi)} → {midi_to_pitch_name(nxt_note.midi)})"
                            ),
                        )
                    )
    return warnings


def validate_score(score: SheetMusicScore, bpm_override: Optional[int] = None) -> ValidationReport:
    """Validate that each measure's beat sum matches its active time signature (supports meter changes & pickups)."""
    active_ts = score.time_signature or "4/4"
    _, _, default_expected = parse_time_signature(active_ts)
    bpm = bpm_override or score.bpm or 80

    all_results: List[MeasureValidation] = []
    invalid_results: List[MeasureValidation] = []
    total_beats = 0.0
    total_measures = len(score.measures)

    first_is_pickup = False
    if total_measures > 0:
        first_ts = score.measures[0].time_signature or active_ts
        _, _, first_expected = parse_time_signature(first_ts)
        first_actual = round(sum(n.beats for n in score.measures[0].notes), 4)
        first_is_pickup = 0 < first_actual < first_expected - 0.02

    for idx, measure in enumerate(score.measures):
        if measure.time_signature:
            active_ts = measure.time_signature
        _, _, expected_beats = parse_time_signature(active_ts)

        actual = round(sum(n.beats for n in measure.notes), 4)
        total_beats += actual
        diff = abs(actual - expected_beats)
        is_valid = diff <= 0.02

        # Allow pickup (anacrusis) on first measure, and complementary ending ONLY if song started with a pickup
        is_pickup_or_ending = (
            (idx == 0 and 0 < actual < expected_beats)
            or (idx == total_measures - 1 and first_is_pickup and 0 < actual < expected_beats)
        )
        if is_valid:
            msg = f"정상 ({actual:g} / {expected_beats:g}박)"
        elif is_pickup_or_ending:
            msg = f"못갖춘마디/마무리 마디 ({actual:g} / {expected_beats:g}박)"
        else:
            delta = round(actual - expected_beats, 4)
            sign = "+" if delta > 0 else ""
            msg = f"박자 불일치 ({actual:g} / {expected_beats:g}박, 차이 {sign}{delta:g}박)"

        mv = MeasureValidation(
            measure_number=measure.number,
            time_signature=active_ts,
            expected_beats=expected_beats,
            actual_beats=actual,
            is_valid=is_valid,
            is_pickup_or_ending=is_pickup_or_ending,
            message=msg,
        )
        all_results.append(mv)
        if not is_valid and not is_pickup_or_ending:
            invalid_results.append(mv)

    valid_count = sum(1 for r in all_results if r.is_valid)
    pitch_warnings = cross_check_pitches_and_ties(score)

    return ValidationReport(
        time_signature=score.time_signature,
        expected_beats_per_measure=default_expected,
        total_measures=total_measures,
        valid_measures=valid_count,
        invalid_measures=invalid_results,
        all_measures=all_results,
        pitch_warnings=pitch_warnings,
        total_beats=round(total_beats, 4),
        estimated_duration_seconds=round(beats_to_seconds(total_beats, bpm), 3),
        is_fully_valid=len(invalid_results) == 0,
    )


@dataclass
class PlaybackEvent:
    """Flattened note/rest event with ties merged and transposition applied."""

    midi: Optional[int]
    beats: float
    duration_seconds: float


def resolve_playback_order(score: SheetMusicScore, expand_repeats: bool = True) -> List[int]:
    """Return the validated sequence of measure numbers to play (no arbitrary code execution).

    Supports:
    - Explicit `score.playback_order` if present
    - Standard repeat barlines (`repeat='start'/'end'/'both'`)
    - Standard volta brackets (`ending=1` for 1st ending, `ending=2` for 2nd ending, etc.):
      on pass 1 plays ending=1 and jumps back to repeat_start; on pass 2 skips ending=1
      and plays ending=2, then continues forward.
    """
    measures = score.measures
    valid_nums = {m.number for m in measures}
    if not valid_nums:
        return []

    if expand_repeats and score.playback_order:
        filtered = [num for num in score.playback_order if num in valid_nums]
        if filtered:
            return filtered

    if not expand_repeats:
        return [m.number for m in measures]

    order: List[int] = []
    n = len(measures)
    idx = 0
    repeat_start_idx = 0
    pass_num = 1
    # Track how many times each repeat-end barline has jumped back (prevents infinite loops)
    end_jumps: Dict[int, int] = {}
    max_steps = max(n * 8, 64)
    steps = 0

    while 0 <= idx < n and steps < max_steps:
        steps += 1
        m = measures[idx]

        # Starting a new repeat section resets pass_num if we moved past a previous section
        if m.repeat == "start" and idx != repeat_start_idx:
            repeat_start_idx = idx
            pass_num = 1

        # Volta bracket rule: if this measure belongs to ending k, only play it on pass k
        if m.ending is not None and m.ending != pass_num:
            idx += 1
            continue

        order.append(m.number)

        # Check repeat-end barline (`:|`)
        if m.repeat in ("end", "both"):
            # Determine how many jumps this repeat barline should perform:
            # - If inside ending k (e.g. ending=1), jump back if pass_num == k (to enter pass k+1)
            # - If no ending bracket, jump back once (on pass 1)
            already_jumped = end_jumps.get(idx, 0)
            should_jump = (
                (m.ending is not None and pass_num == m.ending and already_jumped < 1)
                or (m.ending is None and already_jumped < 1)
            )
            if should_jump:
                end_jumps[idx] = already_jumped + 1
                pass_num += 1
                idx = repeat_start_idx
                continue
            else:
                # Finished repeating this section
                if m.repeat == "both":
                    repeat_start_idx = idx
                else:
                    repeat_start_idx = idx + 1
                pass_num = 1
                idx += 1
                continue

        # If we just finished playing the final volta ending (e.g. ending=2 and next measure has no ending),
        # reset pass_num back to 1 for the rest of the piece
        if m.ending is not None and m.ending >= 2:
            nxt_ending = measures[idx + 1].ending if idx + 1 < n else None
            if nxt_ending != m.ending:
                pass_num = 1
                repeat_start_idx = idx + 1

        idx += 1

    return order


def flatten_for_playback(
    score: SheetMusicScore,
    bpm: int,
    transpose: int = 0,
    repeat: int = 1,
    expand_repeats: bool = True,
) -> List[PlaybackEvent]:
    """Flatten measures in resolved playback order, merging tied notes."""
    measure_map = {m.number: m for m in score.measures}
    order = resolve_playback_order(score, expand_repeats=expand_repeats)

    raw_notes: List[NoteEvent] = []
    for m_num in order:
        m = measure_map.get(m_num)
        if m:
            raw_notes.extend(m.notes)

    merged: List[Tuple[Optional[int], float]] = []
    i = 0
    while i < len(raw_notes):
        note = raw_notes[i]
        midi = note.midi
        beats = float(note.beats)
        while note.tie_to_next and i + 1 < len(raw_notes):
            nxt = raw_notes[i + 1]
            if nxt.midi == midi and midi is not None:
                beats += float(nxt.beats)
                i += 1
                note = nxt
            else:
                break
        if midi is not None:
            transposed = max(21, min(108, midi + transpose))
        else:
            transposed = None
        merged.append((transposed, beats))
        i += 1

    events: List[PlaybackEvent] = []
    for _ in range(max(1, repeat)):
        for midi_val, beat_len in merged:
            events.append(
                PlaybackEvent(
                    midi=midi_val,
                    beats=beat_len,
                    duration_seconds=beats_to_seconds(beat_len, bpm),
                )
            )
    return events


def normalize_score(score: SheetMusicScore) -> SheetMusicScore:
    """Fill missing pitch_name values and ensure sequential 1-based measure numbers."""
    normalized_measures: List[Measure] = []
    for idx, m in enumerate(score.measures, start=1):
        fixed_notes: List[NoteEvent] = []
        for n in m.notes:
            pitch_name = n.pitch_name or midi_to_pitch_name(n.midi)
            fixed_notes.append(
                NoteEvent(
                    midi=n.midi,
                    pitch_name=pitch_name,
                    beats=round(float(n.beats), 4),
                    tie_to_next=bool(n.tie_to_next),
                    lyric=n.lyric,
                    uncertain=bool(n.uncertain),
                )
            )
        normalized_measures.append(
            Measure(
                number=idx,
                time_signature=m.time_signature,
                repeat=m.repeat,
                ending=m.ending,
                system=m.system,
                notes=fixed_notes,
            )
        )

    return SheetMusicScore(
        title=score.title or "제목 없음",
        key_signature=score.key_signature or "C major",
        time_signature=score.time_signature or "4/4",
        bpm=score.bpm or 80,
        measures=normalized_measures,
        playback_order=list(score.playback_order) if score.playback_order else None,
        uncertain_notes=list(score.uncertain_notes),
        notes_comment=score.notes_comment,
    )
