# ADR-005: Delayed Background Thread Cleanup for Temporary Files

## Status: Accepted

## Context

All processing operations produce temporary output files in `temp/`. These files need to be served to the user as downloads and then deleted to avoid unbounded disk growth.

Gradio's file download mechanism works as follows: when a handler function returns a file path, Gradio copies that file to an internal serving directory (`/tmp/gradio/`) and serves it from there. The copy happens asynchronously after the handler returns.

This creates a timing problem: if the application deletes the temp file immediately after the handler returns, Gradio may not have finished copying it, resulting in a broken download link.

Gradio does not expose a callback or event for "file handoff complete." The framework simply assumes the files will remain on disk long enough for it to copy them.

Options evaluated:
1. Never delete temp files (simplest, but disk fills up over time)
2. Delete immediately after handler returns (breaks downloads intermittently)
3. Schedule deletion after a fixed delay using a background thread
4. Use Gradio's `gr.State` or a finalizer hook to trigger cleanup (not available in Gradio 4.x)

## Decision

Use background threads with a configurable delay before deleting temp files.

```python
def cleanup_files_delayed(file_paths: List[str], delay_seconds: float = 2.0):
    ctx = contextvars.copy_context()

    def delayed_cleanup():
        time.sleep(delay_seconds)
        for path in file_paths:
            cleanup_file(path)

    thread = threading.Thread(target=lambda: ctx.run(delayed_cleanup), daemon=True)
    thread.start()
```

Delay values are set per operation based on observed copy times:
- Compress and audio extract: 5 seconds (single file, smaller)
- Split (ZIP + chunks): 15 seconds (multiple files, larger, Windows file locking)

`contextvars.copy_context()` is called before spawning the thread so that the background thread inherits the request's `_current_user_id` ContextVar. Without this, log entries emitted during cleanup would show `user_id=unknown`.

The threads are marked `daemon=True` so they do not prevent the process from exiting if the application is shut down before the delay expires.

## Consequences

**Easier:**
- Temp files are cleaned up automatically without a separate cron job or scheduler
- User ID attribution in logs is correct even for background operations
- The delay is tunable per operation without code changes

**Harder:**
- There is a race condition window: if Gradio takes longer than the delay to copy a file (e.g., on a slow disk or high-load server), the download link breaks. The consequence is a failed download, not data loss - the user reruns the operation.
- The delay values were tuned empirically on Windows. Linux/macOS deployments or faster machines may be able to use shorter delays; slower machines or large files may need longer ones.
- Background threads are not visible in any monitoring dashboard - if a cleanup fails silently, disk usage grows without an obvious signal. The `get_temp_stats()` helper in `file_manager.py` can be used to check temp directory size.
- Daemon threads are killed abruptly on process exit. Files being cleaned up at shutdown time are left on disk and accumulate across restarts. A startup sweep of stale temp files would address this but is not currently implemented.
