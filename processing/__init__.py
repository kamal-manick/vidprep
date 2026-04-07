"""
processing package

Contains one module per video processing operation:
    video_splitter   - Bitrate-based chunking via FFmpeg stream copy
    video_compressor - Resolution downscaling via libx264
    audio_extractor  - MP3 audio extraction via libmp3lame
    transcriber      - Speech-to-text via faster-whisper (streaming)
    file_manager     - ZIP creation and delayed temp file cleanup
"""
