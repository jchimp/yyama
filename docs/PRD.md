# yyama: Product Requirements

Date: 2026-11-30. Author: JPC. Status: approved for build.

This document says what `yyama` must do and how it is built. The original request is in
`SPECS_v0.md`. Where the two differ, this document is correct. The build order is in
`ROADMAP.md`. The code rules are in `CLAUDE.md`.

## 1. Purpose

`yyama` manages [llama.cpp](https://github.com/ggml-org/llama.cpp) on one machine, from a
command line (CLI) and from a text user interface (TUI). A user can go from an empty machine to
a running, OpenAI-compatible `llama-server` in four steps:

1. Install `yyama`.
2. Download a llama.cpp release.
3. Download a model from Hugging Face.
4. Start a profile. Point an agent harness at the URL.

`yyama` is the Python and Textual successor of `llamallama` (TypeScript and Ink). The old
application is the behavior reference. Its source is in `reference/llamallama/` on the
workstation of the author (not in git).

### Terms

- **Install**: one downloaded llama.cpp release for one backend, for example `b6123-cuda`.
- **Backend**: the build type of llama.cpp: `cuda`, `vulkan`, `cpu` or `metal`.
- **File**: one GGUF file in the models folder: a model, a multimodal projector (`mmproj`) or a
  draft model. Each file has a short **alias**.
- **Profile**: a model plus the `llama-server` settings to run it with. A profile is the thing
  that you start and stop.
- **Server**: a running `llama-server` process.
- **External server**: a `llama-server` process that `yyama` did not start.

## 2. Goals and non-goals

### Goals for version 0.1.0

- G1. Every CLI command of section 4 works on Windows 11 and on Linux.
- G2. A TUI with six tabs that does the same work with keys and with the mouse.
- G3. A Dashboard with live charts: tokens per second (prompt and generation), CPU, RAM, VRAM,
  GPU load, GPU temperature.
- G4. The four-step flow of section 1 works from the CLI alone and from the TUI alone.
- G5. No daemon. Servers continue to run when the CLI or the TUI stops.

### Not in version 0.1.0

- Run as a service, start at boot. The `default_profile` setting exists so that a later
  service can use it.
- Builds of llama.cpp from source (a commit, a branch or a URL). Prebuilt releases only.
- GPU statistics for GPUs that are not NVIDIA.
- An import of `~/.llamallama` data.
- A chat prompt. `run` starts a server; it does not open a chat.
- Integration with a specific agent harness. `run` prints the URL and the environment
  variables.

## 3. Main flows

### CLI

```bash
uv tool install yyama
yyama llama install                                   # newest release, backend detected
yyama search "smollm2 135m"
yyama repo bartowski/SmolLM2-135M-Instruct-GGUF       # files and quantizations
yyama pull bartowski/SmolLM2-135M-Instruct-GGUF:Q4_K_M --alias smol
yyama run smol                                        # returns when the model is loaded
yyama ps
yyama stop smol
```

### TUI

`yyama tui`. On a new machine the Dashboard lists what is missing and names the tab for each
step: llama.cpp tab (install), Hugging Face tab (search and pull), Profiles tab (new profile),
then Start. The Dashboard then shows the server and its charts.

## 4. Requirements

### 4.1 llama.cpp installs (`yyama llama ...`)

- `llama install [tag] [--backend <name>] [--force]`: download a prebuilt release from the
  GitHub releases of `ggml-org/llama.cpp`. No tag means the newest release.
- Detect the backend: `cuda` when an NVIDIA GPU is found, then `vulkan`, then `cpu`; `metal`
  on macOS. The user can override it. On Windows a CUDA install also needs the separate CUDA
  runtime archive of the release; download both.
- An install id is `<tag>-<backend>`. Two backends of one release can exist together.
- `llama` or `llama list`: list installs and mark the default. `llama use <id>`: set the
  default. `llama rm <id>`: remove; refuse when a running server uses it.
- The first install becomes the default.
- `GITHUB_TOKEN`, when set, is sent to `api.github.com` only.
- Download to a work folder, then rename, so a failed install leaves no partial install.

### 4.2 Hugging Face (`search`, `repo`, `pull`)

- `search <query>`: GGUF repositories with downloads and likes.
- `repo <user/repo>`: the GGUF files of the repository with size and quantization.
- `pull <user/repo[:QUANT]> [--alias <name>] [--file <name>] [--mmproj <file> | --no-mmproj]`:
  download one model. Resume a partial download. Show progress.
- A model that is split into parts (`-00001-of-00003.gguf`) is pulled as one model.
- When the repository has a projector (`mmproj-*.gguf`), pull it with the model: F16 first,
  then BF16, then F32. Link it to the model record.
- Files go to `models/<user>/<repo>/<file>`. This is a plain folder, not the Hugging Face
  cache.
- `HF_TOKEN`, when set, gives access to gated and private repositories.
- Check the SHA-256 of every downloaded file when Hugging Face gives one. Delete a file
  with a wrong hash.
- Use the `huggingface_hub` library for all of this.

### 4.3 Files (`files ...`)

- `files`: list the GGUF files with alias, size, quantization, context length and source.
- `files show <alias>`, `files rename <alias> <new>`, `files rm <alias>`.
- A scan of the models folder finds files that the user copied in by hand and gives each an
  alias from its file name.
- Read metadata (architecture, context length, layer count, quantization, name) with the
  `gguf` library.
- A record whose file is not found stays in the list with the status `file missing`.
- `files rm` refuses when a profile or a running server uses the file, and names the user.

### 4.4 Profiles (`list`, `profile ...`)

- `list` and `profile list`: the profiles with status running or stopped.
- `profile show|create|edit|rename|rm|default`.
- Fields: model, install, host, port, context size, GPU layers (`auto`, `all` or a number),
  threads, projector, draft model, the common flags, and extra arguments.
- **Common flags.** 23 `llama-server` flags have a typed field of their own. They are in one
  catalog in the code: sampling (`temp`, `top-k`, `top-p`, `min-p`, `repeat-penalty`,
  `presence-penalty`, `seed`), output (`n-predict`, `reasoning`, `reasoning-budget`), chat
  (`jinja`, `alias`), performance (`n-cpu-moe`, `flash-attn`, `cache-type-k`, `cache-type-v`,
  `batch-size`, `ubatch-size`, `parallel`, `load-mode`), draft (`spec-type`,
  `spec-draft-n-max`, `n-gpu-layers-draft`). `profile edit --set temp=0.7`, `--unset temp`.
- **Empty means the default of `llama-server`.** A field that the profile leaves empty is not
  passed. `yyama` keeps no defaults of its own for these settings, so none go stale.
- Everything after `--` on `profile create` is passed to `llama-server` unchanged.
- **Suggestions (new).** When a profile is made, `yyama` reads the GGUF metadata and the free
  VRAM and suggests a context size and a GPU layer setting. A suggestion is shown; the user
  accepts it or not. It is never applied silently.

### 4.5 Servers (`run`, `stop`, `ps`, `logs`)

- `run [profile-or-model] [--port <n>] [--no-wait] [--timeout <s>]`: start `llama-server`
  detached, wait until its health check passes, print the OpenAI-compatible base URL
  (`http://127.0.0.1:8080/v1`) and an environment variable block for PowerShell and for Bash.
- `run` with no name starts the default profile.
- `run <model-alias>` with no profile of that name makes a profile with that name and default
  settings.
- `run` never downloads. When the model is not local, it fails and names `pull`.
- When the profile has no port, use the first free port from `port_range_start` (8080).
- More than one server can run. One server per profile.
- `stop <name>`, `stop --all`.
- `ps`: running servers with PID, port, model, start time.
- `logs <name> [-n <lines>] [-f]`. Server output goes to `logs/<name>.log`. At a server start,
  a log larger than 10 MiB becomes `<name>.log.1`.
- A server whose process has ended is removed from the state at the next command.
- Every server is started with `--metrics`, so token statistics are available.
- **External servers (new).** `ps` and the Dashboard also show `llama-server` processes that
  `yyama` did not start, marked `external`, with PID and port when they can be read.
  `stop --pid <pid>` stops one after a confirmation. `yyama` never stops an external server
  without a question.

### 4.6 Statistics (`stats`)

- `stats [--watch] [--json]`: token rates per server, CPU, RAM, and per GPU: load, VRAM used
  and total, temperature, and VRAM per server process. On Windows, NVML gives no VRAM per
  process (a limit of the Windows display driver model), so that value shows `n/a` there.
- Token rates come from the Prometheus `/metrics` endpoint of `llama-server`: prompt tokens
  per second, generated tokens per second, requests in work.
- Hardware comes from `psutil` and from NVML (`nvidia-ml-py`).
- A value that is not available shows `n/a`. A missing sensor or a machine with no NVIDIA GPU
  is not an error.

### 4.7 Settings (`config ...`)

- `config get [key]`, `config set <key> <value>`, `config unset <key>`.
- Keys: `installs_dir`, `models_dir`, `theme`, `dashboard_layout`, `default_install`,
  `default_profile`, `port_range_start`.
- `dashboard_layout` is `classic` (the default), `log` or `charts`; see section 5.2.
- `config set installs_dir|models_dir` creates the folder and checks that it can write there.
  It refuses the data folder, a folder above it, and a folder that overlaps the other setting.
  It does not move files, unless `--move` is given.
- `config set installs_dir|models_dir <folder> --move` and `config unset ... --move` move the
  files of the records to the new folder, then change the setting. `--dry-run` shows the
  effect and `--yes` skips the question.
  - Only the files of the records move: each GGUF file with all its parts, and the folder of
    each install. Other files in the old folder stay.
  - The order is: copy each file and check its size, write the setting, delete the
    originals. Until the setting is written, the old folder is complete, so a failure or a
    cancel (Ctrl+C) leaves a system that works. Files that were copied already stay in the
    new folder, and the next run does not copy them again.
  - On the same drive a file is renamed, not copied. A failure renames the files back.
  - Merge: a file that is in the new folder already with the same size is not copied, and
    its original is deleted. A file that is there with another size is a conflict: the move
    is refused before it copies anything, and nothing is overwritten.
  - The move is refused while a running server of `yyama` uses one of the files, and when
    the drive of the new folder has too little free space.
  - Records hold paths relative to the folder, and profiles name an alias. So no record and
    no profile changes.
- The Settings tab does the same move. After a change (or an Unset) of a folder, when the old
  folder has files of the records, it asks: Move, Set the folder only, or Cancel. When the
  move cannot be done, the question says why and has no Move. The move runs as a transfer:
  the bar above the footer shows it on every tab, and `Ctrl+X` cancels it. While it runs, no
  pull and no install can start, no server can be started from the TUI, and a move does not
  start while a download runs.

### 4.8 Rules for all commands

- List commands accept `--json`.
- A command that deletes something asks for confirmation. `--yes` skips the question.
  `--dry-run` shows the effect and changes nothing.
- Errors go to stderr with an exit code that is not zero. A message names the next step when
  there is one ("Use `yyama pull` first.").
- `NO_COLOR` turns colors off.

## 5. TUI

Built with Textual. `yyama tui`. Quit leaves the servers running.

### 5.1 Tabs

| Tab | Contents |
|---|---|
| Dashboard | Servers, charts, log, Start / Stop / Change profile / View log |
| Hugging Face | Search, repository file list, pull with progress |
| Files | Local GGUF files: show, rename, remove |
| Profiles | List; form to create and edit; set default; start |
| llama.cpp | Installs: install a release, set default, remove |
| Settings | Folders (with a move of the files), theme, Dashboard layout |

### 5.2 Dashboard layout

```
┌ yyama ───────────────────────────────────────────────────────────────────────┐
│ Dashboard │ Hugging Face │ Files │ Profiles │ llama.cpp │ Settings           │
├──────────────────────────────┬───────────┬───────────┬───────────┬───────────┤
│ Servers                      │ Gen t/s   │ Prompt t/s│ GPU watts │ GPU temp  │
│ ● inkling   :8080  42.1 t/s  │ 42.1      │ 310.5     │ 287 W     │ 71°C      │
│ ○ fast      stopped          │ ▂▃▅▆▅▃▂   │ ▁▁▇▁▁▁▁   │ ▅▆▇▇▆▅▅   │ ▅▅▆▆▆▆▆   │
│ [s] Start [x] Stop [p] [l]   │           │           │           │           │
├──────────────────────────────┴───────┬───┴───────────┴───────────┴───────────┤
│ Tokens per second    gen ─  prompt ─ │ Hardware: RTX 3090    CPU ─  GPU 0 ─  │
│  60 ┤        ╭─╮                     │ 100 ┤     ╭──╮                        │
│  30 ┤   ╭────╯ ╰──╮                  │  50 ┤─────╯  ╰──╮                     │
│   0 ┼───╯         ╰────────          │   0 ┼───────────╰──────               │
│ PID 4412  http://127.0.0.1:8080/v1   │ RAM 41% 26.1/64.0 GiB  ▅▅▅▅▅▆         │
│                                      │ GPU 0 VRAM 76% 18.2/24.0 GiB  ▅▆▇▇    │
├──────────────────────────────────────┴───────────────────────────────────────┤
│ Log: inkling                                                                 │
│ srv  update_slots: ...                                                       │
└──────────────────────────────────────────────────────────────────────────────┘
```

- Three bands. Top: the servers, and four cards (generation rate and prompt rate of the
  selected server, GPU power, GPU temperature), each with its value and a sparkline. Middle:
  the two line charts, with two thirds of the height that is left. Bottom: the log, over the
  full width.
- With more than one GPU, the power card shows the total, the temperature card shows the
  hottest GPU, and the load chart has one line per GPU.
- The token chart and the load chart are line charts with axes (`textual-plotext`). The load
  chart has a fixed scale of 0 to 100%. RAM and VRAM are `Sparkline` widgets with the
  current value as text next to them.
- Chart history is 5 minutes at one sample per second. It exists only while the TUI is open.
- The layout is fluid. Under 100 columns the panels stack: servers, cards, then the token
  chart next to the hardware panel, which shows the CPU and GPU load as sparklines because a
  line chart has no room. Under 34 rows the log is hidden there; `l` shows it.
- The log panel follows the log file of the selected server.
- The drawing above is the layout `classic`. A screen of 100 columns or more has two more
  layouts. The `v` key goes to the next one and stores it as the setting `dashboard_layout`;
  the Settings tab and `config set dashboard_layout` change it too.
  - `log`: no line charts. The top band has the servers and eight cards in two rows of four
    (generation rate, prompt rate, CPU, RAM; GPU load, VRAM, GPU power, GPU temperature). The
    log has the other half of the height. The checklist of a new machine is in the chart
    panel, so this layout does not show it.
  - `charts`: no log panel. The servers and the same eight cards, then the two line charts
    with all the height that is left. The hardware panel shows the load chart only. `l` still
    shows the log on the whole body.
- With more than one GPU, the GPU load card shows the busiest GPU, and the VRAM card shows
  the memory in use of all GPUs over the memory of all GPUs.
- From 100 to 119 columns a card is too narrow for a title such as `GPU watts`: the titles
  are then `Gen`, `Prompt`, `GPU`, `Watts` and `Temp`.
- Under 100 columns the panels stack in the same way for every layout.

### 5.3 Behavior

- Tabs change with the keys `1` to `6`, `]` and `[`, and a mouse click. The Tab key moves
  the focus between fields, as in every Textual application. While a text field has the
  focus, these keys type into it; `Esc` leaves the field.
- The Hugging Face tab puts the cursor in its search field when it opens. A letter typed in
  one of its lists goes to the search field as the start of a new search.
- A tab with a list puts the details of the selected row below the list, at the full width.
- Every action has a key and a button that the mouse can click. `?` shows the keys of the
  current screen. The command palette of Textual lists all actions.
- A download continues when the user changes tabs. Every tab shows that it runs, with a
  spinner and its name. Its own tab shows the progress.
- Themes `dark` (default) and `light`. A change in Settings applies at once.
- Color is never the only sign of a state: running, stopped and external also differ by
  symbol and by text.
- Network work, downloads and sampling run in Textual workers. The interface never blocks.
- The profile form has one field per common flag, grouped (Sampling, Output, Chat,
  Performance, Draft), with the help line of the flag. An empty field shows `(default)`.
- `--ascii` on `yyama tui` replaces the box and chart characters for fonts that lack them.

## 6. Architecture

### 6.1 Stack

| Purpose | Library |
|---|---|
| Language | Python 3.12 or later |
| TUI | `textual`, `textual-plotext` |
| CLI | `typer` |
| Data validation | `pydantic` |
| Hugging Face | `huggingface_hub` |
| GGUF metadata | `gguf` |
| Hardware | `psutil`, `nvidia-ml-py` |
| HTTP (GitHub, `llama-server`) | `httpx` |
| File lock | `filelock` |
| TOML | `tomllib` (read), `tomli-w` (write) |
| Tools | `uv`, `ruff`, `pyright`, `pytest`, `pytest-asyncio` |

### 6.2 Package layout

```
src/yyama/
  cli.py            Typer application. Calls register() of each feature.
  core/             Shared contracts. Feature folders import from here.
    paths.py          Data folder and all paths in it.
    schemas.py        Pydantic models: Install, ModelFile, Profile, RunningServer, Config.
    store.py          Locked JSON stores and TOML profile and config files.
    flags.py          Catalog of the common llama-server flags.
    errors.py         YyamaError: an error with a message for the user.
    console.py        Output, tables, JSON output, confirmation, dry-run.
    process.py        Run a child process with a time limit.
  installer/        4.1
  hf/               4.2
  files/            4.3
  profiles/         4.4
  server/           4.5
  metrics/          4.6
  config/           4.7
  tui/              5
    app.py            Application, tabs, theme.
    services/         One object that gives the screens all outside-world functions.
                      One module per feature.
    transfers.py      Downloads in work. They continue when the tab changes.
    widgets/          Shared widgets: chart, key buttons, dialogs, transfer bar.
    screens/          One module or folder per tab.
tests/              Same folder names as src/yyama.
```

Rules that keep parallel work possible:

- A feature folder has `commands.py` with `register(app)`. The command functions are thin:
  parse, call a plain function, print. The TUI calls the same plain functions.
- A feature imports from `core/` and from the features that it depends on (section 6.5). It
  does not import from `tui/`.
- `textual` is imported only inside `tui/`. `yyama --help` must not load it.

### 6.3 Data folder

`~/.yyama/`. The environment variable `YYAMA_HOME` moves it. Tests always set it to a
temporary folder.

| Path | Contents | Format |
|---|---|---|
| `config.toml` | User settings | TOML |
| `profiles/<name>.toml` | One file per profile | TOML |
| `installs.json` | Records of installs | JSON |
| `models.json` | Records of files | JSON |
| `state.json` | Running servers | JSON |
| `bin/<install-id>/` | llama.cpp installs (or `installs_dir`) | |
| `models/<user>/<repo>/` | GGUF files (or `models_dir`) | |
| `logs/<name>.log` | Server output | |

- TOML for files that a user can edit by hand. JSON for records that only `yyama` writes.
- Paths in the records are relative to the installs folder or the models folder, so the
  folders can move.
- Every change to a JSON record goes through one `update()` function that locks the file, so
  two commands at the same time do not lose a change.

### 6.4 Process model

- No daemon. `run` starts `llama-server` detached from the terminal (on Windows: a new
  process group and no console window; on Linux: a new session), with its output sent to the
  log file. PID and port go to `state.json`.
- The CLI and the TUI read `state.json` and check that each PID is alive and is a
  `llama-server` (PID numbers are used again by the operating system).
- The TUI reads the log from the file. It does not own the server process.
- Stop: ask the process to end; after a time limit, kill it.

### 6.5 Dependencies between features

```
core ── installer ──┐
     ── files ── hf │
     ── profiles ───┼── server ── metrics (server part) ── tui
     ── metrics (hardware part) ─────────────────────────┘
     ── config
```

One exception: `files`, `installer`, `profiles` and `config` import `server/liveness.py`, to
know which servers really run. That module imports only `core`, so there is no import loop.

`config/move.py` (the move of the files to a new folder) also imports `files`, for the parts
of a model and the text of a size. No feature imports `config/move.py`.

### 6.6 Tests

- `pytest`. No network and no real process start in unit tests: a function gets its HTTP
  client, its spawn function and its clock as parameters, and a test gives it fakes.
- One Textual Pilot test per screen at least: the screen opens with fake services, and its
  main action works.
- The check before each pull request: `ruff check`, `ruff format --check`, `pyright`,
  `pytest`. There is no CI.

## 7. Differences from llamallama

| Subject | llamallama | yyama |
|---|---|---|
| Language, TUI | TypeScript, Ink | Python, Textual |
| Install | `npm install -g` | `uv tool install` |
| Hugging Face client | Own code | `huggingface_hub` |
| GGUF parser | Own code | `gguf` |
| GPU statistics | Text of `nvidia-smi` | NVML. GPU temperature and power also on Windows. VRAM per process on Linux only. |
| Charts | Block characters | Line chart with axes, and sparklines |
| Profile and config files | JSON | TOML |
| Profile suggestions | None | Context size and GPU layers from GGUF metadata and free VRAM |
| External servers | Not seen | Shown in `ps` and on the Dashboard |
| Widgets, mouse, themes | Own code | From Textual |

Kept without change: the command names, no daemon, `run` never downloads, empty profile
field means the `llama-server` default, relative paths in records, confirmation and
`--dry-run` on every delete.

## 8. Risks

- **Cancel and resume of a download.** Solved in the Hugging Face phase, with a cost.
  `hf_hub_download`, the usual function of `huggingface_hub`, cannot be cancelled and does
  not resume. `yyama` uses the lower-level functions `get_hf_file_metadata` and `http_get`
  of the same library and keeps its own partial file. `http_get` is not in the top-level
  list of the library, so a library update can move it; a test fails when that happens.
- **llama.cpp changes.** Release asset names and flag names change between releases. The
  asset rules and the flag catalog each name the release that they were checked against.
- **Linux is not the build machine.** The author tests Linux by hand after each wave.

## 9. Done for version 0.1.0

1. On the Windows workstation (RTX 3090), the four-step flow of section 1 works from the CLI
   alone, with a real download and a real `llama-server`.
2. The same flow works from the TUI alone.
3. The Dashboard charts move while a request is in work, and the values agree with
   `nvidia-smi` and Task Manager.
4. `yyama tui` quits and the server continues; a new `yyama tui` shows it again.
5. The check of section 6.6 passes.
6. The same flow passes a manual test on one Linux server.
