"""
logger.py

Structured file-based logging for vidprep.

Design intent:
    Log entries use a pipe-delimited key=value format so they are both
    human-readable and easy to parse with standard tools (grep, awk, pandas):

        2024-01-15 10:30:45 | INFO | UPLOAD | user_id=abc123 | filename=sample.mp4 | size=512MB

    The user ID is stored in a ContextVar (_current_user_id) rather than a
    global variable so that concurrent requests do not overwrite each other's
    user ID. The ContextVar is set at the start of each Gradio event handler
    and automatically inherited by code called from that handler. Background
    cleanup threads copy the context before spawning (see file_manager.py) so
    their log entries are also attributed correctly.

    The logger writes to logs/app.log only. Console output is suppressed by
    setting propagate=False on the named logger, which prevents Gradio's and
    uvicorn's root logger handlers from picking up application log entries.
"""
import logging
from contextvars import ContextVar

# Stores the user ID for the current request context.
# Default is 'unknown' so entries logged before a user ID is set are valid.
_current_user_id: ContextVar[str] = ContextVar('current_user_id', default='unknown')

# Module-level logger instance -- set by setup_logger() on first call
_logger = None


def set_user_id(user_id: str) -> None:
    """
    Set the user ID for the current request context.

    Call this at the beginning of each Gradio event handler. The value is
    stored in a ContextVar and inherited by all functions called within the
    same context, including background threads that copy the context before
    spawning.

    Args:
        user_id: Identifier for the current user (session hash or cookie value).
                 Truncated to 12 characters for log brevity.
    """
    _current_user_id.set(user_id[:12] if user_id else 'unknown')


def get_user_id() -> str:
    """Return the user ID for the current context."""
    return _current_user_id.get()


def setup_logger() -> logging.Logger:
    """
    Initialize the application logger on first call; return the cached instance thereafter.

    The logger is named "vidprep" to namespace it away from Gradio's and
    uvicorn's loggers. propagate=False prevents entries from appearing in
    the root logger's handlers (i.e., the console).

    Returns:
        Configured logging.Logger instance
    """
    global _logger

    if _logger is not None:
        return _logger

    from config import LOGS_DIR

    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    _logger = logging.getLogger("vidprep")
    _logger.setLevel(logging.INFO)
    _logger.propagate = False  # Do not pass entries to the root logger

    if not _logger.handlers:
        file_handler = logging.FileHandler(
            LOGS_DIR / "app.log",
            encoding="utf-8"
        )
        file_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            )
        )
        _logger.addHandler(file_handler)

    return _logger


def log_action(action: str, **kwargs) -> None:
    """
    Log a structured action entry with the current user ID.

    Args:
        action: Action type string (e.g. "UPLOAD", "SPLIT", "COMPRESS",
                "AUDIO", "TRANSCRIBE", "ZIP_CREATE", "CLEANUP")
        **kwargs: Arbitrary key=value pairs appended to the log message

    Example:
        log_action("UPLOAD", filename="sample.mp4", size="512MB")
        # Writes: 2024-01-15 10:30:45 | INFO | UPLOAD | user_id=abc123 | filename=sample.mp4 | size=512MB
    """
    logger = setup_logger()

    user_id = get_user_id()
    parts   = [f"user_id={user_id}"]

    if kwargs:
        parts.extend(f"{k}={v}" for k, v in kwargs.items())

    logger.info(f"{action} | {' | '.join(parts)}")


def log_error(action: str, error: str, **kwargs) -> None:
    """
    Log a structured error entry with the current user ID.

    Args:
        action: The action that failed (e.g. "SPLIT", "COMPRESS")
        error: The error message string
        **kwargs: Additional context key=value pairs

    Example:
        log_error("SPLIT", "FFmpeg failed", input="video.mp4", chunk=3)
        # Writes: 2024-01-15 10:31:00 | ERROR | SPLIT_ERROR | user_id=abc123 | error=FFmpeg failed | input=video.mp4 | chunk=3
    """
    logger = setup_logger()

    user_id = get_user_id()
    parts   = [f"user_id={user_id}", f"error={error}"]

    if kwargs:
        parts.extend(f"{k}={v}" for k, v in kwargs.items())

    logger.error(f"{action}_ERROR | {' | '.join(parts)}")
