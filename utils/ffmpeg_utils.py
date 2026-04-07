"""
ffmpeg_utils.py

Thin wrappers around ffprobe for video metadata queries, plus formatting helpers.

Design intent:
    All subprocess calls use capture_output=True and check=True so that
    failures raise CalledProcessError rather than silently returning empty
    output. JSON output format (-of json) is used for ffprobe queries because
    it is stable across FFmpeg versions and easy to parse without regex.

    CREATE_NO_WINDOW is passed on Windows (os.name == 'nt') to prevent
    console windows from flashing when FFmpeg runs as a subprocess of a
    GUI or web application.
"""
import subprocess
import os
import json
from pathlib import Path
from typing import Tuple

from config import FFMPEG_PATH, FFPROBE_PATH


def get_video_duration(file_path: str) -> float:
    """
    Get the total duration of a video or audio file in seconds.

    Args:
        file_path: Path to the media file

    Returns:
        Duration in seconds as a float

    Raises:
        RuntimeError: If ffprobe fails or the duration field is missing
    """
    cmd = [
        str(FFPROBE_PATH),
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        file_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        data = json.loads(result.stdout)
        return float(data["format"]["duration"])
    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as e:
        raise RuntimeError(f"Failed to get video duration: {e}")


def get_video_resolution(file_path: str) -> Tuple[int, int]:
    """
    Get the resolution of the first video stream in a file.

    Args:
        file_path: Path to the media file

    Returns:
        Tuple of (width, height) in pixels

    Raises:
        RuntimeError: If ffprobe fails or no video stream is found
    """
    cmd = [
        str(FFPROBE_PATH),
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "json",
        file_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        data = json.loads(result.stdout)
        stream = data["streams"][0]
        return int(stream["width"]), int(stream["height"])
    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError, IndexError) as e:
        raise RuntimeError(f"Failed to get video resolution: {e}")


def get_video_info(file_path: str) -> dict:
    """
    Get duration, bitrate, width, and height in a single ffprobe call.

    Args:
        file_path: Path to the media file

    Returns:
        Dictionary with keys: duration (float), bitrate (int),
        width (int, if a video stream exists), height (int, if a video stream exists)

    Raises:
        RuntimeError: If ffprobe fails
    """
    cmd = [
        str(FFPROBE_PATH),
        "-v", "error",
        "-show_entries", "format=duration,bit_rate:stream=width,height",
        "-of", "json",
        file_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        data = json.loads(result.stdout)

        info = {
            "duration": float(data["format"].get("duration", 0)),
            "bitrate":  int(data["format"].get("bit_rate", 0)),
        }

        for stream in data.get("streams", []):
            if "width" in stream and "height" in stream:
                info["width"]  = int(stream["width"])
                info["height"] = int(stream["height"])
                break

        return info
    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as e:
        raise RuntimeError(f"Failed to get video info: {e}")


def get_file_size_mb(file_path: str) -> float:
    """
    Return the size of a file in megabytes.

    Args:
        file_path: Path to the file

    Returns:
        File size in MB as a float
    """
    size_bytes = os.path.getsize(file_path)
    return size_bytes / (1024 * 1024)


def format_duration(seconds: float) -> str:
    """
    Format a duration in seconds as a human-readable string.

    Args:
        seconds: Duration in seconds

    Returns:
        "M:SS" for durations under an hour, "H:MM:SS" otherwise.
        Examples: "5:30", "1:23:45"
    """
    hours   = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs    = int(seconds % 60)

    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    else:
        return f"{minutes}:{secs:02d}"


def format_size_mb(size_mb: float) -> str:
    """
    Format a size in megabytes as a human-readable string.

    Args:
        size_mb: Size in megabytes

    Returns:
        "512MB" for values under 1024, "1.5GB" for values of 1024 or more
    """
    if size_mb >= 1024:
        return f"{size_mb / 1024:.1f}GB"
    else:
        return f"{size_mb:.0f}MB"


def check_ffmpeg_available() -> bool:
    """
    Verify that both FFmpeg and FFprobe binaries are present and executable.

    Runs each binary with -version to confirm it responds correctly.

    Returns:
        True if both binaries are available, False otherwise
    """
    try:
        for path in [FFMPEG_PATH, FFPROBE_PATH]:
            if not Path(path).exists():
                return False
            subprocess.run(
                [str(path), "-version"],
                capture_output=True,
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False
