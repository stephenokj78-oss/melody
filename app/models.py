from __future__ import annotations

from typing import List, Optional, Union

from pydantic import BaseModel, Field


class NoteEvent(BaseModel):
    """Single note or rest inside a measure."""

    midi: Optional[int] = Field(
        default=None,
        description="MIDI pitch number (e.g. 60=C4, 64=E4, 68=G#4). Null for a rest.",
    )
    pitch_name: Optional[str] = Field(
        default=None,
        description="Human-readable pitch name like 'E4', 'G#4', or 'REST'.",
    )
    beats: float = Field(
        gt=0,
        description="Duration in quarter-note beats (4.0, 3.0, 2.0, 1.5, 1.0, 0.5, 0.25).",
    )
    tie_to_next: bool = Field(
        default=False,
        description="True if tied to the immediately following note of the same pitch.",
    )
    lyric: Optional[str] = Field(default=None)
    uncertain: bool = Field(default=False, description="True if AI or cross-check flagged this note as uncertain.")


class Measure(BaseModel):
    """A single measure (bar) in the score."""

    number: int = Field(ge=1, description="1-based measure index.")
    time_signature: Optional[str] = Field(
        default=None,
        description="Optional per-measure time signature override if meter changes mid-song.",
    )
    repeat: Optional[str] = Field(
        default=None,
        description="Optional repeat marker: 'start', 'end', 'both', or null.",
    )
    ending: Optional[int] = Field(
        default=None,
        ge=1,
        le=4,
        description="Optional volta ending bracket number (1 = 1st ending, 2 = 2nd ending).",
    )
    system: Optional[int] = Field(
        default=None,
        ge=1,
        description="1-based staff line (system) index where this measure appears on the sheet.",
    )
    notes: List[NoteEvent] = Field(default_factory=list)


class UncertainNoteFlag(BaseModel):
    measure_number: int
    note_index: int
    reason: str


class AnalysisMetrics(BaseModel):
    model_used: str = ""
    thinking_level: str = "medium"
    systems_detected: int = 1
    api_calls: int = 0
    reread_calls: int = 0
    total_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class SheetMusicScore(BaseModel):
    """Structured representation of a monophonic sheet music score."""

    title: str = Field(default="제목 없음")
    key_signature: str = Field(default="C major")
    time_signature: str = Field(default="4/4")
    bpm: int = Field(default=80, ge=30, le=240)
    measures: List[Measure] = Field(default_factory=list)
    playback_order: Optional[List[int]] = Field(
        default=None,
        description="Optional explicit sequence of 1-based measure numbers to play (e.g. expanded repeats/endings).",
    )
    uncertain_notes: List[UncertainNoteFlag] = Field(default_factory=list)
    notes_comment: Optional[str] = Field(default=None)


# ---------------------------------------------------------------------------
# Compact schemas sent to Gemini API (minimizes tokens & latency)
# ---------------------------------------------------------------------------

class GlobalMetadata(BaseModel):
    """Pass 0: Lightweight global header extraction from full image."""

    title: str = Field(default="제목 없음", description="Song title.")
    key_signature: str = Field(default="C major", description="Key signature, e.g. 'E major', 'G major', 'F major'.")
    time_signature: str = Field(default="4/4", description="Primary time signature, e.g. '4/4', '3/4', '2/4', '6/8'.")
    bpm: int = Field(default=80, ge=30, le=240, description="Suggested tempo BPM.")
    notes_comment: Optional[str] = Field(default=None, description="Brief notes about repeats or pickup bars.")


class CompactMeasure(BaseModel):
    """Compact measure using pitch-letter tokens: 'G#4:0.5 F#4:0.5 A4:0.5~' (r=rest, ~=tie)."""

    m: int = Field(ge=1, description="1-based measure number.")
    ts: Optional[str] = Field(default=None, description="Time signature ONLY if changed in this measure (e.g. '3/4').")
    rep: Optional[str] = Field(default=None, description="Repeat sign: 'start', 'end', 'both', or null.")
    tokens: str = Field(
        description=(
            "Space-separated note tokens in pitch:beats format. Use 'r' for rest and trailing '~' for tie_to_next. "
            "Apply key signature accidentals explicitly (e.g. F#4, G#4, C#5, Bb4). "
            "Example: 'r:2 G#4:0.5 F#4:0.5 G#4:0.5 A4:0.5~'"
        )
    )
    u: List[int] = Field(
        default_factory=list,
        description="0-based token indices that are visually uncertain.",
    )


class CompactLineResponse(BaseModel):
    """Compact per-system (1 line of staff) transcription response."""

    measures: List[CompactMeasure] = Field(description="Ordered measures in this single staff line.")


class MeasureValidation(BaseModel):
    measure_number: int
    time_signature: str = "4/4"
    expected_beats: float
    actual_beats: float
    is_valid: bool
    is_pickup_or_ending: bool = False
    message: str


class ValidationReport(BaseModel):
    time_signature: str
    expected_beats_per_measure: float
    total_measures: int
    valid_measures: int
    invalid_measures: List[MeasureValidation]
    all_measures: List[MeasureValidation]
    pitch_warnings: List[UncertainNoteFlag] = Field(default_factory=list)
    total_beats: float
    estimated_duration_seconds: float
    is_fully_valid: bool


class RenderOptions(BaseModel):
    bpm: int = Field(default=80, ge=30, le=240)
    transpose: int = Field(default=0, ge=-12, le=12, description="Semitones to transpose (-12..+12)")
    program: int = Field(default=0, ge=0, le=127, description="General MIDI instrument program (0=Acoustic Grand Piano)")
    repeat: int = Field(default=1, ge=1, le=5, description="Number of times to repeat the melody")
    expand_repeats: bool = Field(default=True, description="Expand playback_order or repeat barlines into full song order")
    velocity: int = Field(default=110, ge=20, le=127, description="MIDI note velocity (110 for clear, rich piano tone)")
    metronome: bool = Field(default=False, description="Optional count-in / metronome clicks")
