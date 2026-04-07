# Contributing to vidprep

Thank you for your interest in contributing. This document describes how to set up a development environment and submit changes.

## Setting up

```bash
git clone https://github.com/your-username/vidprep.git
cd vidprep

uv venv
uv pip install -r requirements.txt
```

Place `ffmpeg.exe` and `ffprobe.exe` in `ffmpeg_bin/` (see README Installation for details).

Run the app to verify the setup:

```bash
python app.py
```

## Project structure

```
app.py                  Main Gradio application and UI
config.py               Paths, presets, constants
processing/             One module per operation
    video_splitter.py   Bitrate-based chunking
    video_compressor.py Resolution downscaling
    audio_extractor.py  MP3 extraction
    transcriber.py      faster-whisper STT
    file_manager.py     ZIP creation, delayed cleanup
utils/
    ffmpeg_utils.py     ffprobe wrappers, formatting
    logger.py           Structured logging, ContextVar
docs/adr/               Architecture Decision Records
notebooks/              Standalone demos using synthetic data
```

## Making changes

- One change per pull request. Keep PRs small and focused.
- If you are adding a new processing operation, follow the existing module pattern: accept `file_path: str` and an optional `progress_callback`, return an output file path, log the action with `log_action()`.
- If you are changing a design decision that an ADR covers, update or add an ADR in `docs/adr/`.
- Test your changes against a real video file before submitting.

## Submitting a pull request

1. Fork the repository and create a branch from `main`.
2. Make your changes.
3. Describe what you changed and why in the PR description.
4. Reference any related issues with `Fixes #123` or `Related to #123`.

## Reporting issues

Use the GitHub Issue templates:
- **Bug report** for unexpected behaviour
- **Feature request** for new capabilities or improvements
