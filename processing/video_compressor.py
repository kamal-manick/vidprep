"""
video_compressor.py

Reduces video resolution using FFmpeg's libx264 encoder.

Design intent:
    Compression targets are defined as named presets (1080p, 720p, 480p) in
    config.py. The UI dynamically filters the available options to only show
    resolutions lower than the source video, preventing pointless upscaling.

    The FFmpeg filter chain preserves aspect ratio and pads to exact dimensions:

        scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2

    force_original_aspect_ratio=decrease scales the video to fit within the
    target bounding box. The pad filter then adds letterboxing or pillarboxing
    to reach the exact target dimensions. This ensures the output is always a
    standard resolution, which matters for compatibility with downstream tools.

    Progress is tracked by reading out_time_us from FFmpeg's -progress pipe:1
    output rather than parsing stderr, which is more reliable across FFmpeg
    versions.

    Encoding settings: libx264, CRF 23 (default quality), medium preset,
    AAC audio at 128k. These are conservative defaults that produce good
    quality at reasonable file sizes without long encode times.
"""
import subprocess
import os
import re
from pathlib import Path
from typing import Optional, Callable, Tuple, List

from config import FFMPEG_PATH, TEMP_DIR, COMPRESSION_PRESETS, MIN_HEIGHT_FOR_COMPRESSION
from utils.logger import log_action, log_error
from utils.ffmpeg_utils import (
    get_video_resolution, get_video_duration, get_file_size_mb, format_size_mb
)


def get_current_resolution_label(width: int, height: int) -> str:
    """
    Return a human-readable label for the given resolution dimensions.

    Args:
        width: Video width in pixels
        height: Video height in pixels

    Returns:
        Label such as "1080p", "720p", "4K", or "864p" for non-standard heights
    """
    labels = {2160: "4K", 1440: "1440p", 1080: "1080p", 720: "720p", 480: "480p"}
    return labels.get(height, f"{height}p")


def is_compression_available(file_path: str) -> Tuple[bool, int, int]:
    """
    Check whether at least one compression preset is lower than the source resolution.

    Args:
        file_path: Path to the video file

    Returns:
        Tuple of (is_available, width, height)
    """
    try:
        width, height = get_video_resolution(file_path)
        return height > MIN_HEIGHT_FOR_COMPRESSION, width, height
    except RuntimeError:
        return False, 0, 0


def get_available_resolutions(file_path: str, include_original: bool = False) -> List[str]:
    """
    Return the compression presets that are lower than the source resolution.

    Args:
        file_path: Path to the video file
        include_original: If True, prepend an "Original (Xp)" entry to the list

    Returns:
        List of resolution label strings, e.g. ["Original (1080p)", "720p", "480p"]
    """
    try:
        width, height = get_video_resolution(file_path)
    except RuntimeError:
        return ["Original"] if include_original else []

    resolutions = []

    if include_original:
        resolutions.append(f"Original ({get_current_resolution_label(width, height)})")

    for res_name, preset in COMPRESSION_PRESETS.items():
        if height > preset["height"]:
            resolutions.append(res_name)

    return resolutions


def compress_video(
    file_path: str,
    target_resolution: str,
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> str:
    """
    Compress a video to the specified resolution preset.

    Args:
        file_path: Path to the source video file
        target_resolution: Preset name ("1080p", "720p", or "480p"),
                           or a string starting with "Original" to skip compression
        progress_callback: Optional callback(progress: float, description: str)

    Returns:
        Path to the compressed output file, or the original file_path if
        target_resolution starts with "Original"

    Raises:
        ValueError: If target_resolution is not a known preset key
        RuntimeError: If FFmpeg exits with a non-zero return code
    """
    if target_resolution.startswith("Original"):
        return file_path

    if target_resolution not in COMPRESSION_PRESETS:
        raise ValueError(
            f"Invalid resolution: {target_resolution}. "
            f"Choose from: {list(COMPRESSION_PRESETS.keys())}"
        )

    preset = COMPRESSION_PRESETS[target_resolution]
    target_width  = preset["width"]
    target_height = preset["height"]

    input_name   = Path(file_path).stem
    input_size_mb = get_file_size_mb(file_path)
    output_path  = TEMP_DIR / f"{input_name}_{target_resolution}.mp4"

    try:
        duration_seconds = get_video_duration(file_path)
        duration_us = int(duration_seconds * 1_000_000)
    except RuntimeError:
        duration_us = None

    if progress_callback:
        progress_callback(0, f"Compressing to {target_resolution}...")

    # Preserve aspect ratio and pad to exact target dimensions
    scale_filter = (
        f"scale={target_width}:{target_height}:"
        f"force_original_aspect_ratio=decrease,"
        f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2"
    )

    cmd = [
        str(FFMPEG_PATH),
        "-y",
        "-i", file_path,
        "-vf", scale_filter,
        "-c:v", "libx264",
        "-crf", "23",         # Quality factor: 18 (high) to 28 (low); 23 is default
        "-preset", "medium",  # Encoding speed vs compression ratio trade-off
        "-c:a", "aac",
        "-b:a", "128k",
        "-progress", "pipe:1",  # Write progress to stdout for reliable parsing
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
            if "out_time_us=" in line and duration_us:
                match = re.search(r'out_time_us=(\d+)', line)
                if match and progress_callback:
                    current_us = int(match.group(1))
                    progress = min(current_us / duration_us, 0.99)
                    progress_callback(progress, f"Compressing to {target_resolution}...")

        process.wait()

        if process.returncode != 0:
            stderr = process.stderr.read()
            raise RuntimeError(f"FFmpeg compression failed: {stderr}")

        if progress_callback:
            progress_callback(1.0, "Compression complete")

        output_size_mb = get_file_size_mb(str(output_path))
        log_action(
            "COMPRESS",
            input=Path(file_path).name,
            input_size=format_size_mb(input_size_mb),
            resolution=target_resolution,
            output_size=format_size_mb(output_size_mb)
        )

        return str(output_path)

    except Exception as e:
        log_error("COMPRESS", str(e), input=Path(file_path).name, resolution=target_resolution)
        raise RuntimeError(f"Compression failed: {e}")
