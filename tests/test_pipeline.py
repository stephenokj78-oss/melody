from __future__ import annotations

from fastapi.testclient import TestClient

from app.audio_engine import render_score_to_audio
from app.main import _build_sample_score, app
from app.models import Measure, NoteEvent, RenderOptions, SheetMusicScore
from app.validator import beats_to_seconds, flatten_for_playback, validate_score


def test_beats_to_seconds_formula():
    # At 120 BPM: quarter=0.5s, half=1.0s, whole=2.0s, eighth=0.25s, sixteenth=0.125s
    assert beats_to_seconds(4.0, 120) == 2.0
    assert beats_to_seconds(2.0, 120) == 1.0
    assert beats_to_seconds(1.0, 120) == 0.5
    assert beats_to_seconds(0.5, 120) == 0.25
    assert beats_to_seconds(0.25, 120) == 0.125


def test_validate_score_4_4_valid_and_invalid():
    score = SheetMusicScore(
        title="테스트 4/4",
        key_signature="C major",
        time_signature="4/4",
        bpm=120,
        measures=[
            Measure(
                number=1,
                notes=[
                    NoteEvent(midi=60, beats=1.0),
                    NoteEvent(midi=62, beats=0.5),
                    NoteEvent(midi=64, beats=0.5),
                    NoteEvent(midi=65, beats=2.0),
                ],
            ),
            Measure(
                number=2,
                notes=[
                    NoteEvent(midi=67, beats=2.0),
                    NoteEvent(midi=64, beats=1.0),  # total 3.0 != 4.0
                ],
            ),
        ],
    )
    report = validate_score(score)
    assert report.expected_beats_per_measure == 4.0
    assert report.total_measures == 2
    assert report.valid_measures == 1
    assert not report.is_fully_valid
    assert report.invalid_measures[0].measure_number == 2


def test_flatten_ties_and_transpose_and_repeat():
    score = SheetMusicScore(
        title="붙임줄 테스트",
        time_signature="4/4",
        bpm=120,
        measures=[
            Measure(
                number=1,
                notes=[
                    NoteEvent(midi=60, beats=2.0, tie_to_next=True),
                    NoteEvent(midi=60, beats=2.0),
                ],
            )
        ],
    )
    events = flatten_for_playback(score, bpm=120, transpose=2, repeat=2)
    assert len(events) == 2
    assert events[0].midi == 62  # C4 + 2 semitones = D4
    assert events[0].beats == 4.0
    assert events[0].duration_seconds == 2.0


def test_render_sample_score_to_mp3():
    score = _build_sample_score()
    result = render_score_to_audio(
        score=score,
        options=RenderOptions(bpm=100, transpose=2, program=0, repeat=1),
    )
    assert result.midi_path.is_file()
    assert result.wav_path.is_file()
    assert result.audio_format == "mp3"
    assert result.mp3_path is not None and result.mp3_path.is_file()
    assert result.mp3_path.stat().st_size > 2000


def test_fastapi_endpoints():
    client = TestClient(app)

    status_res = client.get("/api/status")
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert "gemini-4-neon" in status_data["allowed_models"]
    assert status_data["ffmpeg_available"] is True

    sample_res = client.post("/api/scores/sample")
    assert sample_res.status_code == 200
    sample_data = sample_res.json()
    score_id = sample_data["record"]["score_id"]
    assert sample_data["validation"]["total_measures"] == 9

    render_res = client.post(
        "/api/render",
        json={
            "score_id": score_id,
            "options": {"bpm": 96, "transpose": 0, "program": 0, "repeat": 1},
        },
    )
    assert render_res.status_code == 200
    render_data = render_res.json()
    assert render_data["audio_format"] == "mp3"

    audio_res = client.get(render_data["audio_url"])
    assert audio_res.status_code == 200
    assert len(audio_res.content) > 2000
