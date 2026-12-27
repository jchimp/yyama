# Building

How `yyama` is built, and what `scripts/release.ps1` does with it. To cut a
release, see `RELEASE.md` in this folder.

## Prerequisites

| | |
|---|---|
| uv | Check with `uv --version`. uv installs Python 3.12 from `.python-version` when it is missing |
| gh | For `-Publish` only. Check with `gh auth status` |

`Builder = 'uv'` in `release.settings.psd1`. The project has no pip build, and
the `Python` setting is not used.

## Dev loop

Workstation PowerShell, from the repository root:

```powershell
uv sync
uv run yyama --help
uv run ruff check . ; uv run ruff format --check . ; uv run pyright ; uv run pytest -n auto
```

The repository is in a Dropbox folder. After `.venv` exists, mark it so that
Dropbox does not sync it:

```powershell
Set-Content -Path .venv -Stream com.dropbox.ignored -Value 1
```

The release script runs `uv run --locked pytest tests` and `uv build`.
`uv build` runs the build backend in its own isolated environment, so the
`build` package is not needed.

`uv.lock` records the project's own version, so it must be committed and
current. The script runs `uv lock --locked` before the tests and the build,
and stops if the lock is stale. Without that check `uv run` would rewrite
`uv.lock` during the release, and `-Tag` would then refuse the dirty tree
after the full build. `-Version` runs `uv lock` for you. After a manual version
change, run `uv lock` and commit both files.

## Where the version lives

`pyproject.toml`, `[project] version`. **It is the source of truth.**
`yyama --version` reads it from the installed package metadata, so there is no
second copy in the code.

The release script changes that one line and does not rewrite the whole file
through a TOML writer, so the diff of a version change is one line.

## The build

`uv build` makes two files in `dist/`:

- `yyama-<version>-py3-none-any.whl`
- `yyama-<version>.tar.gz`

The script empties `dist/` first, because a wheel of an earlier version would
otherwise be uploaded too. After the build it checks that the wheel name has
the version of the release.

## Tool package

`yyama` declares `[project.scripts]` and is installed as a command, not
imported. So `PackageMode = 'artifacts'`: the wheel and the sdist are uploaded
as they are, each with a `.sha256` file, and not in a zip. `uv tool install`
and `pipx install` take a wheel URL, but they cannot install from a zip with a
wheel inside it. `ExtraPayload` is not used in this mode, and `release/` is not
used.

`dist/` is the artifact folder, so it must be in `.gitignore`. It is.

Install a release:

```powershell
# From the tag: builds on the user's machine, needs no release files
uv tool install git+https://github.com/jchimp/yyama@v0.1.0

# From the wheel on the release page
uv tool install https://github.com/jchimp/yyama/releases/download/v0.1.0/yyama-0.1.0-py3-none-any.whl
pipx install    https://github.com/jchimp/yyama/releases/download/v0.1.0/yyama-0.1.0-py3-none-any.whl
```

## Deliberately absent

- **PyPI upload.** A GitHub release is enough for now. An upload to PyPI is a
  separate decision and cannot be undone: a version on PyPI can be yanked but
  never used again. When the project publishes there, do it from CI with
  Trusted Publishing, not with an API token on a workstation.
- **CI.** There is none. The release script runs the tests on the workstation
  before it builds. Nothing tests Linux automatically.
- **Lockfile for users.** `uv.lock` pins the development and test environment.
  A user who installs the wheel gets the newest versions that the lower bounds
  in `pyproject.toml` allow, not the locked ones.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `uv.lock does not match pyproject.toml` | Version or dependencies changed without a relock | `uv lock`, then commit `uv.lock` |
| `uv is not on PATH` | uv is not installed, or the shell was opened before the install | Install uv, then open a new shell |
| `Built yyama-X... but this release is Y` | The wheel has another version than `pyproject.toml` | Find the second source of the version and remove it |
| `The build produced no sdist` | `uv build` failed in part | Run `uv build` by hand and read its error |
| `pytest` fails in the release but not in your shell | The release runs `--locked`, with the versions of `uv.lock` | `uv sync`, then `uv run pytest` |
