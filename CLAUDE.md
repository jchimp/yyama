# yyama

CLI and TUI to manage llama.cpp: installs, GGUF files, profiles and running `llama-server`
processes. Python and Textual.

- Requirements and architecture: `docs/PRD.md`. Read it before you write code.
- What `core/` gives a feature: `docs/CONTRACTS.md`. How to write a TUI screen: `docs/TUI.md`.
- Build plan and status: `ROADMAP.md`.
- Original request: `SPECS_v0.md`. `docs/PRD.md` overrides it.
- Behavior reference: the TypeScript application `llamallama`, in `reference/llamallama/` of
  the main checkout. The folder is not in git, so a worktree does not have it. When the PRD
  does not answer a question of behavior, do what the reference does and say so in the PR.

## Commands

Run from the repository root.

- `uv sync`: install the dependencies into `.venv`.
- `uv run yyama <args>`: run the CLI from source.
- The check, which must pass before a PR is opened:
  `uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -n auto`
  `-n auto` runs the tests in parallel (`pytest-xdist`), one process per CPU core: about 1
  minute, where the serial run takes 4 minutes or more. Leave it out to run one test or to
  debug. A test must not depend on another test or on a fixed port or file outside
  `tmp_path`, or the parallel run fails now and then.

Development uses Python 3.12, the oldest version that the project supports
(`.python-version`), so the check finds code that needs a newer one.

CI: `.github/workflows/check.yml` runs the check on Ubuntu and on Windows for each pull
request and for each push to `main`. Run the check on the Windows workstation before the PR
too. The Ubuntu job is the only run of the tests on Linux, so do not write code that only
one of the two can run, and read its result before a merge.

The repository is in a Dropbox folder. `.venv` must have the Dropbox ignore mark, or the sync
slows every command. In workstation PowerShell, after the folder exists:
`Set-Content -Path .venv -Stream com.dropbox.ignored -Value 1`

## Records to keep current

- `ROADMAP.md`: one row per PR, with its status, and the deferred items.
- `CHANGELOG.md`: what changed for the user, under `## Unreleased`. Follow the rules at its
  top exactly.
- Update both in the same PR as the work.
- Releases: `scripts/release.ps1`, as `scripts/RELEASE.md` describes. Do not edit
  `release.ps1`; it is a copy of a template. Its settings are in `release.settings.psd1`.

## Decisions

- **Commands.** `run <profile-or-model>` starts a server and returns; it is not a chat.
  `stop`, `ps` (running servers), `list` (profiles), `files` (local GGUF files), `logs`,
  `pull`, `search`, `repo`, `llama install|list|use|rm`, `profile ...`, `config ...`, `stats`,
  `tui`. There is no `start` command.
- **`run` never downloads.** When the model is not local, `run` fails and names `pull`.
- **No daemon.** `llama-server` is started detached; PID and port are in `state.json`. The TUI
  reads the same file. Quit of the TUI leaves the servers running.
- **No defaults of our own for `llama-server` settings.** An empty profile field is not
  passed.
- **llama.cpp installs.** Prebuilt GitHub release binaries only. No source builds.
- **Hardware statistics.** NVIDIA only for the GPU, through NVML. Show `n/a` for a value that
  is not available. A missing sensor is never an error.
- **External servers.** A `llama-server` that `yyama` did not start is shown, and is never
  stopped without a question.
- **Service.** Out of scope.

## Structure

`src/yyama/` with one folder per feature; see section 6.2 of the PRD.

- Shared types and schemas are in `core/`. A feature imports them and does not define them
  again.
- A feature folder has `commands.py` with `register(app: typer.Typer) -> None`. `cli.py`
  calls them. A command function parses, calls a plain function, and prints. Keep logic out of
  it so that the TUI can call the same plain function.
- A feature imports from `core/` and from the features that it depends on (PRD 6.5), never
  from `tui/`.
- `textual` is imported only inside `tui/`. A test fails when `import yyama.cli` loads it.
- All paths come from `core/paths.py`. Do not build a path under the data folder by hand.
- Read and write `installs.json`, `models.json` and `state.json` only through the stores in
  `core/store.py`, and change them only with `update()`, which locks the file.
- Paths stored in records are relative to the installs folder or the models folder.
- `pyproject.toml` already lists every dependency of the PRD. A PR that needs one more says
  why in its description.

## TUI

Textual, in `src/yyama/tui/`.

- One module or folder per tab under `tui/screens/`.
- A screen gets every outside-world function from the services object (`tui/services/`, one module per feature), so
  a test can render it with fake data. A screen does not import a feature module directly.
- Slow work (network, download, sampling, file scan) runs in a Textual worker.
- State that must live longer than a screen (a download in work) is in the application or in
  the services, not in the screen.
- Layout and color are in Textual CSS (`.tcss`) with theme variables. Do not write a color
  value in Python code. Color is never the only sign of a state.
- Use the shared widgets of `tui/widgets/`. Do not copy one into a screen.

## Code rules

- Python 3.12. Type hints on every function signature. `pyright` must pass; do not use `Any`
  to make an error go away.
- Parse unknown data (files, HTTP responses) with Pydantic before use.
- `pathlib.Path`, not `os.path`. f-strings. Line length 100. Docstrings in Google style on
  public functions.
- Functions and dataclasses before classes with behavior. Composition before inheritance.
- No network and no real process start in unit tests. A function gets its HTTP client, its
  spawn function and its clock as parameters. Tests set `YYAMA_HOME` to a temporary folder and
  never touch the real one.
- Do not write placeholder data into a feature. Fake data is for tests only.
- A command that deletes something asks for confirmation, with `--yes` to skip and `--dry-run`
  to show the effect.
- Raise `YyamaError` for an error that the user can act on. `cli.py` prints it to stderr and
  exits with a code that is not zero. Do not swallow errors.
- Comments explain why, not what.

## Git

- Never commit to `main`. One branch and one PR per row of `ROADMAP.md`. The author merges.
- Commit messages: imperative mood, proper case, with a period.
- No session links and no AI attribution in commits or PR bodies.
