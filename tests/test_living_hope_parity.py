from __future__ import annotations

import re
import subprocess
import wave

from app.audio_engine import render_score_to_audio
from app.models import Measure, NoteEvent, RenderOptions, SheetMusicScore
from app.validator import flatten_for_playback, normalize_score

# Reference measure map & repeat order from living_hope_source/render_living_hope.py
LIVING_HOPE_MEASURES = {
    0: "r:.5 C:.5 C:.5 E:.5",
    1: "E:1 E:1 r:.5 C:.5 D:.5 E:.5",
    2: "E:1 D:1 r:.5 C:.5 E:.5 G:.5",
    3: "A:1 A:1 r:.5 G:.5 G:.75 E:.25",
    4: "D:2 r:.5",
    5: "C:.5 C:.5 E:.5",
    6: "E:1 E:1 r:.5 C:.5 D:.5 E:.5",
    7: "E:1 D:1 r:.5 C:.5 E:.5 D:.5",
    8: "C:1.5 E:.5 D:1.5 C:.25 C:.25",
    9: "C:2 r:.5",
    10: "C:.5 D:.5 E:.5",
    11: "A:1 A:1 r:.5 A:.5 A:.5 G:.5",
    12: "G:.75 E:.25 E:1 r:.5 A:.5 A:.5 G:.5",
    13: "G:1 E:1 F:1 E:.75 D:.25",
    14: "D:2 r:.5",
    15: "C:.5 C:.5 D:.25 E:.25",
    16: "E:1 E:1 r:.5 C:.5 D:.5 E:.5",
    17: "E:.75 D:.25 D:1 r:1 E:.5 D:.5",
    18: "C:1.5 E:.25 E:.25 E:1 D:.75 C:.25",
    19: "C:3 r:1",
    20: "r:2 r:.5 C:.5 C:.5 E:.5",
    21: "C:2 r:1 c:.5 B:.5",
    22: "A:2 G:1 G:.5 c:.5",
    23: "B:.5 B:.5 B:.5 c:.5 c:1 c:.5 B:.5",
    24: "A:2 G:1 G:.5 c:.5",
    25: "B:.5 B:.5 B:.5 c:.5 c:1 c:.5 B:.5",
    26: "A:.5 A:.5 A:.5 c:.5 c:1 c:.5 c:.5",
    27: "d:.5 e:.5 d:.5 c:.5 c:1 c:.5 B:.5",
    28: "c:1.5 e:.25 e:.25 e:1 d:1",
    29: "c:3 c:.5 B:.5",
    30: "c:3 r:1",
    31: "r:2 r:.5 C:.5 C:.5 E:.5",
    32: "E:1 E:1 r:.5 C:.5 D:.5 E:.5",
    33: "E:1 D:1 r:.5 C:.5 E:.5 G:.5",
    34: "A:1 A:1 r:.5 G:.5 G:.75 E:.25",
    35: "D:2 r:.5",
    36: "C:.5 C:.5 E:.5",
    37: "E:1 E:1 r:.5 C:.5 D:.5 E:.5",
    38: "E:.75 D:.25 D:1 r:1 E:.5 D:.5",
    39: "C:1 C:.5 E:.5 E:1 D:.75 C:.25",
    40: "C:2 r:.5",
    41: "C:.5 C:.5 E:.5",
    42: "E:1 E:1 r:.5 C:.5 D:.5 E:.5",
    43: "E:.75 D:.25 D:1 r:.5 C:.5 c:.5 B:.5",
    44: "A:1 A:1 r:.5 c:.5 c:.75 d:.25",
    45: "d:2 r:.5",
    46: "c:.5 c:.5 e:.5",
    47: "e:1 e:1 r:.5 c:.5 d:.5 e:.5",
    48: "e:.75 d:.25 d:1 r:1 e:.5 d:.5",
    49: "c:1 c:.5 e:.5 e:1 d:.75 c:.25",
    50: "c:3 e:.5 d:.5",
    51: "c:1 c:.5 e:.5 e:1 d:.75 c:.25",
    52: "c:3 e:.5 d:.5",
    53: "c:1 c:.5 e:.5 e:1 d:.75 c:.25",
    54: "c:3 c:.5 B:.5",
}
for _i in range(55, 63):
    LIVING_HOPE_MEASURES[_i] = LIVING_HOPE_MEASURES[_i - 33]
LIVING_HOPE_MEASURES.update(
    {
        63: "c:3 c:.5 B:.5",
        64: LIVING_HOPE_MEASURES[28],
        65: "c:3 c:.5 B:.5",
        66: "c:1.5 g:.25 e:.25 e:1 d:1",
        67: "c:3 r:1",
    }
)

_LH_PITCH = dict(zip("CDEFGABcdefgab", [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83]))
_LH_PITCH["r"] = None


def build_living_hope_score() -> SheetMusicScore:
    measures: list[Measure] = []
    # Shift 0-based keys to 1-based measure numbers (m_num = key + 1)
    for k in sorted(LIVING_HOPE_MEASURES.keys()):
        raw = LIVING_HOPE_MEASURES[k].split()
        notes = []
        for idx, tok in enumerate(raw):
            p, d = tok.split(":")
            tie = (k == 8 and idx == len(raw) - 1)  # bar 8 -> bar 9 C4 tie
            notes.append(NoteEvent(midi=_LH_PITCH[p], beats=float(d), tie_to_next=tie))
        measures.append(Measure(number=k + 1, notes=notes))

    raw_order = (
        [0]
        + list(range(1, 21))
        + list(range(1, 19))
        + [21]
        + list(range(22, 30))
        + list(range(22, 29))
        + [30]
        + list(range(31, 63))
        + list(range(55, 62))
        + list(range(63, 68))
    )
    playback_order = [k + 1 for k in raw_order]

    return normalize_score(
        SheetMusicScore(
            title="주 예수 나의 산 소망 (Living Hope - Reference)",
            key_signature="C major",
            time_signature="4/4",
            bpm=70,
            measures=measures,
            playback_order=playback_order,
        )
    )


def test_living_hope_engine_parity():
    """Verify our FluidSynth + FFmpeg engine matches render_living_hope.py (362 beats, 70 BPM, ~311.3s, 44.1kHz 192kbps)."""
    score = build_living_hope_score()
    events = flatten_for_playback(score, bpm=70, expand_repeats=True)
    total_beats = round(sum(ev.beats for ev in events), 4)
    assert total_beats == 362.0
    assert len(events) == 491

    result = render_score_to_audio(
        score,
        RenderOptions(bpm=70, transpose=0, program=0, repeat=1, expand_repeats=True, velocity=82),
    )
    assert result.engine == "fluidsynth"
    assert result.audio_format == "mp3"
    assert result.mp3_path is not None and result.mp3_path.is_file()

    # Verify WAV sample rate (44.1 kHz), stereo (2 ch), and duration (~311.3s)
    with wave.open(str(result.wav_path), "rb") as wf:
        assert wf.getframerate() == 44100
        assert wf.getnchannels() == 2
        wav_duration = wf.getnframes() / float(wf.getframerate())
    # Reference living_hope_70bpm.mp3 duration is 311.327s (310.286s music + ~1s tail)
    assert abs(wav_duration - 311.327) < 2.0

    # Verify MP3 stream metadata via ffmpeg -i (no ffprobe required)
    probe = subprocess.run(
        ["ffmpeg", "-i", str(result.mp3_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    meta = probe.stderr
    assert "44100 Hz" in meta
    assert "stereo" in meta
    assert "192 kb/s" in meta
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", meta)
    assert m_dur is not None
    mp3_dur = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
    # Reference living_hope_70bpm.mp3 duration is 311.327s (310.286s music + FluidSynth natural tail)
    assert abs(mp3_dur - 311.327) < 2.5
    # Reference file size is ~7.47 MB
    assert result.mp3_path.stat().st_size > 7_000_000
