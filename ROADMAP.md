# Roadmap

The build plan and status. One pull request (PR) per row. Status is one of: todo, in progress,
in review, merged. The requirements are in `docs/PRD.md`.

Rows of one wave have no dependency on each other and are built at the same time. A wave
starts when the wave before it is merged.

| # | Wave | Phase | Depends on | Status | Contents |
|---|---|---|---|---|---|
| 1 | - | Documents | none | merged | `README.md`, `docs/PRD.md`, `ROADMAP.md`, `CLAUDE.md`, `CHANGELOG.md` |
| 2 | 0 | Scaffold and core | 1 | merged | `pyproject.toml` with all dependencies, `uv.lock`, ruff, pyright, pytest; `core/`: paths, schemas, stores with lock, flag catalog, errors, console helpers, child process with time limit; `cli.py` with an empty `register()` in every feature folder; `config` commands; test helpers |
| 3 | 1 | llama.cpp installer | 2 | merged | GitHub release list, asset choice for OS and backend, backend detection, download, extract; `llama install`, `list`, `use`, `rm` |
| 4 | 1 | Files | 2 | merged | Scan of the models folder, GGUF metadata with `gguf`, records, `file missing` status; `files`, `files show`, `rename`, `rm` |
| 5 | 1 | Profiles | 2 | merged | TOML profile store; `profile` commands and `list`; `--set` and `--unset` of common flags; profile to `llama-server` arguments |
| 6 | 1 | Hugging Face | 2, 4 | merged | `search`, `repo`, `pull` with `huggingface_hub`: quantization choice, split files, projector, resume, progress, cancel |
| 7 | 1 | Hardware statistics | 2 | merged | CPU, RAM (`psutil`); GPU load, VRAM, temperature, VRAM per process (NVML); ring buffer; rate calculation |
| 8 | 2 | Process manager | 3, 4, 5 | merged | `run`, `stop`, `ps`, `logs`; detached start, health check, free port, log rotation, dead server cleanup, external servers |
| 9 | 2 | TUI shell | 2 to 7 | merged | Textual application, six tabs with placeholder screens, themes, `services.py`, shared widgets (chart, key buttons, dialogs, transfer bar), Pilot test helpers; `tui` command |
| 10 | 3 | Server statistics | 7, 8 | in progress | Prometheus `/metrics` parser, sampler for servers and hardware; `stats`, `stats --watch` |
| 11 | 3 | Dashboard screen | 7, 8, 9, 10 | in progress | Server list, token line chart, hardware sparklines, log panel, Start / Stop / Change profile / View log, list of what is missing on a new machine |
| 12 | 3 | Hugging Face screen | 6, 9 | in progress | Search, repository file list, pull with progress that continues across tabs |
| 13 | 3 | Files screen | 4, 9 | in progress | List, details, rename, remove |
| 14 | 3 | Profiles screen | 5, 8, 9 | in progress | List, form with one field per common flag, suggestions for context size and GPU layers, default, start |
| 15 | 3 | llama.cpp and Settings screens | 3, 9 | in progress | Installs: install, default, remove. Settings: folders, theme |
| 16 | 4 | Integration and release 0.1.0 | all | todo | Manual test with a real `llama-server` on Windows; fixes; final `README.md`; version 0.1.0. Also: the flag catalog checked against a real `llama-server --help`; the progress lines of `llama install` when there are two archives; the confirmation question when the input is the null device on Windows (`core/console.py`) |

Row 11 is built on top of row 10, because the Dashboard reads its token rates from the
sampler of row 10. Merge row 10 first. Row 11 also connects the real server functions to the
TUI (`tui/services/servers.py`).

First usable milestone: after row 8, `llama install`, `pull` and `run` work from the CLI.

## Records during the first build

Until version 0.1.0, the PRs of a wave do not change `ROADMAP.md` or `CHANGELOG.md`, because
PRs that are open at the same time would conflict on the same lines. One records PR after each
wave sets the status of its rows. After 0.1.0 the normal rule applies: each PR updates both
files.

## Deferred

- Run as a service. A later option can register a startup script that starts the default
  profile.
- Source builds of llama.cpp from a commit, a branch or a URL.
- GPU statistics for GPUs that are not NVIDIA.
- VRAM per server process on Windows. NVML does not give it there. Windows has its own
  counter (`GPU Process Memory`, the source of the Task Manager column).
- Cancel of a llama.cpp install from the CLI. The TUI can cancel one.
- Import of `~/.llamallama` data.
