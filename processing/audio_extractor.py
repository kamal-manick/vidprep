"""
audio_extractor.py

Extracts the audio track from a video file and saves it as an MP3.

Design intent:
    Audio extraction is often the best first step before sending a recording
    to an AI tool. For content that is primarily speech (meetings, demos,
    walkthroughs), an MP3 is a fraction of the video file size and carries
    all the information the AI needs. Most AI tools that accept video also
    accept audio, so extraction does not require switching tools.

    The encoder is libmp3lame with -q:a 2 (VBR, approximately 192 kbps).
    This is a high-quality setting that keeps file sizes small while
    preserving speech intelligibility. The -vn flag suppresses the video
    stream entirely so FFmpeg does not attempt to process or mux it.

    Progress is tracked via out_time_us from FFmpeg's -progress pipe:1
    output, consistent with the approach used in video_compressor.py.
"""
import subprocess
import os
import re
from pathlib import Path
from typing import Optional, Callable

from config import FFMPEG_PATH, FFPROBE_PATH, TEMP_DIR
from utils.logger import log_action, log_error
from utils.ffmpeg_utils import get_video_duration, get_file_size_mb, format_size_mb, format_duration


def has_audio_stream(file_path: str) -> bool:
    """
    Check whether the video file contains at least one audio stream.

    Uses ffprobe to query the first audio stream. Returns False if the file
    has no audio (e.g., a screen recording with audio capture disabled) so
    the caller can surface a meaningful error before attempting extraction.

    Args:
        file_path: Path to the video file

    Returns:
        True if an audio stream is present, False otherwise
    """
    cmd = [
        str(FFPROBE_PATH),
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=codec_type",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        return result.stdout.strip() == "audio"
    except Exception:
        return False


def extract_audio(
    file_path: str,
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> str:
    """
    Extract audio from a video file and save it as an MP3.

    Args:
        file_path: Path to the source video file
        progress_callback: Optional callback(progress: float, description: str)

    Returns:
        Absolute path to the extracted MP3 file

    Raises:
        RuntimeError: If the file has no audio stream, or if FFmpeg fails
    """
    input_name = Path(file_path).stem
    output_path = TEMP_DIR / f"{input_name}.mp3"

    if not has_audio_stream(file_path):
        log_error("AUDIO", "Video file has no audio stream", input=Path(file_path).name)
        raise RuntimeError("Video file has no audio stream. Cannot extract audio.")

    try:
        duration_seconds = get_video_duration(file_path)
    except RuntimeError:
        duration_seconds = 0

    if progress_callback:
        progress_callback(0, "Extracting audio...")

    cmd = [
        str(FFMPEG_PATH),
        "-y",
        "-i", file_path,
        "-vn",                  # Drop the video stream
        "-acodec", "libmp3lame",
        "-q:a", "2",            # VBR quality: 0 (best) to 9 (worst); 2 ~ 192 kbps
        "-progress", "pipe:1",
        "-loglevel", "error",
        str(output_path)
    ]

    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )

        for line in process.stdout:
            if "out_time_us=" in line and duration_seconds > 0:
                match = re.search(r'out_time_us=(\d+)', line)
                if match and progress_callback:
                    current_us = int(match.group(1))
                    current_seconds = current_us / 1_000_000
                    progress = min(current_seconds / duration_seconds, 0.99)
                    progress_callback(progress, "Extracting audio...")

        process.wait()

        if process.returncode != 0:
            stderr = process.stderr.read()
            raise RuntimeError(f"FFmpeg audio extraction failed: {stderr}")

        if progress_callback:
            progress_callback(1.0, "Audio extraction complete")

        output_size_mb = get_file_size_mb(str(output_path))
        log_action(
            "AUDIO",
            input=Path(file_path).name,
            output=f"{input_name}.mp3",
            duration=format_duration(duration_seconds),
            output_size=format_size_mb(output_size_mb)
        )

        return str(output_path)

    except Exception as e:
        log_error("AUDIO", str(e), input=Path(file_path).name)
        raise RuntimeError(f"Audio extraction failed: {e}")
