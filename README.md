# vidprep - AI Video Preprocessor

A self-serve Gradio pipeline that reduces AI token consumption through intelligent video chunking, transcription, extraction, and compression workflows.

## About This Repository

I built and deployed the production version of this system in an enterprise environment. This repository is a sanitized reference implementation - it reflects the real architecture, design decisions, and engineering patterns, with proprietary business logic replaced by clean stubs and generalizations.

For questions about the production implementation or design decisions, feel free to connect on LinkedIn: linkedin.com/in/kamal-manick

---

## Problem Statement

A Claude Skill was built to generate process documentation directly from training video guides: a high-value automation for teams that produce instructional recordings. The bottleneck was Claude's file upload size limit: a typical 45-minute screen recording at 1080p is 500MB to 2GB, well above what the API accepts.

The obvious workaround was dedicated video editing software. That path requires an IT security review, risk and compliance approval, separate licensing, and installation across user machines - weeks of process for what is fundamentally a file size problem.

vidprep was built as a shared common utility to eliminate that dependency entirely. It runs as a self-serve web UI with no install required for end users, and covers all four realistic strategies for making a video AI-consumable:

1. **Transcription** - speech-to-text with timestamps; smallest possible representation
2. **Audio extraction** - preserves tone and pacing; directly analyzable by most AI tools
3. **Compression** - reduces resolution to 480p while keeping visual content intact
4. **Chunking** - splits by target file size as a last resort for very large files

The tool is intentionally a common utility, not a feature hardcoded into one workflow. Any team needing to preprocess video for AI consumption can use it without understanding the underlying pipeline.

---

## Architecture Overview

```mermaid
graph TD
    A[User: Browser] -->|Upload video| B[Gradio Web UI\napp.py]
    B -->|file path + options| C{Operation\nRouter}

    C -->|Split| D[video_splitter.py]
    C -->|Compress| E[video_compressor.py]
    C -->|Extract Audio| F[audio_extractor.py]
    C -->|Transcribe| G[transcriber.py]

    D & E & F -->|subprocess| H[FFmpeg Binaries\nffmpeg_bin/]
    G -->|faster-whisper| I[Whisper Model\nmodels/hf_cache/]

    D & E & F & G -->|output files| J[file_manager.py]
    J -->|ZIP + delayed cleanup| K[temp/]
    K -->|Gradio file handoff| A

    D & E & F & G -->|structured log| L[logger.py\nlogs/app.log]
```

---

## Key Design Decisions

### 1. Gradio over a video editing software procurement
The parent use case is a Claude Skill that generates process documentation directly from training video guides. Claude's file upload size limit made large recordings impossible to send directly. The first option evaluated was procuring dedicated video editing software -- but that path requires IT security review, risk approval, separate licensing, and installation across user machines, all of which introduce weeks of delay and recurring cost.

vidprep was built as a lightweight common utility to solve the preprocessing problem without any of that overhead. Gradio was chosen as the UI framework because it ships a production-ready web server in a single Python file and supports 1GB+ uploads, progress streaming, and file downloads - all without the overhead of building a REST API and a separate frontend. It could be deployed and shared the same day it was written.

**Trade-off:** Gradio constrains UI flexibility. Custom layouts and interactions that a React frontend would handle trivially require workarounds in Gradio's component model.

### 2. Bundled FFmpeg binaries
FFmpeg is not reliably on PATH in enterprise Windows environments. Requiring a system install would mean a support burden for every new deployment. The binaries are bundled inside `ffmpeg_bin/` so the application is self-contained and zero-install.

**Trade-off:** The repo is larger, and updating FFmpeg requires a manual binary swap rather than a package manager upgrade.

### 3. faster-whisper on CPU with int8 quantization
The deployment target is a standard Windows VM with no GPU. `faster-whisper` with `compute_type="int8"` provides acceptable transcription speed on CPU without requiring CUDA or a GPU driver. The Whisper `base` model is a pragmatic choice: it is fast enough for interactive use and accurate enough for meeting recordings and screen captures.

**Trade-off:** Accuracy is lower than the `medium` or `large-v3` models. For highly accented speech or technical jargon, a larger model or a cloud STT service would be more appropriate.

### 4. Local model cache vs HuggingFace Hub default cache
The Whisper model is downloaded into `models/hf_cache/` inside the project directory rather than the default HuggingFace cache location (`~/.cache/huggingface`). This makes the model co-located with the application, which simplifies deployment packaging - the entire application can be zipped and copied to a new machine without a separate model download step.

**Trade-off:** This duplicates the model on disk if the same model is used by other projects on the same machine. The project directory is no longer a pure-code artifact - it includes binary model weights (~150MB for the base model). HuggingFace's cache deduplication and update management do not apply.

### 5. Delayed background cleanup with contextvars
Gradio needs a brief window after a handler returns to copy output files to its internal serving directory before those files are deleted. A background thread with a configurable delay (5 to 15 seconds depending on operation) handles cleanup after Gradio has taken ownership. `contextvars.copy_context()` is used so the background thread inherits the request's user ID for correct log attribution.

**Trade-off:** There is a race condition window. If Gradio takes longer than the delay to copy a file, the download link breaks. The delay values were tuned empirically on Windows; Linux deployments may need adjustment.

---

## Component Breakdown

| Component | File | Responsibility |
|---|---|---|
| Web UI | `app.py` | Gradio Blocks layout, request routing, progress callbacks |
| Configuration | `config.py` | Paths, presets, environment variables |
| Video splitter | `processing/video_splitter.py` | Bitrate-based chunk calculation, FFmpeg stream copy |
| Video compressor | `processing/video_compressor.py` | Resolution scaling, libx264 encoding, progress parsing |
| Audio extractor | `processing/audio_extractor.py` | MP3 extraction, libmp3lame, progress parsing |
| Transcriber | `processing/transcriber.py` | faster-whisper STT, VTT formatting, streaming generator |
| File manager | `processing/file_manager.py` | ZIP creation, delayed cleanup, background threads |
| FFmpeg utilities | `utils/ffmpeg_utils.py` | ffprobe wrappers, metadata parsing, formatting helpers |
| Logger | `utils/logger.py` | Structured file logging, ContextVar user ID propagation |

---

## Installation

### Prerequisites

- Python 3.10 or later
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (recommended) or pip

### 1. Clone the repository

```bash
git clone https://github.com/your-username/vidprep.git
cd vidprep
```

### 2. Create a virtual environment and install dependencies

Using uv (recommended):

```bash
uv venv
uv pip install -r requirements.txt
```

Using pip:

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. FFmpeg binaries

FFmpeg binaries are not included in this repository. Download them for your platform and place them in the `ffmpeg_bin/` directory.

**Windows:**

1. Go to https://www.gyan.dev/ffmpeg/builds/ (the recommended Windows build site linked from ffmpeg.org)
2. Download the latest `ffmpeg-release-essentials.zip`
3. Extract `ffmpeg.exe` and `ffprobe.exe` from the `bin/` folder inside the archive
4. Place both files in `ffmpeg_bin/`

**Linux:**

```bash
sudo apt install ffmpeg       # Debian/Ubuntu
sudo dnf install ffmpeg       # Fedora
```

Then update `config.py` to point to the system binaries:

```python
FFMPEG_PATH  = Path("/usr/bin/ffmpeg")
FFPROBE_PATH = Path("/usr/bin/ffprobe")
```

**macOS:**

```bash
brew install ffmpeg
```

Then update `config.py`:

```python
FFMPEG_PATH  = Path("/opt/homebrew/bin/ffmpeg")
FFPROBE_PATH = Path("/opt/homebrew/bin/ffprobe")
```

Verify the binaries are found at startup -- the app prints a warning if they are missing.

### 4. Whisper model

On first transcription, the Whisper `base` model (~150MB) is downloaded automatically from HuggingFace and cached in `models/hf_cache/`.

**Option A - let it download automatically (default):**
No action needed. The model downloads on first use.

**Option B - use the HuggingFace default cache location:**
Comment out the `download_root` parameter in `processing/transcriber.py`:

```python
# In get_model():
_model_cache = WhisperModel(
    DEFAULT_WHISPER_MODEL,
    device="cpu",
    compute_type="int8",
    # download_root=str(HF_CACHE_DIR)  # Remove this line to use ~/.cache/huggingface
)
```

**Trade-off:** Option A (project-local cache) keeps all application artifacts co-located for simple deployment packaging, but duplicates the model on disk if it is already cached elsewhere. Option B avoids duplication and benefits from HuggingFace's cache management, but the model is not included when you zip and redistribute the application directory.

### 5. Run the application

```bash
python app.py
```

The UI is available at `http://localhost:8775`.

---

## Tech Stack

| Layer | Technology | Notes |
|---|---|---|
| Web framework | Gradio 4.0+ | FastAPI + Uvicorn under the hood |
| Video processing | FFmpeg (bundled) | Stream copy for splitting, libx264 for compression |
| Speech-to-text | faster-whisper | CPU inference, int8 quantization |
| Model hub | HuggingFace Hub | Local cache, telemetry disabled |
| Language | Python 3.10+ | Type-annotated throughout |
| Concurrency | threading + contextvars | Background cleanup with request context |
| Packaging | PowerShell (create_package.ps1) | Produces a distributable ZIP |

---

## What I Would Build Next

- **LLM summarization pass** - after transcription, pipe the VTT output through a language model to produce structured meeting notes, action items, and a searchable summary.
- **Vision model integration** - for recordings with meaningful screen content (dashboards, slides, code), use a vision model to describe key frames and weave those descriptions into the transcript.
- **Selectable Whisper model size** - expose the model size as a UI option so users can trade speed for accuracy based on their content type.
- **Batch upload** - accept a folder or multiple files and process them in a queue, producing a combined ZIP with all outputs.
- **Cross-platform binary detection** - auto-detect OS and select the correct FFmpeg binary path, removing the manual config step for Linux/macOS users.

---

## Learnings and Reflection

**Gradio's progressive disclosure model is underrated.** The Accordion component and dynamic dropdown updates (`gr.update`) allow a UI that is simple for casual users but exposes full control to power users, without building a custom frontend.

**CPU inference is more viable than expected.** The faster-whisper library's int8 quantization makes the Whisper base model fast enough for interactive use on a standard laptop. A 10-minute recording transcribes in roughly 60 to 90 seconds on a modern CPU.

**FFmpeg's `-progress pipe:1` output is the right abstraction for progress tracking.** Parsing `out_time_us` from stdout gives a clean, deterministic progress signal without relying on FFmpeg's stderr output, which varies by version and is harder to parse reliably.

**ContextVars are the right tool for request-scoped state in a threaded environment.** The alternative -- passing user IDs explicitly through every function call -- would have required significant refactoring of the processing modules and would have coupled them to the web layer. ContextVars keep that concern at the boundary where it belongs.

**Delayed cleanup is a pragmatic solution to a framework constraint.** Gradio does not expose a callback for "file handoff complete." The delay-based approach is not elegant, but it works reliably in practice and the consequences of getting it wrong (a broken download link) are recoverable -- the user just reruns the operation.
