"""
transcriber.py

Speech-to-text transcription using faster-whisper with streaming output.

Design intent:
    The module exposes transcribe_streaming(), a generator that yields partial
    results word by word as the model processes each segment. This drives a
    typewriter effect in the Gradio UI without blocking the entire transcript
    until the model finishes. See ADR-003 for the model selection rationale.

    The Whisper model is loaded lazily on first use and cached for the lifetime
    of the process. Loading takes 3 to 5 seconds; subsequent calls are instant.
    The cache is a simple module-level global, which is safe here because
    faster-whisper's WhisperModel is thread-safe for concurrent inference calls.

    Two output formats are produced simultaneously:
    - VTT (WebVTT): Segment-level timestamps, suitable for subtitle playback
      or for telling an AI tool exactly where in the recording something was said
    - Plain text: Word-level tokens with paragraph detection based on pause
      duration between segments (> 1.5s pause after a sentence boundary
      inserts a double newline)

    The model is stored in models/hf_cache/ rather than the HuggingFace default
    cache location. See ADR-004 for the rationale and trade-offs.
"""
from pathlib import Path
from typing import Generator, Tuple
import time

from config import DEFAULT_WHISPER_MODEL, TEMP_DIR, HF_CACHE_DIR
from utils.logger import log_action, log_error


# Module-level model cache -- populated on first call to get_model()
_model_cache = None


def get_model():
    """
    Return a cached WhisperModel instance, loading it on first call.

    The model is loaded with CPU inference and int8 quantization for
    compatibility with machines that have no GPU. Loading is deferred
    to first use so application startup is not delayed by model loading.

    Returns:
        faster_whisper.WhisperModel instance
    """
    global _model_cache

    if _model_cache is None:
        from faster_whisper import WhisperModel

        _model_cache = WhisperModel(
            DEFAULT_WHISPER_MODEL,
            device="cpu",
            compute_type="int8",
            download_root=str(HF_CACHE_DIR)  # See ADR-004
        )

    return _model_cache


def format_vtt_time(seconds: float) -> str:
    """
    Format a duration in seconds as a WebVTT timestamp string.

    Args:
        seconds: Duration in seconds (may have fractional part)

    Returns:
        String in the format "HH:MM:SS.mmm", e.g. "00:01:23.456"
    """
    hours   = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs    = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}"


def transcribe_streaming(
    file_path: str
) -> Generator[Tuple[str, str, dict], None, None]:
    """
    Transcribe an audio or video file, yielding partial results word by word.

    Yields tuples of (plain_text, vtt_content, metadata):
    - plain_text: Accumulated transcript text so far
    - vtt_content: Accumulated VTT content so far (complete, valid VTT at each yield)
    - metadata: Empty dict during streaming; populated with final stats on last yield

    Paragraph detection heuristic:
        If the gap between two segments is > 1.5 seconds AND the previous
        segment ended with a sentence-ending character, a double newline is
        inserted. Otherwise words are joined with a space.

    Args:
        file_path: Path to a video or audio file supported by FFmpeg

    Yields:
        Tuple of (accumulated_plain_text, accumulated_vtt_content, metadata_dict)

    Raises:
        Any exception from faster-whisper is re-raised after logging
    """
    input_name = Path(file_path).name

    try:
        model = get_model()

        segments, info = model.transcribe(file_path, word_timestamps=True)

        full_text    = ""
        vtt_content  = "WEBVTT\n\n"
        last_end     = 0.0
        segment_count = 0

        for segment in segments:
            segment_count += 1
            pause = segment.start - last_end if last_end > 0 else 0

            # Insert a paragraph break for long silences after sentence boundaries
            if pause > 1.5 and full_text.strip().endswith("."):
                separator = "\n\n"
            else:
                separator = " "

            segment_text = segment.text.strip()

            vtt_content += f"{segment_count}\n"
            vtt_content += f"{format_vtt_time(segment.start)} --> {format_vtt_time(segment.end)}\n"
            vtt_content += f"{segment_text}\n\n"

            if hasattr(segment, 'words') and segment.words:
                is_first_word = True
                for word in segment.words:
                    word_text = word.word.strip()
                    if not word_text:
                        continue

                    if full_text and is_first_word:
                        full_text += separator
                        is_first_word = False

                    if full_text and not full_text.endswith(('\n', ' ')):
                        full_text += " "
                    full_text += word_text

                    yield full_text.strip(), vtt_content, {}

                    # Short delay to produce a visible typewriter effect in the UI.
                    # Remove or reduce if latency is more important than the effect.
                    time.sleep(0.02)
            else:
                # Fallback for segments without word-level timestamps
                if full_text:
                    full_text += separator + segment_text
                else:
                    full_text = segment_text
                yield full_text.strip(), vtt_content, {}

            last_end = segment.end

        metadata = {
            "input":    input_name,
            "model":    DEFAULT_WHISPER_MODEL,
            "segments": segment_count,
            "language": info.language if hasattr(info, 'language') else "unknown"
        }
        yield full_text.strip(), vtt_content, metadata

    except Exception as e:
        log_error("TRANSCRIBE", str(e), input=input_name, model=DEFAULT_WHISPER_MODEL)
        raise


def save_vtt_content(vtt_content: str, base_name: str) -> str:
    """
    Write VTT content to a file in the temp directory.

    Args:
        vtt_content: Complete WebVTT string (including "WEBVTT" header)
        base_name: Filename stem (without extension)

    Returns:
        Absolute path to the written .vtt file
    """
    output_path = TEMP_DIR / f"{base_name}.vtt"
    output_path.write_text(vtt_content, encoding="utf-8")
    return str(output_path)


def save_txt_content(plain_text: str, base_name: str) -> str:
    """
    Write plain text transcript to a file in the temp directory.

    Args:
        plain_text: Full transcript text with paragraph breaks
        base_name: Filename stem (without extension)

    Returns:
        Absolute path to the written .txt file
    """
    output_path = TEMP_DIR / f"{base_name}.txt"
    output_path.write_text(plain_text, encoding="utf-8")
    return str(output_path)
