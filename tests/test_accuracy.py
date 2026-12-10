from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from app.models import Measure, NoteEvent, SheetMusicScore
from app.validator import flatten_for_playback, normalize_score, validate_score


@dataclass
class AccuracyReport:
    pitch_accuracy_pct: float
    duration_accuracy_pct: float
    measure_beat_accuracy_pct: float
    repeat_match: bool
    ref_duration_seconds: float
    pred_duration_seconds: float
    duration_error_seconds: float
    matched_notes: int
    total_ref_notes: int


def build_reference_yesunim_score() -> SheetMusicScore:
    """Verified ground-truth reference score for '예수님 목마릅니다 (원제: 성령의 불로)' (E major, 4/4, 76 BPM)."""
    return normalize_score(
        SheetMusicScore(
            title="예수님 목마릅니다 (원제: 성령의 불로)",
            key_signature="E major",
            time_signature="4/4",
            bpm=76,
            measures=[
                Measure(number=1, notes=[
                    NoteEvent(midi=None, beats=2.0),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=66, beats=0.5),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=69, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=2, notes=[
                    NoteEvent(midi=69, beats=0.5),
                    NoteEvent(midi=64, beats=1.0),
                    NoteEvent(midi=64, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=64, beats=0.5),
                    NoteEvent(midi=63, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=63, beats=0.5),
                    NoteEvent(midi=64, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=3, notes=[NoteEvent(midi=64, beats=4.0, tie_to_next=True)]),
                Measure(number=4, notes=[NoteEvent(midi=64, beats=4.0)]),
                Measure(number=5, notes=[
                    NoteEvent(midi=None, beats=2.0),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=69, beats=0.5),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=68, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=6, notes=[
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=66, beats=1.0),
                    NoteEvent(midi=64, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=64, beats=0.5),
                    NoteEvent(midi=63, beats=1.0),
                    NoteEvent(midi=64, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=7, notes=[NoteEvent(midi=64, beats=4.0, tie_to_next=True)]),
                Measure(number=8, repeat="end", notes=[NoteEvent(midi=64, beats=4.0)]),
                Measure(number=9, repeat="start", notes=[
                    NoteEvent(midi=68, beats=1.0),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=68, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=71, beats=1.0),
                    NoteEvent(midi=71, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=10, notes=[NoteEvent(midi=71, beats=4.0)]),
                Measure(number=11, notes=[
                    NoteEvent(midi=68, beats=1.0),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=68, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=68, beats=0.5),
                    NoteEvent(midi=71, beats=1.0),
                    NoteEvent(midi=71, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=12, notes=[NoteEvent(midi=71, beats=4.0)]),
                Measure(number=13, notes=[
                    NoteEvent(midi=73, beats=1.0, tie_to_next=True),
                    NoteEvent(midi=73, beats=0.5),
                    NoteEvent(midi=73, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=73, beats=0.5),
                    NoteEvent(midi=71, beats=0.5),
                    NoteEvent(midi=69, beats=0.5),
                    NoteEvent(midi=71, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=14, notes=[NoteEvent(midi=71, beats=4.0)]),
                Measure(number=15, notes=[
                    NoteEvent(midi=73, beats=1.0, tie_to_next=True),
                    NoteEvent(midi=73, beats=0.5),
                    NoteEvent(midi=73, beats=0.5, tie_to_next=True),
                    NoteEvent(midi=73, beats=0.5),
                    NoteEvent(midi=71, beats=0.5),
                    NoteEvent(midi=69, beats=0.5),
                    NoteEvent(midi=71, beats=0.5, tie_to_next=True),
                ]),
                Measure(number=16, repeat="end", notes=[
                    NoteEvent(midi=71, beats=3.0),
                    NoteEvent(midi=None, beats=1.0),
                ]),
            ],
        )
    )


def evaluate_score_accuracy(
    reference: SheetMusicScore,
    predicted: SheetMusicScore,
    bpm: int = 76,
) -> AccuracyReport:
    """Compare predicted score against reference on pitch, duration, measure beats, repeats, and total length."""
    ref_events = flatten_for_playback(reference, bpm=bpm)
    pred_events = flatten_for_playback(predicted, bpm=bpm)

    # Align events using longest common pitch+duration sequence (index-wise with length denominator)
    n_ref = len(ref_events)
    n_pred = len(pred_events)
    denom = max(1, max(n_ref, n_pred))

    # Measure-by-measure comparison for pitch & duration accuracy
    pitch_matches = 0
    dur_matches = 0
    total_ref_notes = 0
    for idx, ref_m in enumerate(reference.measures):
        pred_m = predicted.measures[idx] if idx < len(predicted.measures) else None
        for n_i, rn in enumerate(ref_m.notes):
            total_ref_notes += 1
            if pred_m and n_i < len(pred_m.notes):
                pn = pred_m.notes[n_i]
                if pn.midi == rn.midi:
                    pitch_matches += 1
                if abs(pn.beats - rn.beats) <= 0.02:
                    dur_matches += 1

    val_pred = validate_score(predicted, bpm_override=bpm)
    beat_acc = (val_pred.valid_measures / max(1, val_pred.total_measures)) * 100.0

    ref_repeats = [(m.number, m.repeat) for m in reference.measures if m.repeat]
    pred_repeats = [(m.number, m.repeat) for m in predicted.measures if m.repeat]
    repeat_match = ref_repeats == pred_repeats

    ref_dur = round(sum(e.duration_seconds for e in ref_events), 3)
    pred_dur = round(sum(e.duration_seconds for e in pred_events), 3)

    return AccuracyReport(
        pitch_accuracy_pct=round((pitch_matches / max(1, total_ref_notes)) * 100.0, 1),
        duration_accuracy_pct=round((dur_matches / max(1, total_ref_notes)) * 100.0, 1),
        measure_beat_accuracy_pct=round(beat_acc, 1),
        repeat_match=repeat_match,
        ref_duration_seconds=ref_dur,
        pred_duration_seconds=pred_dur,
        duration_error_seconds=round(abs(pred_dur - ref_dur), 3),
        matched_notes=pitch_matches,
        total_ref_notes=total_ref_notes,
    )


def test_reference_score_self_accuracy():
    ref = build_reference_yesunim_score()
    rep = evaluate_score_accuracy(ref, ref, bpm=76)
    assert rep.pitch_accuracy_pct == 100.0
    assert rep.duration_accuracy_pct == 100.0
    assert rep.measure_beat_accuracy_pct == 100.0
    assert rep.repeat_match is True
    assert rep.duration_error_seconds == 0.0


def test_time_signature_change_and_pitch_cross_check():
    score = normalize_score(
        SheetMusicScore(
            title="변박 & 교차검증 테스트",
            key_signature="E major",
            time_signature="4/4",
            bpm=80,
            measures=[
                Measure(number=1, notes=[NoteEvent(midi=64, beats=4.0)]),
                Measure(number=2, time_signature="3/4", notes=[NoteEvent(midi=68, beats=3.0)]),
                Measure(number=3, time_signature="2/4", notes=[NoteEvent(midi=65, beats=2.0)]),  # F4 not in E major
            ],
        )
    )
    report = validate_score(score)
    assert report.is_fully_valid is True
    assert report.valid_measures == 3
    # F4 (MIDI 65) should trigger a key-signature pitch warning in E major
    assert any("조표(E major) 밖의 음높이" in w.reason for w in report.pitch_warnings)


def test_apply_key_signature_correction():
    from app.validator import apply_key_signature

    raw = normalize_score(
        SheetMusicScore(
            title="조표 보정 테스트",
            key_signature="C major",
            time_signature="4/4",
            bpm=76,
            measures=[
                Measure(
                    number=1,
                    notes=[
                        NoteEvent(midi=67, pitch_name="G4", beats=1.0),
                        NoteEvent(midi=66, pitch_name="F#4", beats=1.0),
                        NoteEvent(midi=62, pitch_name="D4", beats=1.0),
                        NoteEvent(midi=64, pitch_name="E4", beats=1.0),
                    ],
                )
            ],
        )
    )
    fixed = apply_key_signature(raw, "E major")
    assert fixed.key_signature == "E major"
    assert [n.midi for n in fixed.measures[0].notes] == [68, 66, 63, 64]  # G#4, F#4, D#4, E4
    assert [n.pitch_name for n in fixed.measures[0].notes] == ["G#4", "F#4", "D#4", "E4"]


def test_volta_first_and_second_ending_repeat_rules():
    from app.validator import resolve_playback_order

    # M1(|:), M2, M3, M4(1번 괄호 + :|), M5(2번 괄호), M6
    # Expected: 1, 2, 3, 4 (1st pass) -> jump to 1 -> 1, 2, 3, skip 4, 5 (2nd pass) -> 6
    score = normalize_score(
        SheetMusicScore(
            title="도돌이표 1·2번 괄호 테스트",
            measures=[
                Measure(number=1, repeat="start", notes=[NoteEvent(midi=60, beats=4.0)]),
                Measure(number=2, notes=[NoteEvent(midi=62, beats=4.0)]),
                Measure(number=3, notes=[NoteEvent(midi=64, beats=4.0)]),
                Measure(number=4, ending=1, repeat="end", notes=[NoteEvent(midi=65, beats=4.0)]),
                Measure(number=5, ending=2, notes=[NoteEvent(midi=67, beats=4.0)]),
                Measure(number=6, notes=[NoteEvent(midi=72, beats=4.0)]),
            ],
        )
    )
    order = resolve_playback_order(score, expand_repeats=True)
    assert order == [1, 2, 3, 4, 1, 2, 3, 5, 6]

    # Multi-measure 1st ending (M3, M4 both ending=1; M5 ending=2)
    score_multi = normalize_score(
        SheetMusicScore(
            title="2마디 1번 괄호 테스트",
            measures=[
                Measure(number=1, notes=[NoteEvent(midi=60, beats=4.0)]),
                Measure(number=2, notes=[NoteEvent(midi=62, beats=4.0)]),
                Measure(number=3, ending=1, notes=[NoteEvent(midi=64, beats=4.0)]),
                Measure(number=4, ending=1, repeat="end", notes=[NoteEvent(midi=65, beats=4.0)]),
                Measure(number=5, ending=2, notes=[NoteEvent(midi=67, beats=4.0)]),
            ],
        )
    )
    assert resolve_playback_order(score_multi, expand_repeats=True) == [1, 2, 3, 4, 1, 2, 5]
