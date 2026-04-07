# ADR-004: Cache Whisper Model in Project Directory Instead of HuggingFace Default

## Status: Accepted

## Context

The faster-whisper library downloads the Whisper model from HuggingFace Hub on first use and caches it locally. By default, HuggingFace stores models in `~/.cache/huggingface/hub/` (or `%USERPROFILE%\.cache\huggingface\hub\` on Windows).

The deployment scenario is: a single ZIP file copied to a shared drive or a new machine. If the model is in the default HuggingFace cache, it is tied to the user profile of whoever ran the application first. On a machine where no user has run it before, the first transcription request triggers a ~150MB download, which may fail in environments with restricted internet access or slow connections.

Options evaluated:
1. Use the HuggingFace default cache location (`~/.cache/huggingface`)
2. Cache the model inside the project directory (`models/hf_cache/`) and include it in the deployment package
3. Require a manual model download step in the installation instructions

## Decision

Cache the model inside the project directory by passing `download_root=str(HF_CACHE_DIR)` to `WhisperModel()`.

```python
_model_cache = WhisperModel(
    DEFAULT_WHISPER_MODEL,
    device="cpu",
    compute_type="int8",
    download_root=str(HF_CACHE_DIR)  # Points to models/hf_cache/ inside the project
)
```

This means the model is co-located with the application. The packaging script (`create_package.ps1`) can include the `models/` directory in the distributable ZIP, so the model travels with the application to new machines without a download step.

HuggingFace telemetry is disabled explicitly in `config.py`:
```python
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
```

## Consequences

**Easier:**
- Single ZIP contains the complete application including the model
- First use on a new machine does not require internet access
- The model version is pinned to whatever was downloaded into the project directory
- No dependency on the deploying user's home directory

**Harder (trade-off):**
- The model is duplicated on disk if the same Whisper base model is already cached by another application in `~/.cache/huggingface`
- HuggingFace's cache deduplication (symlinks between cached versions) does not apply across different `download_root` locations
- The project directory is no longer a pure-code artifact - it includes ~150MB of binary model weights
- Model updates require manually deleting `models/hf_cache/` and re-running the application to trigger a fresh download
- Users who prefer the default HuggingFace cache location must comment out the `download_root` parameter (documented in README Installation section)
