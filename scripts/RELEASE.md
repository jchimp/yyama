# Releasing

How to cut a release of `yyama` with `scripts/release.ps1`. The settings are in
`scripts/release.settings.psd1`. Do not edit `release.ps1`: it is a copy of a
template and must stay identical to it.

A release uploads the wheel and the sdist to a GitHub release, each with a
`.sha256` file (`PackageMode = 'artifacts'`). Nothing goes to PyPI.

All commands are for workstation PowerShell, from the repository root.

## Once per machine

```powershell
gh auth login
```

## Cutting a release

Work never goes to `main` directly, so the version change goes through a
release PR.

```powershell
# As you work: add notes under "## Unreleased" in CHANGELOG.md.

git switch main; git pull
git switch -c release/0.2.0
.\scripts\release.ps1 -Version 0.2.0            # 1. rehearse: shows what it would write
.\scripts\release.ps1 -Version 0.2.0 -Apply     # 2. write the version, run uv lock, roll the CHANGELOG
git commit -am "Release 0.2.0."                 # 3. commit, push, open the PR
git push -u origin HEAD
gh pr create --fill

# After the PR is merged:
git switch main; git pull
.\scripts\release.ps1 -Publish                  # 4. rehearse
.\scripts\release.ps1 -Publish -Apply           # 5. test, build, tag, push the tag, release
```

`-Version` writes and `-Publish` reads, never in the same run. `-Publish`
implies `-Tag`.

Step 2 changes three files: `pyproject.toml` (`version`), `uv.lock` (the
project's own version) and `CHANGELOG.md`. In `CHANGELOG.md` the
`## [Unreleased]` heading becomes:

```markdown
## Unreleased

## 0.2.0 (2027-01-15)
```

The new empty `## Unreleased` collects the notes of the next release. Before
step 3, check that the section has the notes you want: it becomes the text of
the GitHub release.

Step 4 is not optional. It runs every check that step 5 runs: `gh`
authentication, the branch is `main`, `main` is level with `origin`, the tag is
free, the CHANGELOG section matches the version. It reports all failures, not
only the first.

**Nothing is written, tagged or pushed without `-Apply`.**

## The nine steps

| # | Step | What it does |
|---|------|--------------|
| 1 | Version | Reads the version from `pyproject.toml` |
| 2 | Preflight | `gh` auth, correct branch, level with `origin`, tag free, `uv.lock` current, CHANGELOG matches the version |
| 3 | Tests | `uv run --locked pytest tests` (about 3 minutes). `-SkipTests` skips it; do not use it for a real release |
| 4 | Build | `uv build`: `dist/yyama-<version>-py3-none-any.whl` and `dist/yyama-<version>.tar.gz` |
| 5 | Stage | Not used in artifacts mode |
| 6 | Package | A `.sha256` file next to each of the two files |
| 7 | Tag | Annotated `v<version>`. Needs a clean working tree |
| 8 | Publish | `git push origin <tag>`, then `gh release create` with the four files and the CHANGELOG section as the notes |
| 9 | Done | Paths, sizes, hashes, and what to do next |

The tests step runs `pytest` only. Run the full check of `CLAUDE.md` (ruff,
pyright, pytest) before you merge the release PR.

## Doing less than a full release

| Command | Stops after |
|---|---|
| `.\scripts\release.ps1 -Apply` | Step 6. The files are in `dist/`; nothing is touched remotely |
| `.\scripts\release.ps1 -Tag -Apply` | Step 7. Tagged locally, not pushed |
| `.\scripts\release.ps1 -Publish -Apply` | Step 8. Live on GitHub |

## Installing a release

```powershell
uv tool install git+https://github.com/jchimp/yyama@v0.2.0
uv tool install https://github.com/jchimp/yyama/releases/download/v0.2.0/yyama-0.2.0-py3-none-any.whl
```

## When it refuses

| Message | Fix |
|---|---|
| `-Publish needs an authenticated gh` | `gh auth login` |
| `On branch 'x', but releases are cut from 'main'` | `git switch main`. Run `-Publish` only after the release PR is merged |
| `N commit(s) not pushed` | Push, through a PR. The release is cut from the tagged commit, not your working tree |
| `N commit(s) behind origin/main` | `git pull`. You would otherwise ship stale code |
| `HEAD and origin/main have diverged` | Reconcile before releasing. There is no safe automatic answer |
| `-Tag requires a clean working tree` | Commit or stash. A tag has to mean something |
| `Tag v0.2.0 already exists locally and on the remote` | Pick the next version, or delete both (see below) |
| `Tag v0.2.0 exists locally but not on the remote` | You deleted the release on GitHub. `git tag -d v0.2.0` |
| `uv.lock does not match pyproject.toml` | `uv lock`, then commit `uv.lock` through a PR |
| `-Version cannot be combined with -Tag or -Publish` | Run `-Version` alone, commit, merge, then `-Publish` |
| `CHANGELOG.md newest version is X, but pyproject.toml says Y` | Update one so they match |
| `CHANGELOG.md has no version section` | `.\scripts\release.ps1 -Version <version> -Apply` |
| `The 0.2.0 section in CHANGELOG.md is empty` | Add the release notes |
| `The Unreleased section in CHANGELOG.md is empty` | Add the release notes before `-Version` |
| `Built yyama-X... but this release is Y` | The wheel has another version than `pyproject.toml`. Find the second source of the version |

## Undoing a release

```powershell
gh release delete v0.2.0 --cleanup-tag --yes   # release and remote tag
git tag -d v0.2.0                              # local tag
```

Both halves matter. `--cleanup-tag` removes the remote tag but leaves your
local copy, which then blocks the next attempt at the same number.

## If it dies halfway

The one step that is not atomic is between the push of the tag and the
creation of the release. If `gh release create` fails there, the script prints
the exact command to finish by hand. The files are built and the tag is pushed,
so nothing needs to be done again. The notes file stays in your temp folder
until a publish succeeds.

## Verifying a published release

```powershell
gh release download v0.2.0 --dir .\verify
cd .\verify
(Get-FileHash yyama-0.2.0-py3-none-any.whl -Algorithm SHA256).Hash.ToLower()
Get-Content yyama-0.2.0-py3-none-any.whl.sha256
```

The two strings must match.
