# ADR-001: Use Gradio as the Web UI Framework

## Status: Accepted

## Context

vidprep exists to supplement a Claude Skill that generates process documentation directly from training video guides. The Skill handles the AI workflow; vidprep handles the upstream problem: Claude's file upload size limit prevents large recordings from being sent directly.

The first option evaluated for solving the size problem was procuring dedicated video editing software. That path has significant enterprise friction:
- IT security review and risk approval required before any new software can be installed
- Separate licensing cost with recurring spend
- Deployment coordination to get the software onto user machines
- A support burden every time a new user or machine is onboarded

All of that overhead for what is fundamentally a file size problem. The decision was to build a lightweight self-serve utility instead.

With a utility approach decided, the UI framework options were:
- A full web application (React frontend + FastAPI backend) - too much build time
- Streamlit - Python-first, but has streaming limitations (see below)
- Gradio - Python-first, designed for ML tools, strong file handling primitives

The priority was shipping something usable the same day, without a frontend engineering dependency, and without requiring end users to install anything.

## Decision

Use Gradio 4.0+ with the `Blocks` API.

Gradio was chosen because it provides file upload (including 1GB+ uploads), real-time progress tracking via `gr.Progress`, streaming generator support (needed for the typewriter transcription effect), and file download - all as first-class primitives. The `Blocks` API allows a shared file input widget across multiple operation tabs, which matches the UX pattern required.

Gradio over Streamlit: Streamlit's execution model reruns the entire script on every user interaction. This makes streaming output (word-by-word transcription) difficult to implement correctly and introduces performance overhead for long-running operations. Gradio's event-driven model with explicit `.click()` and generator support is a cleaner fit for a processing pipeline.

## Consequences

**Easier:**
- Single Python file defines the entire UI and routing
- Built-in queue (`demo.queue()`) serializes concurrent requests without custom concurrency logic
- Progress bars and file downloads are handled by the framework
- No separate process or build step for the frontend
- No software procurement, licensing, or IT approval required for end users

**Harder:**
- Custom UI layouts are constrained by Gradio's component model; pixel-level control requires CSS overrides
- Dynamic interactions that a React component handles trivially (e.g., conditionally showing UI elements based on file metadata) require `.change()` event wiring and `gr.update()` calls
- The Gradio file handoff mechanism (Gradio copies output files to its own serving directory before the handler's temp files can be deleted) requires the delayed cleanup workaround described in ADR-005
