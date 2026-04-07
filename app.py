"""
vidprep - Main Gradio Application

A self-serve web application for preprocessing video files before sending
them to AI tools. Reduces token consumption and bypasses file size limits
through intelligent chunking, compression, audio extraction, and transcription.

Production note: The production version of this application includes
session-based user tracking for telemetry and usage logging. That logic
has been replaced here with a simple session hash fallback to keep the
reference implementation clean and self-contained.
"""
import gradio as gr
from pathlib import Path
from typing import List, Optional, Tuple

# Import config first to set up environment variables
import config
from config import (
    TEMP_DIR, SERVER_HOST, SERVER_PORT, MAX_UPLOAD_SIZE_MB,
    DEFAULT_WHISPER_MODEL
)
from utils.logger import setup_logger, log_action, set_user_id
from utils.ffmpeg_utils import (
    get_file_size_mb, format_size_mb, get_video_duration, format_duration,
    check_ffmpeg_available, get_video_resolution
)
from processing.video_splitter import split_video
from processing.video_compressor import compress_video, get_available_resolutions
from processing.audio_extractor import extract_audio
from processing.transcriber import transcribe_streaming, save_vtt_content, save_txt_content
from processing.file_manager import (
    create_zip, cleanup_files_delayed, cleanup_directory_delayed
)

# Initialize logger
setup_logger()


def get_user_id_from_request(request: gr.Request) -> str:
    """
    Extract a session identifier from the Gradio request.

    Falls back to the Gradio session hash when no persistent identifier
    is available. In the production version this reads from a persistent
    browser cookie so that returning users share a consistent ID across
    sessions for telemetry purposes.

    Args:
        request: Gradio request object

    Returns:
        User ID string (session hash or 'unknown')
    """
    # Production version: reads from a persistent browser cookie.
    # Reference implementation: falls back to session hash only.
    if request is None:
        return "unknown"

    if hasattr(request, 'session_hash') and request.session_hash:
        return request.session_hash[:12]

    return "unknown"


def on_file_upload(file, request: gr.Request) -> Tuple[str, str]:
    """
    Handle file upload and return file metadata as display text.

    Args:
        file: Uploaded file object from Gradio
        request: Gradio request object

    Returns:
        Tuple of (file_path, info_markdown_text)
    """
    set_user_id(get_user_id_from_request(request))

    if file is None:
        return None, "No file uploaded"

    file_path = file.name if hasattr(file, 'name') else str(file)
    file_name = Path(file_path).name
    file_size_mb = get_file_size_mb(file_path)

    try:
        duration = get_video_duration(file_path)
        duration_str = format_duration(duration)
    except Exception:
        duration_str = "Unknown"

    try:
        width, height = get_video_resolution(file_path)
        resolution_str = f"{width}x{height}"
    except Exception:
        resolution_str = "Unknown"

    resolutions = get_available_resolutions(file_path)
    if resolutions:
        resolution_info = f"Compression available: {', '.join(resolutions)}"
    else:
        resolution_info = "Compression not available (video is 480p or lower)"

    info_text = (
        f"**{file_name}**\n"
        f"- Size: {format_size_mb(file_size_mb)}\n"
        f"- Duration: {duration_str}\n"
        f"- Resolution: {resolution_str}\n"
        f"- {resolution_info}"
    )

    log_action("UPLOAD", filename=file_name, size=format_size_mb(file_size_mb))

    return file_path, info_text


def update_split_resolution_choices(file):
    """Update resolution dropdown for the Split tab based on the uploaded file."""
    if file is None:
        return gr.update(choices=["Original"], value="Original", interactive=True)

    file_path = file.name if hasattr(file, 'name') else str(file)
    resolutions = get_available_resolutions(file_path, include_original=True)

    if resolutions:
        return gr.update(choices=resolutions, value=resolutions[0], interactive=True)
    else:
        return gr.update(choices=["Original"], value="Original", interactive=True)


def update_compress_resolution_choices(file):
    """Update resolution dropdown for the Compress tab based on the uploaded file."""
    if file is None:
        return gr.update(choices=[], value=None, interactive=False)

    file_path = file.name if hasattr(file, 'name') else str(file)
    resolutions = get_available_resolutions(file_path, include_original=False)

    if resolutions:
        return gr.update(choices=resolutions, value=resolutions[0], interactive=True)
    else:
        return gr.update(choices=[], value=None, interactive=False)


def split_video_handler(
    file,
    chunk_size_mb: int,
    compress_resolution: str,
    request: gr.Request,
    progress=gr.Progress()
) -> Tuple[List[str], Optional[str]]:
    """
    Handle video splitting with optional pre-compression.

    Compresses the video first if a resolution is selected, then splits
    the (potentially compressed) result into chunks. The intermediate
    compressed file is cleaned up automatically.

    Args:
        file: Uploaded file object
        chunk_size_mb: Target size per chunk in MB
        compress_resolution: Resolution to compress to before splitting,
                             or "Original" to skip compression
        request: Gradio request object
        progress: Gradio progress tracker

    Returns:
        Tuple of (list of chunk file paths, zip archive path)
    """
    set_user_id(get_user_id_from_request(request))

    if file is None:
        gr.Warning("Please upload a video file first")
        return [], None

    file_path = file.name if hasattr(file, 'name') else str(file)

    def progress_callback(value, desc):
        progress(value, desc=desc)

    try:
        compress_res = None
        if compress_resolution and not compress_resolution.startswith("Original"):
            compress_res = compress_resolution

        chunk_files = split_video(
            file_path,
            chunk_size_mb,
            progress_callback,
            compress_resolution=compress_res
        )

        base_name = Path(file_path).stem
        zip_path = create_zip(chunk_files, f"{base_name}-chunks")

        all_files = chunk_files + [zip_path]
        cleanup_files_delayed(all_files, delay_seconds=15.0)

        chunks_dir = str(TEMP_DIR / base_name)
        cleanup_directory_delayed(chunks_dir, delay_seconds=15.0)

        return chunk_files, zip_path
    except Exception as e:
        gr.Warning(f"Error splitting video: {e}")
        return [], None


def compress_video_handler(
    file,
    resolution: str,
    request: gr.Request,
    progress=gr.Progress()
) -> Optional[str]:
    """
    Handle video compression to a lower resolution.

    Args:
        file: Uploaded file object
        resolution: Target resolution label ("1080p", "720p", or "480p")
        request: Gradio request object
        progress: Gradio progress tracker

    Returns:
        Path to the compressed video file, or None on failure
    """
    set_user_id(get_user_id_from_request(request))

    if file is None:
        gr.Warning("Please upload a video file first")
        return None

    if not resolution:
        gr.Warning("Please select a target resolution")
        return None

    file_path = file.name if hasattr(file, 'name') else str(file)

    def progress_callback(value, desc):
        progress(value, desc=desc)

    try:
        output_path = compress_video(file_path, resolution, progress_callback)
        cleanup_files_delayed([output_path], delay_seconds=5.0)
        return output_path
    except Exception as e:
        gr.Warning(f"Error compressing video: {e}")
        return None


def extract_audio_handler(
    file,
    request: gr.Request,
    progress=gr.Progress()
) -> Optional[str]:
    """
    Handle audio extraction from video to MP3.

    Args:
        file: Uploaded file object
        request: Gradio request object
        progress: Gradio progress tracker

    Returns:
        Path to the extracted MP3 file, or None on failure
    """
    set_user_id(get_user_id_from_request(request))

    if file is None:
        gr.Warning("Please upload a video file first")
        return None

    file_path = file.name if hasattr(file, 'name') else str(file)

    def progress_callback(value, desc):
        progress(value, desc=desc)

    try:
        output_path = extract_audio(file_path, progress_callback)
        cleanup_files_delayed([output_path], delay_seconds=5.0)
        return output_path
    except Exception as e:
        gr.Warning(f"Error extracting audio: {e}")
        return None


def transcribe_handler(file, request: gr.Request):
    """
    Handle transcription with streaming word-by-word output.

    Uses a generator to yield partial results as transcription progresses,
    producing a typewriter effect in the UI. VTT and plain text files are
    saved and offered for download after the full transcript is complete.

    Args:
        file: Uploaded file object
        request: Gradio request object

    Yields:
        Tuple of (accumulated_plain_text, vtt_file_path, txt_file_path)
    """
    set_user_id(get_user_id_from_request(request))

    if file is None:
        gr.Warning("Please upload a video file first")
        yield "", None, None
        return

    file_path = file.name if hasattr(file, 'name') else str(file)
    base_name = Path(file_path).stem

    try:
        vtt_content = ""
        plain_text = ""
        metadata = {}

        for text, vtt, meta in transcribe_streaming(file_path):
            vtt_content = vtt
            plain_text = text
            if meta:
                metadata = meta
            yield plain_text, None, None

        if metadata:
            set_user_id(get_user_id_from_request(request))
            log_action("TRANSCRIBE", **metadata)

        if vtt_content:
            vtt_path = save_vtt_content(vtt_content, base_name)
            txt_path = save_txt_content(plain_text, base_name)
            cleanup_files_delayed([vtt_path, txt_path], delay_seconds=15.0)
            yield plain_text, vtt_path, txt_path

    except Exception as e:
        gr.Warning(f"Error transcribing: {e}")
        yield f"Error: {e}", None, None


def create_ui():
    """
    Build and return the Gradio Blocks UI.

    The UI is organized into a shared file upload widget at the top and
    four processing tabs below. Resolution dropdowns are dynamically
    updated on upload to reflect what options are available for the
    specific file.
    """
    with gr.Blocks(
        title="vidprep - Video Preprocessor",
        analytics_enabled=False,
    ) as demo:

        gr.Markdown("# vidprep - AI Video Preprocessor")
        gr.Markdown(
            "A self-serve preprocessing pipeline that reduces token consumption "
            "by intelligently chunking, compressing, extracting audio, and "
            "transcribing video files before sending them to AI tools."
        )

        with gr.Accordion("Why use this tool?", open=False):
            gr.Markdown("""
Large video files often exceed AI tool upload size limits. This pipeline
offers four strategies, ordered from most to least information-preserving:

- **Transcripts** (VTT/TXT) - Text-based content; smallest possible size
- **Audio files** (MP3) - Preserves tone and pacing; AI can analyze directly
- **Compressed videos** (720p/480p) - Reduced file size; visual content intact
- **Split videos** - Chunks of a fixed size; last resort for very large files

**The 4 operations:**

1. **Split Video** - Break large files into uploadable chunks
2. **Compress Video** - Reduce resolution to 1080p, 720p, or 480p
3. **Extract Audio** - Save audio track as MP3
4. **Transcribe** - Generate text transcript with timestamps (VTT and TXT)
            """)

        with gr.Row():
            file_input = gr.File(
                label=f"Upload Video (Max {MAX_UPLOAD_SIZE_MB}MB)",
                file_types=[".mp4", ".mkv", ".avi", ".mov", ".webm"],
                file_count="single"
            )

        file_info = gr.Markdown("No file uploaded")
        file_path_state = gr.State(None)

        file_input.change(
            fn=on_file_upload,
            inputs=[file_input],
            outputs=[file_path_state, file_info]
        )

        with gr.Tabs():

            with gr.Tab("Split Video"):
                gr.Markdown("Split video into chunks of a specified size. Optionally compress before splitting.")

                with gr.Row():
                    chunk_size = gr.Slider(
                        minimum=10,
                        maximum=500,
                        value=30,
                        step=10,
                        label="Chunk Size (MB)"
                    )
                    split_resolution = gr.Dropdown(
                        choices=["Original"],
                        value="Original",
                        label="Resolution (optional compression)",
                        interactive=True
                    )

                file_input.change(
                    fn=update_split_resolution_choices,
                    inputs=[file_input],
                    outputs=[split_resolution]
                )

                split_btn = gr.Button("Split Video", variant="primary")

                with gr.Row():
                    chunk_files_output = gr.File(
                        label="Individual Chunks",
                        file_count="multiple",
                        interactive=False
                    )
                    zip_output = gr.File(
                        label="Download All (ZIP)",
                        interactive=False
                    )

                split_btn.click(
                    fn=split_video_handler,
                    inputs=[file_input, chunk_size, split_resolution],
                    outputs=[chunk_files_output, zip_output]
                )

            with gr.Tab("Compress Video"):
                gr.Markdown("Compress video to a lower resolution. Available for videos larger than 480p.")

                resolution_dropdown = gr.Dropdown(
                    choices=[],
                    label="Target Resolution",
                    interactive=False
                )

                file_input.change(
                    fn=update_compress_resolution_choices,
                    inputs=[file_input],
                    outputs=[resolution_dropdown]
                )

                compress_btn = gr.Button("Compress Video", variant="primary")

                compressed_output = gr.File(
                    label="Compressed Video",
                    interactive=False
                )

                compress_btn.click(
                    fn=compress_video_handler,
                    inputs=[file_input, resolution_dropdown],
                    outputs=[compressed_output]
                )

            with gr.Tab("Extract Audio"):
                gr.Markdown("Extract audio track as MP3 file.")

                extract_btn = gr.Button("Extract Audio", variant="primary")

                audio_output = gr.File(
                    label="Audio File (MP3)",
                    interactive=False
                )

                extract_btn.click(
                    fn=extract_audio_handler,
                    inputs=[file_input],
                    outputs=[audio_output]
                )

            with gr.Tab("Transcribe"):
                transcribe_btn = gr.Button("Start Transcription", variant="primary")

                with gr.Row():
                    transcript_output = gr.Textbox(
                        label="Transcript",
                        lines=15,
                        max_lines=15,
                        interactive=False,
                        elem_id="transcript_box",
                        autoscroll=True,
                    )

                with gr.Row():
                    vtt_output = gr.File(
                        label="Download Transcript (VTT)",
                        interactive=False
                    )
                    txt_output = gr.File(
                        label="Download Transcript (TXT)",
                        interactive=False
                    )

                transcribe_btn.click(
                    fn=transcribe_handler,
                    inputs=[file_input],
                    outputs=[transcript_output, vtt_output, txt_output]
                )

    return demo


def main():
    """
    Entry point: verify FFmpeg availability then launch the Gradio server.

    The auto-scroll JavaScript targets the transcript textarea by element ID
    and only scrolls when new content is added, avoiding unwanted jumps when
    the user is reading a completed transcript.
    """
    if not check_ffmpeg_available():
        print("WARNING: FFmpeg/FFprobe not found. Video processing features may not work.")
        print(f"Expected locations: {config.FFMPEG_PATH}, {config.FFPROBE_PATH}")

    # Auto-scroll transcript textarea only when new content is being added
    autoscroll_js = """
    let lastScrollHeight = 0;
    setInterval(() => {
        const textarea = document.querySelector('#transcript_box textarea');
        if (textarea) {
            const currentScrollHeight = textarea.scrollHeight;
            if (currentScrollHeight !== lastScrollHeight) {
                textarea.scrollTop = currentScrollHeight;
                lastScrollHeight = currentScrollHeight;
            }
        }
    }, 200);
    """

    custom_css = """
    footer {display: none !important;}
    .dark {color-scheme: dark;}
    """

    demo = create_ui()
    demo.queue()
    demo.launch(
        server_name=SERVER_HOST,
        server_port=SERVER_PORT,
        max_file_size=f"{MAX_UPLOAD_SIZE_MB}mb",
        share=False,
        inbrowser=False,
        enable_monitoring=False,
        quiet=True,
        debug=True,
        js=autoscroll_js,
        theme=gr.themes.Soft(primary_hue="slate"),
        css=custom_css,
    )


if __name__ == "__main__":
    main()
