# Changelog

All notable changes to this project are recorded in this file.

The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the
versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Rules for this file (release scripts read it, so keep the structure exact):

- New entries go under `## [Unreleased]`, in one of these groups, in this order:
  `### Added`, `### Changed`, `### Deprecated`, `### Removed`, `### Fixed`, `### Security`.
- One bullet per change that a user can see. Write what changed for the user, not how the
  code changed. End the bullet with the pull request number in parentheses.
- A release renames `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` and adds a new empty
  `## [Unreleased]` above it.
- Until version 0.1.0 there is no usable release. The records PR after each build wave adds
  the bullets of that wave (see `ROADMAP.md`).

## [Unreleased]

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
