# ADR-002: Use a Project-Local ffmpeg_bin Directory for FFmpeg Binaries

## Status: Accepted

## Context

vidprep relies on FFmpeg and FFprobe for all video processing operations. FFmpeg is not a Python package -- it is a native binary that must be available on the system.

The deployment target is Windows VMs in an enterprise environment where:
- FFmpeg is not installed by default on Windows
- Enterprise machines often restrict PATH modifications and software installation
- Users are not expected to install or configure developer tooling
- The application should work immediately after unpacking, without a setup wizard or admin rights

The options considered were:
1. Require FFmpeg on the system PATH and resolve it at runtime
2. Accept an environment variable or config value pointing to any FFmpeg location
3. Reserve a dedicated `ffmpeg_bin/` directory inside the project and use absolute paths to it

## Decision

Use a dedicated `ffmpeg_bin/` directory inside the project root. `config.py` constructs absolute paths from the script's own directory:

```python
FFMPEG_PATH  = SCRIPT_DIR / "ffmpeg_bin" / "ffmpeg.exe"
FFPROBE_PATH = SCRIPT_DIR / "ffmpeg_bin" / "ffprobe.exe"
```

This means the application is independent of the system PATH. The user places FFmpeg binaries in `ffmpeg_bin/` once, and the application finds them regardless of how the OS is configured.

In the production deployment, the binaries were included in a distributable ZIP alongside the source code, enabling zero-install deployment. In this public reference repository the binaries are excluded from version control (`.gitignore`) because of their size (~100MB) and because they are platform-specific. Users download them for their platform and place them in `ffmpeg_bin/` as a one-time setup step -- see the README Installation section.

At startup, `check_ffmpeg_available()` verifies both binaries are present and executable, and prints a warning if they are missing, giving a clear signal before any operation is attempted.

## Consequences

**Easier:**
- No PATH dependency or admin rights required at runtime
- Binary version is pinned and consistent across all machines that share the same deployment package
- Clear startup warning if binaries are absent
- Cross-platform paths are easy to override in `config.py` for Linux/macOS users

**Harder:**
- Users must perform a one-time manual step to download and place the binaries (mitigated by clear README instructions)
- Updating FFmpeg requires a manual binary swap rather than a package manager command
- The production packaging script (`create_package.ps1`) includes the binaries explicitly -- the package is not purely source code
