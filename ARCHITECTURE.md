# Architecture

## System Design Narrative

vidprep is a single-process Python application built around a Gradio web server. It does not use a message queue, a database, or external services at runtime. All processing is local: FFmpeg handles video operations via subprocess calls, and faster-whisper runs inference in-process. The design reflects a deliberate choice to keep operational complexity low -- the system should be deployable by copying a folder and running `python app.py`.

The application is structured in three layers:

1. **Web layer** (`app.py`) - Gradio Blocks UI, request handlers, progress callbacks, and session identity
2. **Processing layer** (`processing/`) - one module per operation, each owning its FFmpeg command construction and output file lifecycle
3. **Utilities** (`utils/`) - shared helpers for FFmpeg metadata queries, formatting, and structured logging

Configuration (`config.py`) sits at the root and is imported by all layers. It sets environment variables (HuggingFace telemetry opt-out, Gradio analytics opt-out) before any other module is loaded.

---

## Data Flow

### Step-by-step walkthrough (Compress operation as example)

```mermaid
sequenceDiagram
    participant U as User (Browser)
    participant G as Gradio (app.py)
    participant C as video_compressor.py
    participant F as FFmpeg binary
    participant FM as file_manager.py
    participant L as logger.py

    U->>G: Upload video file
    G->>G: on_file_upload(): extract metadata via ffprobe
    G->>U: Display file info (size, duration, resolution)
    G->>U: Populate resolution dropdown with valid options

    U->>G: Select target resolution, click Compress
    G->>C: compress_video(file_path, resolution, progress_callback)
    C->>F: ffprobe to get duration (for progress math)
    C->>F: ffmpeg -vf scale -c:v libx264 -progress pipe:1
    loop FFmpeg progress lines
        F-->>C: out_time_us=N
        C-->>G: progress_callback(N/total, desc)
        G-->>U: Progress bar update
    end
    F-->>C: Return code 0
    C->>L: log_action("COMPRESS", ...)
    C-->>G: output_path

    G->>FM: cleanup_files_delayed([output_path], delay=5s)
    FM->>FM: Background thread: sleep(5), then unlink
    G-->>U: File download link (Gradio copies file first)
```

The same pattern applies to splitting, audio extraction, and transcription. The key invariant is that the handler returns a file path to Gradio, Gradio copies that file to its internal serving directory, and only then does the background cleanup thread delete the original.

---

## Component Interaction

```mermaid
graph LR
    subgraph Web Layer
        A[app.py\nGradio Blocks]
    end

    subgraph Processing Layer
        B[video_splitter.py]
        C[video_compressor.py]
        D[audio_extractor.py]
        E[transcriber.py]
        F[file_manager.py]
    end

    subgraph Utilities
        G[ffmpeg_utils.py]
        H[logger.py]
    end

    subgraph External
        I[FFmpeg binary]
        J[faster-whisper\nWhisper model]
    end

    subgraph Config
        K[config.py]
    end

    A --> B & C & D & E & F
    B & C & D --> G
    B & C & D & E & F --> H
    B & C & D --> I
    E --> J
    A & B & C & D & E & F & G & H --> K
```

**Interface contracts:**

- All processing functions accept `file_path: str` and an optional `progress_callback: Callable[[float, str], None]`
- Progress callbacks receive a float in `[0.0, 1.0]` and a human-readable description string
- Processing functions return a `str` (single output file path) or `List[str]` (multiple chunks)
- Errors are raised as `RuntimeError` with a user-readable message; the web layer catches these and calls `gr.Warning()`
- Logging is side-effectful and does not affect return values

---

## Detailed Component Notes

### app.py

The Gradio `Blocks` API is used rather than the simpler `Interface` API because the application has multiple inputs shared across four tabs. A single `gr.File` upload widget at the top feeds into all four operation tabs. Dynamic dropdowns (resolution choices) are wired to the file upload event via `.change()` callbacks, so the UI reflects what is actually possible for the specific video that was uploaded.

The `queue()` call enables Gradio's built-in request queue, which serializes concurrent requests through each event handler. Without this, multiple users submitting operations simultaneously would interleave their progress callbacks and corrupt the UI state.

### video_splitter.py

Chunk sizing is computed from the file's average bitrate, not from a fixed time interval. The calculation:

```
bitrate_bytes_per_sec = file_size_bytes / duration_seconds
chunk_duration = (target_mb * 0.85 * 1024 * 1024) / bitrate_bytes_per_sec
num_chunks = ceil(duration_seconds / chunk_duration)
```

The 0.85 safety margin (configurable via `CHUNK_SIZE_SAFETY_MARGIN`) accounts for the fact that average bitrate underestimates peak bitrate for variable bitrate (VBR) encoded videos. Without the margin, chunks near high-motion scenes can exceed the target size.

FFmpeg uses `-c copy` (stream copy) which avoids re-encoding. This makes splitting very fast but means chunk boundaries may not align perfectly with I-frames. The `-avoid_negative_ts 1` flag handles timestamp discontinuities at split points.

### video_compressor.py

The FFmpeg filter chain:

```
scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2
```

`force_original_aspect_ratio=decrease` scales the video to fit within the target dimensions while preserving aspect ratio. `pad` then adds black bars (letterboxing/pillarboxing) to reach the exact target dimensions. This ensures the output is always exactly the specified resolution, which matters for compatibility with downstream tools that expect standard dimensions.

Progress is tracked by reading `out_time_us` from FFmpeg's `-progress pipe:1` output. This is more reliable than parsing FFmpeg's stderr, which varies by version.

### transcriber.py

The module uses a lazy-loaded singleton pattern for the Whisper model:

```python
_model_cache = None

def get_model():
    global _model_cache
    if _model_cache is None:
        _model_cache = WhisperModel(...)
    return _model_cache
```

This avoids loading the model at import time (which would slow startup) and avoids reloading it between transcription requests (which would add ~5 seconds per call). The model stays in memory for the lifetime of the process.

The `transcribe_streaming()` function is a generator that yields `(plain_text, vtt_content, metadata)` tuples. During transcription it yields after each word (using word-level timestamps), which drives the typewriter effect in the UI. The metadata dict is populated only on the final yield, which the handler uses to trigger logging after the full transcript is available.

VTT output uses segment-level timestamps. Plain text uses a paragraph-detection heuristic: a pause of more than 1.5 seconds after a sentence-ending word inserts a double newline.

### file_manager.py

`cleanup_files_delayed()` captures the current `contextvars` context before spawning the thread:

```python
ctx = contextvars.copy_context()
thread = threading.Thread(target=lambda: ctx.run(delayed_cleanup), daemon=True)
```

Without this, the background thread's `_current_user_id` ContextVar would have its default value (`'unknown'`), and any log entries emitted during cleanup would not be attributed to the correct user session.

### logger.py

Log format: `TIMESTAMP | LEVEL | ACTION | user_id=X | key=value | ...`

The logger name is `"vidprep"` with propagation to the root logger disabled. This prevents Gradio's and uvicorn's log handlers from picking up application log entries and mixing them into the server access log.

---

## Scalability and Reliability Considerations

**Single-process, CPU-bound.** All FFmpeg and Whisper operations run on the same machine as the web server. For a small team (5 to 20 concurrent users), this is fine. For higher concurrency, the processing layer could be extracted into worker processes using a task queue (Celery, RQ, or similar), with the Gradio app acting as a thin job submission frontend.

**No persistent state.** There is no database. Uploaded files live in `temp/` only for the duration of the operation plus the cleanup delay. If the process restarts during a long operation, the output is lost and the user must re-upload. For a preprocessing utility used synchronously, this is acceptable. A task queue with persistent job state would be needed for asynchronous, long-running jobs.

**1GB upload limit.** Set by `MAX_UPLOAD_SIZE_MB = 1024` in `config.py` and enforced by Gradio's `max_file_size` parameter. For files larger than 1GB, the user would need to pre-split with a local tool before uploading.

**Whisper model memory.** The base model occupies ~200MB of RAM. With the int8 quantization, inference on a 10-minute recording uses roughly 400 to 600MB of peak RAM. On a machine with 8GB of RAM, this is comfortable. The model is shared across all requests (singleton), so memory usage does not scale with concurrent users.

---

## Alternatives Considered

### Streamlit instead of Gradio
Streamlit was evaluated as the web framework. It was rejected because its execution model (reruns the entire script on every interaction) makes streaming output difficult to implement correctly. Gradio's event-driven model with explicit generator support is a better fit for the typewriter transcription effect.

### OpenAI Whisper (original) instead of faster-whisper
The original `openai-whisper` library was the first implementation. It was replaced with `faster-whisper` because:
- faster-whisper is 2 to 4x faster on CPU due to CTranslate2 optimizations
- int8 quantization reduces memory usage significantly
- The API is nearly identical, so the migration was low-risk

### Cloud STT (Google, Azure, Deepgram) instead of local Whisper
Cloud STT services were considered for higher accuracy and lower CPU usage. They were rejected because:
- They require API keys and network access, adding operational dependencies
- They introduce per-minute pricing, which is hard to predict for a shared utility
- Data privacy: sending audio recordings to a third-party cloud service was a concern in an enterprise context

### Flask/FastAPI with a React frontend instead of Gradio
A traditional web application stack was considered for maximum UI flexibility. It was rejected because the deployment timeline was short and Gradio provides file upload, progress tracking, and file download out of the box - features that would require significant custom development in a React/FastAPI stack.
