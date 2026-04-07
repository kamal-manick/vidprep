"""
file_manager.py

Manages temporary output files: ZIP creation and delayed background cleanup.

Design intent:
    Gradio copies output files to its internal serving directory after a handler
    returns. Deleting temp files immediately after return races with that copy.
    This module schedules deletion in a background thread after a configurable
    delay, giving Gradio time to complete the handoff. See ADR-005 for the full
    rationale and trade-offs.

    contextvars.copy_context() is used before spawning each cleanup thread so
    that the thread inherits the current request's user ID ContextVar. Without
    this, log entries from background cleanup would show user_id=unknown.

    All cleanup threads are daemon threads so they do not block process shutdown.
"""
import os
import zipfile
import shutil
from pathlib import Path
from typing import List, Optional
import uuid
import threading
import time
import contextvars

from config import TEMP_DIR
from utils.logger import log_action, log_error


def get_temp_filepath(filename: str, subdir: Optional[str] = None) -> Path:
    """
    Construct a path inside the temp directory.

    Args:
        filename: The target filename
        subdir: Optional subdirectory within temp/ (created if it does not exist)

    Returns:
        Path object for the temp file location
    """
    if subdir:
        path = TEMP_DIR / subdir / filename
        path.parent.mkdir(parents=True, exist_ok=True)
    else:
        path = TEMP_DIR / filename
    return path


def create_session_dir() -> Path:
    """
    Create a unique session subdirectory within temp/.

    Useful for isolating files from concurrent requests that process
    videos with the same filename.

    Returns:
        Path to the created session directory
    """
    session_id = str(uuid.uuid4())[:8]
    session_dir = TEMP_DIR / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    return session_dir


def create_zip(file_paths: List[str], output_name: str) -> str:
    """
    Create a ZIP archive from a list of files.

    Files are stored in the archive using only their filename (no directory
    path), so the ZIP extracts to a flat folder regardless of where the
    source files live on disk.

    Args:
        file_paths: List of absolute file paths to include
        output_name: Base name for the ZIP file (without .zip extension)

    Returns:
        Absolute path to the created ZIP file
    """
    zip_path = TEMP_DIR / f"{output_name}.zip"

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for file_path in file_paths:
            if os.path.exists(file_path):
                zf.write(file_path, Path(file_path).name)

    zip_size_mb = os.path.getsize(zip_path) / (1024 * 1024)
    log_action(
        "ZIP_CREATE",
        output=f"{output_name}.zip",
        files=len(file_paths),
        size=f"{zip_size_mb:.1f}MB"
    )

    return str(zip_path)


def cleanup_file(file_path: str, reason: str = "gradio_handoff") -> bool:
    """
    Delete a single file, silently ignoring common expected errors.

    FileNotFoundError and PermissionError are suppressed because they are
    expected in normal operation: the file may have already been cleaned up
    by a previous call, or Windows may have a brief file lock on it.

    Args:
        file_path: Absolute path to the file to delete
        reason: Context string for error log entries (not used for expected errors)

    Returns:
        True if the file was deleted, False otherwise
    """
    try:
        path = Path(file_path)
        if path.exists():
            path.unlink()
            return True
    except (FileNotFoundError, PermissionError):
        pass
    except Exception as e:
        log_error("CLEANUP", str(e), file=file_path)
    return False


def cleanup_files_delayed(file_paths: List[str], delay_seconds: float = 2.0):
    """
    Schedule deletion of a list of files after a delay.

    Spawns a daemon background thread that sleeps for delay_seconds and then
    deletes each file. Also removes the parent directory if it is empty after
    cleanup (but only if the parent is not the root temp/ directory).

    The current contextvars context is copied into the thread so that log
    entries emitted during cleanup carry the correct user ID.

    Args:
        file_paths: List of absolute paths to delete
        delay_seconds: Seconds to wait before deleting (default 2.0)
                       Use 5.0 for single-file operations, 15.0 for multi-file ZIPs
    """
    ctx = contextvars.copy_context()

    def delayed_cleanup():
        time.sleep(delay_seconds)
        for path in file_paths:
            cleanup_file(path, reason="gradio_handoff")

        # Clean up empty parent directories (but not temp/ itself)
        for path in file_paths:
            try:
                parent = Path(path).parent
                if parent != TEMP_DIR and parent.exists() and not any(parent.iterdir()):
                    parent.rmdir()
            except Exception:
                pass

    thread = threading.Thread(target=lambda: ctx.run(delayed_cleanup), daemon=True)
    thread.start()


def cleanup_directory_delayed(dir_path: str, delay_seconds: float = 2.0):
    """
    Schedule deletion of an entire directory after a delay.

    Uses shutil.rmtree for recursive deletion. FileNotFoundError and
    PermissionError are suppressed; other exceptions are logged.

    Args:
        dir_path: Absolute path to the directory to remove
        delay_seconds: Seconds to wait before deleting
    """
    ctx = contextvars.copy_context()

    def delayed_cleanup():
        time.sleep(delay_seconds)
        try:
            path = Path(dir_path)
            if path.exists() and path.is_dir():
                shutil.rmtree(path)
        except (FileNotFoundError, PermissionError):
            pass
        except Exception as e:
            log_error("CLEANUP_DIR", str(e), directory=dir_path)

    thread = threading.Thread(target=lambda: ctx.run(delayed_cleanup), daemon=True)
    thread.start()


def get_temp_stats() -> dict:
    """
    Return basic statistics about the temp directory.

    Useful for diagnosing disk usage if cleanup threads are not running
    correctly (e.g., after an abnormal process exit that left files behind).

    Returns:
        Dictionary with "file_count" and "total_size_mb" keys
    """
    file_count = 0
    total_size  = 0

    for file_path in TEMP_DIR.rglob("*"):
        if file_path.is_file():
            file_count += 1
            total_size += file_path.stat().st_size

    return {
        "file_count":    file_count,
        "total_size_mb": total_size / (1024 * 1024)
    }
