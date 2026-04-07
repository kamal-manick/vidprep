"""
Configuration for vidprep.

Sets up all directory paths, environment variables, and application constants.
This module is imported first by app.py so that environment variables (HuggingFace
telemetry opt-out, Gradio analytics opt-out) are set before any other module loads.

Directory layout created at startup:
    models/hf_cache/   - Whisper model cache (see ADR-004)
    temp/              - Temporary processing output files
    logs/              - Structured application log
"""
from pathlib import Path
import os

# ---------------------------------------------------------------------------
# Base paths (all relative to the project root)
# ---------------------------------------------------------------------------
SCRIPT_DIR  = Path(__file__).parent
MODELS_DIR  = SCRIPT_DIR / "models"
HF_CACHE_DIR = MODELS_DIR / "hf_cache"
TEMP_DIR    = SCRIPT_DIR / "temp"
LOGS_DIR    = SCRIPT_DIR / "logs"

# Create directories on import so modules can assume they exist
HF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Environment variables
# Set before any HuggingFace or Gradio import to ensure they take effect.
# ---------------------------------------------------------------------------
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"]        = "1"
os.environ["GRADIO_ANALYTICS_ENABLED"]         = "0"

# ---------------------------------------------------------------------------
# FFmpeg binary paths (see ADR-002)
# Place ffmpeg and ffprobe in ffmpeg_bin/ -- see README Installation for
# download instructions.
# Linux/macOS: update to system paths, e.g.:
#   FFMPEG_PATH  = Path("/usr/bin/ffmpeg")
#   FFPROBE_PATH = Path("/usr/bin/ffprobe")
# macOS (Homebrew):
#   FFMPEG_PATH  = Path("/opt/homebrew/bin/ffmpeg")
#   FFPROBE_PATH = Path("/opt/homebrew/bin/ffprobe")
# ---------------------------------------------------------------------------
FFMPEG_PATH  = SCRIPT_DIR / "ffmpeg_bin" / "ffmpeg.exe"
FFPROBE_PATH = SCRIPT_DIR / "ffmpeg_bin" / "ffprobe.exe"

# ---------------------------------------------------------------------------
# Upload limits
# ---------------------------------------------------------------------------
MAX_UPLOAD_SIZE_MB    = 1024                              # 1 GB
MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024

# ---------------------------------------------------------------------------
# Video compression presets
# Only resolutions lower than the source are offered as options.
# Ordered highest to lowest so the dropdown presents them in a natural order.
# ---------------------------------------------------------------------------
COMPRESSION_PRESETS: dict[str, dict[str, int]] = {
    "1080p": {"width": 1920, "height": 1080},
    "720p":  {"width": 1280, "height": 720},
    "480p":  {"width": 854,  "height": 480},
}

# Compression is only offered for videos taller than this (i.e., > 480p)
MIN_HEIGHT_FOR_COMPRESSION = 480

# ---------------------------------------------------------------------------
# Whisper model
# The "base" model balances speed and accuracy for clear speech on CPU.
# Larger options: "small", "medium", "large-v3"
# ---------------------------------------------------------------------------
DEFAULT_WHISPER_MODEL = "base"

# ---------------------------------------------------------------------------
# Chunk sizing
# Applied as a multiplier on the target MB to account for VBR bitrate peaks.
# A value of 0.85 means chunks target 85% of the requested size.
# See ADR-005 and video_splitter.py for the full calculation.
# ---------------------------------------------------------------------------
CHUNK_SIZE_SAFETY_MARGIN = 0.85

# ---------------------------------------------------------------------------
# Server settings
# ---------------------------------------------------------------------------
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8775
