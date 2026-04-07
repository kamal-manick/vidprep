# ADR-003: Use faster-whisper with CPU Inference and int8 Quantization

## Status: Accepted

## Context

Transcription is one of the four core operations. The deployment environment is a standard Windows VM with no GPU. Transcription quality needs to be good enough for meeting recordings and screen captures where the audio is typically clear and the speaker is a native or near-native English speaker.

Options evaluated:
1. `openai-whisper` (original Python library) on CPU
2. `faster-whisper` (CTranslate2-based reimplementation) on CPU with int8 quantization
3. A cloud STT service (Google Speech-to-Text, Azure Cognitive Services, Deepgram)
4. A locally hosted alternative model (Vosk, Coqui TTS)

## Decision

Use `faster-whisper` with `device="cpu"` and `compute_type="int8"`, fixed to the `base` model.

`faster-whisper` was chosen over the original `openai-whisper` because:
- It is 2 to 4x faster on CPU due to CTranslate2's optimized kernels
- int8 quantization reduces memory usage from ~500MB to ~200MB without a meaningful accuracy drop for clear speech
- It natively supports word-level timestamps, which drives the streaming typewriter effect
- The API is nearly identical to `openai-whisper`, so migration was low-risk

The `base` model was chosen as the default because it transcribes a 10-minute recording in roughly 60 to 90 seconds on a modern CPU - fast enough for interactive use. The `medium` or `large-v3` models are more accurate but would take 5 to 10x longer on CPU.

Cloud STT services were rejected because:
- They require API keys and network access, adding operational dependencies
- Per-minute pricing is unpredictable for a shared utility
- Sending audio recordings to a third-party cloud service raised data privacy concerns in the enterprise context

## Consequences

**Easier:**
- No GPU, no CUDA, no driver requirements
- No external API keys or network dependencies at runtime
- Word-level timestamps available as a first-class feature
- The model runs entirely on the local machine (data stays on-premise)

**Harder:**
- Accuracy is lower than `medium` or `large-v3` for accented speech, technical jargon, or low-quality audio
- Transcription is CPU-bound and will block a CPU core for the duration of the operation
- The model (~150MB) must be downloaded on first use (or pre-staged - see ADR-004)
- If transcription accuracy becomes a blocker, switching to a larger model or a cloud service requires changes to `transcriber.py` and potentially `config.py`
