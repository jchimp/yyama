# Changelog

All notable changes to this project are recorded in this file.

The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), except for
the version headings, which the release script writes. The versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Rules for this file (release scripts read it, so keep the structure exact):

- New entries go under `## Unreleased`, in one of these groups, in this order:
  `### Added`, `### Changed`, `### Deprecated`, `### Removed`, `### Fixed`, `### Security`.
- One bullet per change that a user can see. Write what changed for the user, not how the
  code changed. End the bullet with the pull request number in parentheses.
- Do not write a version heading by hand. `scripts/release.ps1 -Version X.Y.Z -Apply` turns
  the `## Unreleased` heading into `## X.Y.Z (YYYY-MM-DD)` and adds a new empty
  `## Unreleased` above it. The section of the version becomes the text of the GitHub
  release (see `scripts/RELEASE.md`).
- Each pull request adds its own bullets under `## Unreleased`.

## Unreleased

## 0.1.6 (2026-12-26)

### Changed

- A data file that a newer yyama wrote in a newer format (`installs.json`, `models.json`,
  `state.json`, `config.toml` or a profile) now gives the message "was written by a newer
  yyama" with the advice to upgrade. The files of this version have no format number and
  are the same as before, so yyama 0.1.1 can still read them. (#47)
- `llama install` prints a warning when GitHub gives no SHA-256 digest for an archive (old
  releases), because then only the size of the download was checked. (#45)

### Fixed

- A new install no longer takes a version of Typer, Textual or `huggingface_hub` that
  yyama was not tested with. Before, a new release of one of them could stop every
  command of a fresh install. The limits are Typer below 0.30, Textual below 9 and
  `huggingface_hub` below 3. (#38)
- With a proxy set (`HTTP_PROXY`, `ALL_PROXY` or the system proxy of Windows), `run` no
  longer waits for the full time limit and then reports that a working server was not ready,
  `ps` no longer shows it as `not responding`, and the Dashboard and `stats` show the token
  rates. The requests to a local server now go to the server and not to the proxy. (#40)
- `llama install --force` is refused while a running server uses the install, with the same
  message as `llama rm`, and before the download starts. Before, on Linux the install was
  replaced, the server ran on, and `ps` showed it as `(external)`, so `stop <name>` did not
  find it. The Install dialog of the TUI has the same check. (#42)

## 0.1.1 (2026-12-06)

### Added

- The Dashboard has two more layouts for a screen of 100 columns or more. `log` shows eight
  cards (token rates, CPU, RAM, GPU load, VRAM, GPU watts, GPU temperature) and the log on
  half of the height. `charts` shows the eight cards and the line charts, with no log panel;
  `l` still shows the log. Press `v` on the Dashboard to go to the next layout. The choice is
  stored as the setting `dashboard_layout`, which the Settings tab and
  `config set dashboard_layout classic|log|charts` also change. (#33)
- `config set models_dir <folder> --move` and `config set installs_dir <folder> --move` move
  the GGUF files or the llama.cpp installs to the new folder and then use it.
  `config unset ... --move` moves them back to the default folder. A file that is in the new
  folder already with the same size is not copied again; a file with another size stops the
  move before anything is copied. `--dry-run` shows what would move. The move is refused
  while a running server uses one of the files. (#34)
- The Settings tab asks after a change of the installs folder or the models folder, when the
  old folder has files: Move, Set the folder only, or Cancel. A move shows in the bar above
  the footer on every tab, and `Ctrl+X` cancels it; the setting then stays as it was. No
  download and no server start is possible while a move runs. (#35)

### Changed

- From 100 to 119 columns the Dashboard cards have short titles (`Gen`, `Prompt`, `Watts`,
  `Temp`), because `GPU watts` and `GPU temp` were both cut to `GPU ...` there. (#33)

- The bar above the footer shows a spinner and a short message (`Downloading smol...`) while
  a download runs, not the full progress and a Cancel button. The Hugging Face and llama.cpp
  tabs still show the full progress. `Ctrl+X` cancels. (#30)
- The llama.cpp, Profiles and Files tabs show the details of the selected row in a frame
  below the list, at every width. The list uses the full width, so long file names fit. The
  Files details show two fields to a row. (#31)
- The Hugging Face tab puts the cursor in the search field when it opens, and a letter typed
  in a list starts a new search, so a typed `q` no longer quits. Press Esc to use the tab keys
  (`1` to `6`) there. (#31)

### Fixed

- The details of a file on the Files tab had two or three empty lines under the path and
  under the source. Each field now takes one line. The details of a profile file that
  cannot be read have no empty lines. (#36)

## 0.1.0 (2026-12-05)

### Added

- `config get`, `config set` and `config unset` for the folders of the installs and the
  models, the theme, the default install, the default profile and the first port. (#2)
- `profile list`, `show`, `create`, `edit`, `rename`, `rm` and `default`, and `list`, to
  keep a model and its `llama-server` settings as a profile. (#4)
- `files`, `files show`, `files rename` and `files rm` for the local GGUF files. `files`
  finds files that you copied into the models folder. (#5)
- `llama install`, `llama list`, `llama use` and `llama rm` to download and manage
  prebuilt llama.cpp releases. The backend (CUDA, Vulkan, CPU, Metal) is detected. (#6)
- `search`, `repo` and `pull` to find and download GGUF models from Hugging Face. A pull
  can be cancelled with Ctrl+C and continues from the partial file the next time. The
  SHA-256 of each file is checked. (#7)
- `run`, `stop`, `ps` and `logs` to start, stop and look at `llama-server`. A server
  continues to run after the terminal closes. `ps` also shows servers that yyama did not
  start, and `stop --pid` stops one after a question. (#9)
- `stats` shows the token rates of each server and the CPU, RAM and GPU values;
  `stats --watch` redraws each second. (#12)
- `tui` opens the text interface, with six tabs. (#10)
  - Dashboard: the servers, a line chart of tokens per second, charts of CPU, RAM, GPU
    load, VRAM and temperature, the server log, Start and Stop. (#17)
  - Hugging Face: search, the files of a repository, pull with progress. (#14)
  - Files: the local GGUF files, with rename and remove. (#13)
  - Profiles: a form with one field per common `llama-server` flag, and suggestions for
    the context size and the GPU layers. (#15)
  - llama.cpp: install a release, set the default, remove. Settings: folders, theme,
    defaults. (#16)

### Changed

- The CLI and the TUI start faster: a command loads only the features that it uses. (#20)
- The Dashboard shows four cards (generation and prompt tokens per second, GPU watts, GPU
  temperature), a line chart of the CPU and GPU load, and the server log over the full width
  at the bottom. (#27)
- A long path in a details panel is shown on one line with its middle cut out; the tooltip
  shows the full path. (#24)
- The progress lines of `llama install` with two archives (CUDA on Windows) are no longer
  mixed. (#23)

### Fixed

- The TUI could stop at start on a machine with an NVIDIA GPU. (#19)
- The TUI could stop when the llama.cpp tab was opened. (#24)
- Ctrl+X did not cancel a download while the cursor was in a text field. (#21)
- The footer did not fit in a terminal 80 columns wide. (#21)
- A command that deletes something asked its question when the input was not a terminal on
  Windows. It now stops with an error that names `--yes` and `--dry-run`. (#23)
- The allowed values of two `llama-server` flags in profiles did not match
  `llama-server --help`. (#23)
- The VRAM used was about 0.3 GiB higher than the value of `nvidia-smi`. (#23)
- `yyama tui --ascii` drew the scroll bars, the arrows of the choice lists, the check box and
  the header with characters that are not ASCII. (#28)
