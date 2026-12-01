# SPECS v0

2026-11-30

Author: JPC

Name: yyama

## Overview

- Manage llama.cpp via CLI commands
  - Similar to `ollama` we will be able to start/stop/list/view log/pull models.
  - llamallama run <profile>
  - llamallama stop <profile>
  - llamallama list
  - llamallama ps
- Manage llama.cpp via a TUI interface (text buttons, grids, lists, charts, dialogs)
  - Main page is rolling graphs / charts of current token/prompt generation, cpu &amp; ram &amp; vram &amp; temps.
  - Start/Stop/Change Profile/View Log buttons
- Manage llama.cpp versions and executatbles.
- Download llamallama, download/install llama.cpp (if not found/needed), then pull model, then run model, connect with agent harness, go. -> I want to make it this simple
  - Or Download llamallama, start TUI, download llama.cpp, then pull model from HF search, then create Profile, start profile. See charts and stats. Connect with agent harness and go.
- Download `llamallama` then install a copy of llama.cpp (pinned to version/commit even?) with `llamallama install-llama <commit/branch/url&gt;\` then pull a model with `llamallama pull inkling-2-mini-ud` then start with `llamallama start inkling-2-mini-ud`
- Browse/search Hugging Face for models. Download models.
- Manage Models folder. Populate manully or via download from HF (TUI or CLI).
  - Remove Models / Rename, etc
- Create Profiles - Models and settings
  - Edit / Rename / Manage Profiles
- Configure llama.cpp to run as a service
  - Set a Default Profile to use on start up

## Tech SPECS

- **First-party HF client:** `huggingface_hub` handles downloads, resume, cache layout, `HF_TOKEN`, and `hf_transfer` for fast pulls. The JS library `@huggingface/hub` works but is thinner and less battle-tested for large GGUF downloads.
- **GGUF metadata:** `gguf` (gguf-py, from the llama.cpp repo) reads context length, quant type, and layer count directly from the file. You can use that to auto-suggest `-c`, `-ngl`, and VRAM fit when building profiles. Node has no equivalent.
- **GPU and system stats:** `nvidia-ml-py` (NVML) and `psutil` give you VRAM, utilization, temps, and per-process memory. In Node you'd be shelling out to `nvidia-smi` and parsing text.
- **Process management:** `asyncio.create_subprocess_exec` plus Textual's async workers make it easy to stream `llama-server` logs into a `Log`/`RichLog` widget while the UI stays responsive.
- **Richer TUI widgets:** Textual has `DataTable`, `Tabs`, `Tree`, modals, forms, sparklines, CSS-style layout, and mouse support built in. With Ink you'd assemble most of that from community packages of varying quality.
- **Distribution matches your workflow:** `uv tool install` gives you a one-command install and update, the same as your other tools.
- **Profiles:** Pydantic models with TOML or YAML files give you validated llama.cpp settings with very little code.

**Suggested stack:** Textual, `huggingface_hub[hf_transfer]`, `gguf`, `nvidia-ml-py`, `psutil`, Pydantic, and `tomllib`/`tomli-w`, with Typer for the non-interactive CLI commands (`pull`, `run <profile>`, `ls`).