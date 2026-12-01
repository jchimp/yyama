# yyama

Manage [llama.cpp](https://github.com/ggml-org/llama.cpp) from a CLI and a TUI: download
llama.cpp, pull models from Hugging Face, keep settings in profiles, start and stop
`llama-server`, and watch token rates and hardware use in live charts.

**Status: in development. There is no usable release.** This file describes version 0.1.0 as
it is planned. `ROADMAP.md` shows which parts exist. The requirements are in `docs/PRD.md`.

`yyama` is the Python and [Textual](https://textual.textualize.io/) successor of `llamallama`.

## Requirements

- Python 3.12 or later, and [uv](https://docs.astral.sh/uv/).
- Windows 10 or later, or Linux. macOS is not tested.
- For GPU statistics: an NVIDIA GPU with its driver.

## Install

```bash
uv tool install yyama
```

From a clone of this repository:

```bash
uv tool install .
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
   second, CPU, RAM, VRAM, GPU load and GPU temperature.

Every action has a key and a button for the mouse. `?` shows the keys of the current screen.
Quit leaves the servers running.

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
| `config get`, `config set <key> <value>`, `config unset <key>` | Folders and theme |
| `tui` | Open the TUI |

List commands accept `--json`. Commands that delete something ask for confirmation; `--yes`
skips the question and `--dry-run` shows the effect and changes nothing.

## Where data is stored

Everything is in `~/.yyama/` (on Windows: `C:\Users\<you>\.yyama\`). The folders of the
llama.cpp installs and of the GGUF files can be moved with `yyama config set installs_dir`
and `yyama config set models_dir`. You can copy `.gguf` files into the models folder by hand;
`yyama files` finds them.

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

## Development

```bash
uv sync
uv run yyama --help
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
```

Project decisions and code rules are in `CLAUDE.md`. The build plan is in `ROADMAP.md`.
