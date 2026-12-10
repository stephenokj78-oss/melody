from __future__ import annotations

import hashlib
import json
import math
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import mido
import numpy as np

from app.config import RENDERS_DIR, find_ffmpeg, find_fluidsynth, find_soundfont
from app.models import RenderOptions, SheetMusicScore
from app.validator import PlaybackEvent, flatten_for_playback, parse_time_signature

# Popular General MIDI instruments for Korean praise / melody playback
GM_INSTRUMENTS = [
    {"program": 0, "name": "Acoustic Grand Piano (그랜드 피아노)"},
    {"program": 1, "name": "Bright Acoustic Piano (브라이트 피아노)"},
    {"program": 4, "name": "Electric Piano 1 (일렉트릭 피아노)"},
    {"program": 19, "name": "Church Organ (파이프 오르간)"},
    {"program": 24, "name": "Acoustic Guitar (어쿠스틱 기타)"},
    {"program": 40, "name": "Violin (바이올린)"},
    {"program": 48, "name": "String Ensemble (스트링 앙상블)"},
    {"program": 52, "name": "Choir Aahs (합창 패드)"},
    {"program": 73, "name": "Flute (플루트)"},
]


@dataclass
class RenderResult:
    render_id: str
    midi_path: Path
    wav_path: Path
    mp3_path: Optional[Path]
    engine: str  # "fluidsynth" or "numpy_piano"
    audio_format: str  # "mp3" or "wav"
    duration_seconds: float


def build_midi_file(
    events: List[PlaybackEvent],
    output_midi: Path,
    bpm: int,
    program: int = 0,
    velocity: int = 96,
    time_signature: str = "4/4",
    metronome: bool = False,
) -> Path:
    """Create a standard MIDI file from flattened playback events."""
    ticks_per_beat = 480
    mid = mido.MidiFile(ticks_per_beat=ticks_per_beat)

    # Melody track
    track = mido.MidiTrack()
    mid.tracks.append(track)

    num, den, _ = parse_time_signature(time_signature)
    track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    track.append(mido.MetaMessage("time_signature", numerator=num, denominator=den, time=0))
    track.append(mido.Message("program_change", program=program, channel=0, time=0))

    pending_rest_ticks = 0
    for ev in events:
        ticks = max(1, int(round(ev.beats * ticks_per_beat)))
        if ev.midi is None:
            pending_rest_ticks += ticks
        else:
            # Reference articulation (94% gate, matching render_living_hope.py)
            note_on_ticks = max(1, int(round(ticks * 0.94)))
            gap_ticks = ticks - note_on_ticks
            track.append(
                mido.Message("note_on", note=ev.midi, velocity=velocity, channel=0, time=pending_rest_ticks)
            )
            track.append(
                mido.Message("note_off", note=ev.midi, velocity=0, channel=0, time=note_on_ticks)
            )
            pending_rest_ticks = gap_ticks

    # FluidSynth appends natural piano release/reverb tail after end_of_track
    track.append(mido.MetaMessage("end_of_track", time=pending_rest_ticks))

    if metronome:
        metro_track = mido.MidiTrack()
        mid.tracks.append(metro_track)
        total_beats = int(math.ceil(sum(ev.beats for ev in events)))
        beat_ticks = ticks_per_beat
        for beat_idx in range(total_beats):
            note = 76 if (beat_idx % max(1, num) == 0) else 77  # Hi/Lo Wood Block on GM ch 9
            metro_track.append(mido.Message("note_on", note=note, velocity=70, channel=9, time=0))
            metro_track.append(
                mido.Message("note_off", note=note, velocity=0, channel=9, time=beat_ticks)
            )
        metro_track.append(mido.MetaMessage("end_of_track", time=0))

    mid.save(str(output_midi))
    return output_midi


def _normalize_wav_peak(wav_path: Path, target_peak: float = 0.89) -> None:
    """Peak-normalize a 16-bit PCM WAV file to -1 dBFS so single-note melodies sound loud and clear without clipping."""
    with wave.open(str(wav_path), "rb") as wf:
        params = wf.getparams()
        raw = wf.readframes(params.nframes)
    if not raw or params.sampwidth != 2:
        return
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak < 1e-5:
        return
    # Cap max gain boost at 12x (+21.5 dB) to avoid amplifying silence/noise floor
    gain = min(target_peak / peak, 12.0)
    normalized = np.clip(samples * gain, -1.0, 1.0)
    pcm16 = (normalized * 32767.0).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setparams(params)
        wf.writeframes(pcm16.tobytes())


def _synthesize_with_fluidsynth(midi_path: Path, wav_path: Path) -> bool:
    fluidsynth_bin = find_fluidsynth()
    soundfont_path = find_soundfont()
    if not fluidsynth_bin or not soundfont_path:
        return False

    cmd = [
        fluidsynth_bin,
        "-ni",
        "-g",
        "1.5",
        "-F",
        str(wav_path),
        "-r",
        "44100",
        soundfont_path,
        str(midi_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode == 0 and wav_path.is_file() and wav_path.stat().st_size > 1000:
        _normalize_wav_peak(wav_path, target_peak=0.89)
        return True
    return False


def _midi_to_freq(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _synthesize_with_numpy_piano(
    events: List[PlaybackEvent],
    wav_path: Path,
    sample_rate: int = 44100,
    velocity: int = 96,
    program: int = 0,
) -> Path:
    """High-quality warm NumPy additive synthesizer fallback when FluidSynth/SF2 is absent."""
    tail_sec = 1.2
    total_sec = sum(ev.duration_seconds for ev in events) + tail_sec
    total_samples = max(sample_rate, int(math.ceil(total_sec * sample_rate)))
    left = np.zeros(total_samples, dtype=np.float64)
    right = np.zeros(total_samples, dtype=np.float64)

    amp_scale = (velocity / 127.0) * 0.42

    # Timbre presets by GM program family
    if program in (19, 48, 52):  # Organ / Strings / Choir (sustained)
        harmonics = [(1, 1.0), (2, 0.55), (3, 0.35), (4, 0.2), (5, 0.1)]
        decay_rate = 0.6
        attack_sec = 0.04
    elif program == 73:  # Flute
        harmonics = [(1, 1.0), (2, 0.28), (3, 0.08)]
        decay_rate = 0.9
        attack_sec = 0.035
    else:  # Piano / Guitar default
        harmonics = [(1, 1.0), (2, 0.48), (3, 0.22), (4, 0.12), (5, 0.06), (6, 0.03)]
        decay_rate = 2.4
        attack_sec = 0.008

    cursor_sec = 0.0
    for ev in events:
        if ev.midi is not None:
            freq = _midi_to_freq(ev.midi)
            # Include a short release tail overlapping slightly for natural piano sustain
            release_sec = 0.35
            note_total_sec = ev.duration_seconds + release_sec
            start_idx = int(round(cursor_sec * sample_rate))
            n_samples = int(round(note_total_sec * sample_rate))
            end_idx = min(total_samples, start_idx + n_samples)
            actual_n = end_idx - start_idx
            if actual_n > 0:
                t = np.arange(actual_n, dtype=np.float64) / sample_rate
                sig = np.zeros(actual_n, dtype=np.float64)
                for h_num, h_amp in harmonics:
                    if freq * h_num < sample_rate * 0.45:
                        # Faster decay for higher harmonics (realistic piano string physics)
                        h_decay = np.exp(-decay_rate * (0.7 + 0.45 * h_num) * t)
                        sig += h_amp * np.sin(2.0 * np.pi * freq * h_num * t) * h_decay

                # Smooth attack & release envelope
                env = np.ones(actual_n, dtype=np.float64)
                att_n = min(actual_n, max(1, int(attack_sec * sample_rate)))
                env[:att_n] = np.linspace(0.0, 1.0, att_n)

                rel_start = min(actual_n, int(ev.duration_seconds * sample_rate))
                if rel_start < actual_n:
                    rel_n = actual_n - rel_start
                    env[rel_start:] = np.linspace(1.0, 0.0, rel_n) ** 1.5

                note_wave = sig * env * amp_scale
                # Gentle stereo imaging based on pitch (bass slightly left, treble slightly right)
                pan = np.clip((ev.midi - 60) / 36.0, -0.35, 0.35)
                l_gain = math.sqrt(0.5 * (1.0 - pan))
                r_gain = math.sqrt(0.5 * (1.0 + pan))
                left[start_idx:end_idx] += note_wave * l_gain
                right[start_idx:end_idx] += note_wave * r_gain

        cursor_sec += ev.duration_seconds

    # Soft-clip / normalize peak to -1 dBFS
    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo))) if stereo.size else 1.0
    if peak > 0.0:
        stereo = stereo / max(peak, 1.0) * 0.89

    pcm16 = (np.clip(stereo, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return wav_path


def _convert_wav_to_mp3(wav_path: Path, mp3_path: Path, bitrate: str = "192k") -> bool:
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        return False
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(wav_path),
        "-ar",
        "44100",
        "-codec:a",
        "libmp3lame",
        "-b:a",
        bitrate,
        str(mp3_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return proc.returncode == 0 and mp3_path.is_file() and mp3_path.stat().st_size > 500


def render_score_to_audio(score: SheetMusicScore, options: RenderOptions) -> RenderResult:
    """Render a SheetMusicScore to MIDI -> WAV (FluidSynth or NumPy) -> MP3 (FFmpeg 192 kbps)."""
    payload = {
        "v": 2,
        "score": score.model_dump(),
        "options": options.model_dump(),
        "engine_hint": "fluidsynth" if (find_fluidsynth() and find_soundfont()) else "numpy_piano",
    }
    render_id = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]

    midi_path = RENDERS_DIR / f"{render_id}.mid"
    wav_path = RENDERS_DIR / f"{render_id}.wav"
    mp3_path = RENDERS_DIR / f"{render_id}.mp3"

    events = flatten_for_playback(
        score=score,
        bpm=options.bpm,
        transpose=options.transpose,
        repeat=options.repeat,
        expand_repeats=options.expand_repeats,
    )
    duration_seconds = round(sum(ev.duration_seconds for ev in events), 3)

    build_midi_file(
        events=events,
        output_midi=midi_path,
        bpm=options.bpm,
        program=options.program,
        velocity=options.velocity,
        time_signature=score.time_signature,
        metronome=options.metronome,
    )

    if _synthesize_with_fluidsynth(midi_path, wav_path):
        engine = "fluidsynth"
    else:
        _synthesize_with_numpy_piano(
            events=events,
            wav_path=wav_path,
            velocity=options.velocity,
            program=options.program,
        )
        engine = "numpy_piano"

    if _convert_wav_to_mp3(wav_path, mp3_path, bitrate="192k"):
        return RenderResult(
            render_id=render_id,
            midi_path=midi_path,
            wav_path=wav_path,
            mp3_path=mp3_path,
            engine=engine,
            audio_format="mp3",
            duration_seconds=duration_seconds,
        )

    return RenderResult(
        render_id=render_id,
        midi_path=midi_path,
        wav_path=wav_path,
        mp3_path=None,
        engine=engine,
        audio_format="wav",
        duration_seconds=duration_seconds,
    )
