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
| 10 | 3 | Server statistics | 7, 8 | merged | Prometheus `/metrics` parser, sampler for servers and hardware; `stats`, `stats --watch` |
| 11 | 3 | Dashboard screen | 7, 8, 9, 10 | merged | Server list, token line chart, hardware sparklines, log panel, Start / Stop / Change profile / View log, list of what is missing on a new machine |
| 12 | 3 | Hugging Face screen | 6, 9 | merged | Search, repository file list, pull with progress that continues across tabs |
| 13 | 3 | Files screen | 4, 9 | merged | List, details, rename, remove |
| 14 | 3 | Profiles screen | 5, 8, 9 | merged | List, form with one field per common flag, suggestions for context size and GPU layers, default, start |
| 15 | 3 | llama.cpp and Settings screens | 3, 9 | merged | Installs: install, default, remove. Settings: folders, theme |
| 16 | 4 | Integration and release 0.1.0 | all | merged | Manual test with a real `llama-server` on Windows; fixes; final `README.md`; version 0.1.0. Also: the flag catalog checked against a real `llama-server --help`; the progress lines of `llama install` when there are two archives; the confirmation question when the input is the null device on Windows (`core/console.py`) |

Row 11 is built on top of row 10, because the Dashboard reads its token rates from the
sampler of row 10. Merge row 10 first. Row 11 also connects the real server functions to the
TUI (`tui/services/servers.py`).

First usable milestone: after row 8, `llama install`, `pull` and `run` work from the CLI.

## Row 16: list of work

Found in the reviews of waves 1 to 3. One pull request per line or small group.

| Kind | Item | Status |
|---|---|---|
| Speed | The CLI and the TUI start slowly: every command imports all features | merged (#20) |
| Bug | The Dashboard can stop at start when a GPU sample comes before its charts exist | merged (#19) |
| Bug | A TUI background worker that is cancelled before it starts never reports back | merged (#21) |
| Bug | `docs/TUI.md` gives an ASCII style rule that the style test refuses | merged (#21) |
| Bug | Ctrl+X does not cancel a download while the cursor is in a text field | merged (#21) |
| Bug | The footer does not fit at 80 columns | merged (#21) |
| Bug | The Settings tab reads its settings twice when it opens | merged (#21) |
| Bug | An installer test fails once in a while: the test archives contained the time | merged (#22) |
| Bug | A confirmation question is asked when the input is the null device on Windows | merged (#23) |
| Polish | The progress lines of `llama install` are mixed when there are two archives | merged (#23) |
| Check | The flag catalog against `llama-server --help`: two limits corrected | merged (#23) |
| Check | VRAM used was 0.3 GiB above `nvidia-smi`: the old NVML call counts reserved memory | merged (#23) |
| Polish | Narrow details panels and cut names on four tabs; a possible stop on the llama.cpp tab | merged (#24) |
| Speed | The test suite: 226 s to 161 s, and two flaky tests fixed | merged (#25) |
| Change | New Dashboard layout: cards (token rates, GPU watts, GPU temperature), a CPU and GPU load line chart, the log over the full width at the bottom | merged (#27) |
| Polish | Scroll bars and drop-down arrows are not ASCII in `--ascii` mode (drawn by Textual) | merged (#28) |
| Test | Manual checks of every screen in Windows Terminal, by the author | done |
| Test | One run of the whole flow on a Linux server, by the author | todo, after 0.1.0 |
| Release | Final `README.md`, version 0.1.0, changelog section, release script settings and docs | merged (#29) |
| Change | The transfer bar shows a spinner and `Downloading <name>...` only; the full progress stays on its tab | merged (#30) |
| Change | Details below the list on the llama.cpp, Profiles and Files tabs; the Hugging Face tab focuses the search field, and a letter typed in a list goes there | merged (#31) |
| Docs | Records and docs for #30 and #31: PRD 5.3, README | merged (#32) |
| Change | Two more Dashboard layouts for a wide screen, `log` and `charts`, with eight cards (adds CPU, RAM, GPU load, VRAM); the `v` key and the setting `dashboard_layout` | merged (#33) |
| Feature | Move the files of the records to a new installs or models folder: `config set <folder key> <folder> --move`, with merge, `--dry-run` and `--yes` | merged (#34) |
| Feature | The same move from the Settings tab: a question after a folder change (Move, Set the folder only, Cancel), the move as a transfer that runs alone, `Ctrl+X` cancels | merged (#35) |
| Bug | Empty lines in the details of the Files tab (a full-row field got the height of wrapped text), and in the details of an unreadable profile | merged (#36) |
| Docs | `docs/PROGRESS.md` and `docs/HANDOFF.md`: the state after 0.1.1 and the open work list of the senior review of 2026-12-17 | merged (#37) |
| Docs | Stale records: the README names version 0.1.0 (now 0.1.1); the rows of #36 and #37 say "open" | open (#39) |
| Bug | A fresh install can get a new Typer, Textual or `huggingface_hub` that breaks the program: upper version limits for the three in `pyproject.toml` | open (#38) |
| Bug | TUI tests fail once in a while on a machine under load: the `open_tab` helpers of the Profiles and llama.cpp tests read the table before the screen has composed it | open (#41) |
| Bug | With `HTTP_PROXY` set, the health and metrics requests to a local server go to the proxy: `run` reports "not ready" for a server that works | open (#40) |
| Polish | `llama install` does not say when a release archive has no SHA-256 digest, so only its size was checked | open (#45) |
| Docs | README: a server log is rotated only at a start, so the log of a server that runs for a long time has no size limit | open (#44) |
| Test | CI: a GitHub Actions workflow runs the check on Ubuntu and Windows for each pull request; two tests that depended on the terminal of the workstation corrected | open (#43) |
| Bug | `llama install --force` replaces an install that a running server uses; on Linux yyama then loses the record of that server | open (#42) |
| Bug | TUI tests fail once in a while on a machine under load, also with an error from the Files screen: a test read a widget of a new screen before the screen had composed it. The test pilot now waits for the screen after each key | open (#48) |
| Feature | A format version (`schema_version`) for the record files, the config and the profiles: a file of a newer yyama gives "upgrade", not "fix or remove the file"; the key is written only from version 2 on | open (#47) |
| Docs | Stale records: the README names version 0.1.0 (now 0.1.1); the rows of #36 and #37 say "open" | merged (#39) |
| Bug | A fresh install can get a new Typer, Textual or `huggingface_hub` that breaks the program: upper version limits for the three in `pyproject.toml` | merged (#38) |
| Bug | TUI tests fail once in a while on a machine under load: the `open_tab` helpers of the Profiles and llama.cpp tests read the table before the screen has composed it | merged (#41) |
| Bug | With `HTTP_PROXY` set, the health and metrics requests to a local server go to the proxy: `run` reports "not ready" for a server that works | merged (#40) |
| Polish | `llama install` does not say when a release archive has no SHA-256 digest, so only its size was checked | merged (#45) |
| Docs | README: a server log is rotated only at a start, so the log of a server that runs for a long time has no size limit | merged (#44) |
| Test | CI: a GitHub Actions workflow runs the check on Ubuntu and Windows for each pull request; two tests that depended on the terminal of the workstation corrected | merged (#43) |
| Bug | `llama install --force` replaces an install that a running server uses; on Linux yyama then loses the record of that server | merged (#42) |
| Docs | The answers to the open questions of the handoff; the README says that macOS is not supported; `docs/HANDOFF.md` and `docs/PROGRESS.md` after the pull requests of the review list | open (#46) |

Open decisions for the author:

- The footer shows only the keys that have no button (`q Quit`, `? Help`, the palette). Keep
  it, or show the two or three most important keys of each tab.
- A path that is cut in the middle shows its full text only in the tooltip. Add a key that
  shows or copies it, or not.
- Run the tests in parallel with `pytest-xdist` (3 to 4 times faster). One file-lock test
  must be made independent of load first.
- The suite is 7 to 10 times slower in its file work in some periods. A scan exclusion or a
  Dev Drive for the temp folder of the tests is the likely fix; both are system settings.

Later, when llama.cpp removes them: `--n-gpu-layers-draft` and `--model-draft` are alias
names now (new names `--spec-draft-ngl` and `--spec-draft-model`).

## Records during the first build

Until version 0.1.0, the PRs of a wave did not change `ROADMAP.md` or `CHANGELOG.md`, because
PRs that are open at the same time would conflict on the same lines. One records PR after each
wave set the status of its rows. From 0.1.0 on, each PR updates both files. Releases are cut
with `scripts/release.ps1` (see `scripts/RELEASE.md`).

## Deferred

- Run as a service. A later option can register a startup script that starts the default
  profile.
- Source builds of llama.cpp from a commit, a branch or a URL.
- GPU statistics for GPUs that are not NVIDIA.
- VRAM per server process on Windows. NVML does not give it there. Windows has its own
  counter (`GPU Process Memory`, the source of the Task Manager column).
- Cancel of a llama.cpp install from the CLI. The TUI can cancel one.
- Import of `~/.llamallama` data.
