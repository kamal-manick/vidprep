"""
video_splitter.py

Splits a video file into size-bounded chunks using FFmpeg stream copy.

Design intent:
    Chunk boundaries are computed from the file's average bitrate rather than
    a fixed time interval. This produces chunks that stay close to the target
    size regardless of video resolution or encoding settings. A configurable
    safety margin (default 0.85) accounts for VBR bitrate peaks that would
    otherwise cause the last chunk in a high-motion segment to exceed the
    target. See ADR-001 (chunking algorithm) in docs/adr/.

    Stream copy (-c copy) avoids re-encoding, making splitting very fast --
    a 1GB file is split in seconds. The trade-off is that chunk boundaries
    may not align exactly with I-frames, which can cause a brief visual
    artifact at the start of each chunk.

    Optionally compresses the video before splitting (compress-then-split),
    which is the most effective way to reduce total output size when both
    operations are needed.
"""
import subprocess
import os
import math
from pathlib import Path
from typing import List, Tuple, Callable, Optional

from config import FFMPEG_PATH, TEMP_DIR, CHUNK_SIZE_SAFETY_MARGIN
from utils.logger import log_action, log_error
from utils.ffmpeg_utils import get_video_duration, get_file_size_mb, format_size_mb


def calculate_chunk_times(
    file_path: str,
    target_chunk_mb: int
) -> List[Tuple[float, float]]:
    """
    Calculate time segments that will produce chunks close to the target size.

    Uses the file's average bitrate to estimate the time duration corresponding
    to the target byte count, then applies a safety margin to stay under budget
    for variable bitrate content.

    Args:
        file_path: Path to the video file
        target_chunk_mb: Target size for each chunk in MB

    Returns:
        List of (start_time_seconds, duration_seconds) tuples
    """
    file_size_bytes = os.path.getsize(file_path)
    duration_seconds = get_video_duration(file_path)

    if duration_seconds <= 0:
        raise ValueError("Video has zero or negative duration")

    # Average bitrate in bytes per second
    bitrate_bytes_per_sec = file_size_bytes / duration_seconds

    # Apply safety margin to stay under the target for VBR content
    effective_target_mb = target_chunk_mb * CHUNK_SIZE_SAFETY_MARGIN
    target_bytes = effective_target_mb * 1024 * 1024
    chunk_duration = target_bytes / bitrate_bytes_per_sec

    num_chunks = math.ceil(duration_seconds / chunk_duration)

    chunks = []
    for i in range(num_chunks):
        start = i * chunk_duration
        duration = min(chunk_duration, duration_seconds - start)
        if duration > 0:
            chunks.append((start, duration))

    return chunks


def create_chunk(
    input_path: str,
    start_time: float,
    duration: float,
    chunk_number: int,
    output_dir: Path
) -> str:
    """
    Extract a single video chunk using FFmpeg stream copy.

    Uses input-side seeking (-ss before -i) for fast seeking to the start
    point. The -avoid_negative_ts flag handles timestamp discontinuities
    that occur when seeking into the middle of a stream.

    Args:
        input_path: Path to the source video file
        start_time: Start time in seconds
        duration: Duration of this chunk in seconds
        chunk_number: 1-based chunk number (used in output filename)
        output_dir: Directory where the chunk file will be written

    Returns:
        Absolute path to the created chunk file

    Raises:
        RuntimeError: If FFmpeg exits with a non-zero return code
    """
    input_name = Path(input_path).stem
    output_path = output_dir / f"{input_name}-{chunk_number:03d}.mp4"

    cmd = [
        str(FFMPEG_PATH),
        "-y",
        "-ss", str(start_time),   # Input-side seek: fast, but may not be frame-accurate
        "-i", input_path,
        "-t", str(duration),
        "-c", "copy",             # Stream copy: no re-encoding, very fast
        "-avoid_negative_ts", "1",
        "-loglevel", "error",
        str(output_path)
    ]

    try:
        subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        return str(output_path)
    except subprocess.CalledProcessError as e:
        error_msg = e.stderr.decode() if e.stderr else str(e)
        raise RuntimeError(f"FFmpeg failed to create chunk {chunk_number}: {error_msg}")


def split_video(
    file_path: str,
    chunk_mb: int,
    progress_callback: Optional[Callable[[float, str], None]] = None,
    compress_resolution: Optional[str] = None
) -> List[str]:
    """
    Split a video into approximately equal-sized chunks.

    If compress_resolution is provided, the video is compressed first and
    the compressed intermediate is used as the input for splitting. The
    intermediate file is deleted after splitting completes. This is the
    recommended workflow when both operations are needed, as compression
    before splitting maximises the size reduction.

    Progress is reported in two phases when compression is requested:
        0.0 - 0.3: compression phase
        0.3 - 1.0: splitting phase

    Args:
        file_path: Path to the source video file
        chunk_mb: Target chunk size in MB
        progress_callback: Optional callback(progress: float, description: str)
        compress_resolution: Resolution label to compress to before splitting
                             (e.g. "720p", "480p"), or None for no compression

    Returns:
        List of absolute paths to the created chunk files, in order
    """
    from processing.video_compressor import compress_video

    working_file = file_path
    compressed_file = None

    if compress_resolution and not compress_resolution.startswith("Original"):
        if progress_callback:
            progress_callback(0, f"Compressing to {compress_resolution}...")

        def compress_progress(value: float, desc: str) -> None:
            if progress_callback:
                progress_callback(value * 0.3, desc)

        compressed_file = compress_video(file_path, compress_resolution, compress_progress)
        working_file = compressed_file

        if progress_callback:
            progress_callback(0.3, "Compression complete, starting split...")

    input_name = Path(file_path).stem
    input_size_mb = get_file_size_mb(working_file)

    output_dir = TEMP_DIR / input_name
    output_dir.mkdir(parents=True, exist_ok=True)

    chunks = calculate_chunk_times(working_file, chunk_mb)
    total_chunks = len(chunks)

    if progress_callback:
        base_progress = 0.3 if compressed_file else 0
        progress_callback(base_progress, f"Splitting into {total_chunks} chunks...")

    output_files = []

    for i, (start, duration) in enumerate(chunks):
        chunk_num = i + 1

        if progress_callback:
            base = 0.3 if compressed_file else 0
            remaining = 1.0 - base
            progress = base + (chunk_num / total_chunks) * remaining
            progress_callback(progress, f"Creating chunk {chunk_num}/{total_chunks}")

        try:
            output_path = create_chunk(working_file, start, duration, chunk_num, output_dir)
            output_files.append(output_path)
        except RuntimeError as e:
            log_error("SPLIT", str(e), input=input_name, chunk=chunk_num)
            raise

    # Delete the intermediate compressed file -- it is no longer needed
    if compressed_file and compressed_file != file_path:
        try:
            Path(compressed_file).unlink(missing_ok=True)
        except Exception:
            pass

    log_action(
        "SPLIT",
        input=Path(file_path).name,
        input_size=format_size_mb(input_size_mb),
        chunks=total_chunks,
        chunk_size=f"{chunk_mb}MB",
        compressed=compress_resolution if compress_resolution and not compress_resolution.startswith("Original") else "no"
    )

    return output_files
