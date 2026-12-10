from __future__ import annotations

import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
SCORES_DIR = DATA_DIR / "scores"
RENDERS_DIR = DATA_DIR / "renders"
UPLOADS_DIR = DATA_DIR / "uploads"
TOOLS_DIR = BASE_DIR / "tools"
ASSETS_DIR = BASE_DIR / "assets"

for _d in (SCORES_DIR, RENDERS_DIR, UPLOADS_DIR, ASSETS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def get_gemini_api_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()


def save_gemini_api_key(api_key: str) -> None:
    """Persist GEMINI_API_KEY to local .env file and update current process env."""
    cleaned = api_key.strip()
    if not cleaned:
        return
    os.environ["GEMINI_API_KEY"] = cleaned
    env_path = BASE_DIR / ".env"
    lines: list[str] = []
    found = False
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                lines.append(f"GEMINI_API_KEY={cleaned}")
                found = True
            else:
                lines.append(line)
    if not found:
        lines.append(f"GEMINI_API_KEY={cleaned}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def get_default_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-4-carbon").strip() or "gemini-4-carbon"


def find_ffmpeg() -> str | None:
    env_path = os.getenv("FFMPEG_PATH", "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    return shutil.which("ffmpeg")


def find_fluidsynth() -> str | None:
    env_path = os.getenv("FLUIDSYNTH_PATH", "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    local_candidates = list(TOOLS_DIR.glob("**/fluidsynth.exe")) + list(
        TOOLS_DIR.glob("**/fluidsynth")
    )
    for cand in local_candidates:
        if cand.is_file():
            return str(cand)
    return shutil.which("fluidsynth")


def find_soundfont() -> str | None:
    env_path = os.getenv("SOUNDFONT_PATH", "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    for sf in sorted(ASSETS_DIR.glob("*.sf2")):
        if sf.is_file() and sf.stat().st_size > 1024:
            return str(sf)
    # Common system locations on Windows / Linux / macOS
    common_paths = [
        Path("C:/soundfonts/FluidR3_GM.sf2"),
        Path("/usr/share/sounds/sf2/FluidR3_GM.sf2"),
        Path("/usr/share/soundfonts/FluidR3_GM.sf2"),
    ]
    for p in common_paths:
        if p.is_file():
            return str(p)
    return None
