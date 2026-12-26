# yyama

Run local models with [llama.cpp](https://github.com/ggml-org/llama.cpp) from a CLI and a TUI.
yyama downloads llama.cpp, pulls GGUF models from Hugging Face, keeps the `llama-server`
settings of each model in a profile, starts and stops servers, and shows token rates and
hardware use in live charts.

![The yyama Dashboard: a running server, token rate and GPU cards, charts of tokens per second
and of CPU and GPU load, and the server log](assets/screenshot-01.png)

## Features

- **llama.cpp installs.** Download prebuilt llama.cpp releases from GitHub. The backend (CUDA,
  Vulkan, CPU, Metal) is detected. Keep more than one install and choose the default.
- **Models.** Search Hugging Face, see the quantizations of a repository, and pull one. A
  pull continues after a stop, checks the SHA-256 of each file, and also gets the projector
  file of a vision model.
- **Profiles.** A model plus its `llama-server` settings, saved under a short name. A setting
  that you leave empty is not passed, so `llama-server` uses its own default.
- **Servers.** `run` starts `llama-server` in the background and returns when the model is
  loaded. The server keeps running after the terminal or the TUI closes. Servers that yyama
  did not start are shown too.
- **Statistics.** Generation and prompt tokens per second, CPU, RAM, and for NVIDIA GPUs the
  load, VRAM, power and temperature.
- **TUI.** Six tabs: Dashboard, Hugging Face, Files, Profiles, llama.cpp, Settings. Every
  action has a key and a button. `yyama tui --ascii` draws with ASCII characters only.

## Status

The current release is version 0.1.1.

- Windows 11: tested by hand, with an NVIDIA GPU.
<<<<<<< HEAD
- Linux: not yet tested by hand. The test suite runs on Windows only; there is no CI.
- macOS: not supported.
=======
- Linux: not yet tested by hand. The test suite runs on Ubuntu and on Windows for each pull
  request (GitHub Actions).
- macOS: not tested.
>>>>>>> main

## Requirements

- [uv](https://docs.astral.sh/uv/) and Git. uv installs Python 3.12 or later when none is found.
- Windows 10 or later, or Linux.
- For GPU statistics: an NVIDIA GPU with its driver. Without one, the GPU values show `n/a`.

## Install

```bash
uv tool install git+https://github.com/jchimp/yyama
```

To install one release, add its tag: `git+https://github.com/jchimp/yyama@v0.1.1`. The wheel
of each release is also on the [releases page](https://github.com/jchimp/yyama/releases).

Update and remove:

```bash
uv tool upgrade yyama
uv tool uninstall yyama
```

## Quickstart with the CLI

```bash
# 1. Download a prebuilt llama.cpp release. The backend (CUDA, Vulkan, CPU) is detected.
yyama llama install

# 2. Find a model and its quantizations.
yyama search "smollm2 135m"
yyama repo bartowski/SmolLM2-135M-Instruct-GGUF

# 3. Download one quantization and give it a short alias.
yyama pull bartowski/SmolLM2-135M-Instruct-GGUF:Q4_K_M --alias smol

# 4. Start a server. The command returns when the model is loaded; the server keeps running.
yyama run smol
```

`run` prints the OpenAI-compatible URL, for example `http://127.0.0.1:8080/v1`, and a block of
environment variables for PowerShell and for Bash. Point your agent harness at that URL.

```bash
yyama ps            # running servers
yyama logs smol     # last lines of the server log
yyama stats         # token rates, CPU, RAM, GPU
yyama stop smol
```

## Quickstart with the TUI

```bash
yyama tui
```

On a new machine the Dashboard lists what is missing and names the tab for each step:

1. Tab **llama.cpp**: install the newest release.
2. Tab **Hugging Face**: search, open a repository, select a file, pull it.
3. Tab **Profiles**: create a profile for the model.
4. Start the profile. The **Dashboard** shows the server, its log and its charts: tokens per
   second, CPU, RAM, VRAM, GPU load and GPU temperature. On a screen of 100 columns or more,
   `v` changes the layout: `classic`, `log` (cards and a log on half of the height) or
   `charts` (cards and charts, no log panel).

Every action has a key and a button for the mouse. `?` shows the keys of the current screen.
Quit leaves the servers running. On the Hugging Face tab the cursor starts in the search
field: press `Esc` to leave it, so that `q` and the tab keys work again.

## Profiles

A profile is a model plus the `llama-server` settings to run it with.

```bash
yyama profile create fast --model smol --ctx-size 8192 --gpu-layers all -- --jinja
yyama profile show fast        # also prints the llama-server arguments
yyama profile edit fast --set temp=0.7 --set top-p=0.9
yyama profile default fast     # 'yyama run' with no name starts this profile
yyama run fast
```

A setting that a profile leaves empty is not passed, so `llama-server` uses its own default.
Everything after `--` goes to `llama-server` unchanged.

## Commands

| Command | Purpose |
|---|---|
| `llama install [tag] [--backend <name>]`, `llama list`, `llama use <id>`, `llama rm <id>` | Manage llama.cpp installs |
| `search <query>`, `repo <user/repo>` | Look at Hugging Face |
| `pull <user/repo[:QUANT]> [--alias <name>]` | Download a model, and its projector when the repository has one |
| `list` | List the profiles, with running or stopped |
| `files`, `files show`, `files rename`, `files rm` | Manage the local GGUF files |
| `profile list`, `show`, `create`, `edit`, `rename`, `rm`, `default` | Manage profiles |
| `run [profile-or-model]`, `stop <name>`, `stop --all` | Start and stop servers |
| `ps`, `logs <name> [-f]`, `stats [--watch]` | Look at running servers |
| `config get`, `config set <key> <value>`, `config unset <key>` | Folders, theme and Dashboard layout |
| `config set models_dir <folder> --move` (also `installs_dir`) | Move the GGUF files or the installs to a new folder, then use it |
| `tui` | Open the TUI |

List commands accept `--json`. Commands that delete something ask for confirmation; `--yes`
skips the question and `--dry-run` shows the effect and changes nothing.

## Where data is stored

Everything is in `~/.yyama/` (on Windows: `C:\Users\<you>\.yyama\`). The folders of the
llama.cpp installs and of the GGUF files can be moved with `yyama config set installs_dir`
and `yyama config set models_dir`. You can copy `.gguf` files into the models folder by hand;
`yyama files` finds them.

The log of a server is `~/.yyama/logs/<name>.log`. When a server starts and its log is
larger than 10 MiB, the log becomes `<name>.log.1` (which replaces the one before) and a new
log starts. The size is checked only at a start.

## Environment variables

| Variable | Purpose |
|---|---|
| `YYAMA_HOME` | Use another data folder |
| `HF_TOKEN` | Hugging Face access token, for gated or private repositories |
| `GITHUB_TOKEN` | Raises the GitHub API rate limit for `llama install` |
| `NO_COLOR` | Turn off colors |

## Limits

- GPU statistics are for NVIDIA only.
- llama.cpp installs are prebuilt release binaries. There is no build from source.
- `run` does not download a model. Use `pull` first.
- There is no background service and no start at boot.
- The log of a server that runs for a long time grows without a limit, because the size is
  checked only at a start. `llama-server` writes some lines for each request. To start a new
  log, stop the server and run it again.

## Development

```bash
git clone https://github.com/jchimp/yyama
cd yyama
uv sync
uv run yyama --help
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
```

How to build and release: `scripts/BUILD.md` and `scripts/RELEASE.md`.

## License

MIT. See `LICENSE`.
