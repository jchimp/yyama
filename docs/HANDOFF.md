# Handoff — yyama
_Last updated: 2026-12-25 · branch: docs/progress-handoff · phase/checkpoint: n/a (after release 0.1.1)_

## Status

- **Released:** version 0.1.1 (tag `v0.1.1`, commit `b76441c` on `main`). All pull requests
  up to #36 are merged. No pull request with code is open.
- **Verified:** on 2026-12-17 the check passed on the Windows workstation at `b76441c`:
  `ruff check`, `ruff format --check`, `pyright` (0 errors), `pytest` (1325 passed, 1
  skipped, 233 seconds). `gitleaks` and `pip-audit` found nothing. The check was not run
  again on 2026-12-25, because no source file changed.
- **Not tested:** Linux and macOS. Nothing runs the tests there, and the manual Linux run of
  the author is still to do.
- **Senior review:** a read-only review of the whole repository was made on 2026-12-17. The
  report is `.review/2026-12-17-2315/01-findings.md` (a map of the repository is
  `00-map.md` next to it). The verdict: the code is good to own; the weak points are outside
  the Windows workstation. It has 3 High, 4 Medium and 6 Low findings and a work list of 10
  items. **No item is started.** The list, as check boxes, is in `docs/PROGRESS.md`.
- **Known defects (all open, from the review):**
  - A fresh install can break when Typer, Textual or `huggingface_hub` release a new
    version, because `pyproject.toml` has no upper limits and the code uses private parts of
    these libraries.
  - With `HTTP_PROXY` set, `yyama run` waits for the full timeout and reports that the
    server was not ready, although the server works. The local health request goes to the
    proxy.
  - On Linux, `llama install --force` on an install that a running server uses makes yyama
    lose the record of that server (likely; not run).
- **Not in git:** the `.review/` folder is not tracked and not ignored. The folder
  `reference/` is ignored. Both come to another machine through Dropbox only.
- **Local leftovers:** the branches `docs/records-30-31` and `fix/details-blank-lines` are
  merged and removed on GitHub, but still exist locally.

## This session

- Compared the review with the repository. Result: no change since the review.
- Added `docs/PROGRESS.md` (a short log with the open work as check boxes) and this file.
- Added one row to `ROADMAP.md` for this pull request.
- No source file changed.

## Open questions

Q1: Does `uv tool install git+https://github.com/jchimp/yyama` use `uv.lock` in your uv
version? If it does, the dependency finding (H-1) is less urgent. Recommendation: add the
upper limits in both cases; the wheel on the release page has open ranges anyway.
A1:

Q2: Is macOS in scope? The code has a `metal` backend and `DYLD_LIBRARY_PATH`, but the
README and the classifiers name only Windows and Linux. Recommendation: no; say "not
supported" in the README and leave the code.
A2:

Q3: Do you want to support a downgrade (0.2 back to 0.1) of the record files? The answer
decides the size of the schema version work (M-2). Recommendation: no downgrade support;
add only `schema_version` and a clear "written by a newer yyama, upgrade" error.
A3:

Q4: The `.review/` folder: delete it, ignore it in `.gitignore`, or commit it?
Recommendation: add `.review/` to `.gitignore`, the same as `docs/private/`.
A4:

Q5: Delete the two merged local branches (`docs/records-30-31`, `fix/details-blank-lines`)?
Recommendation: yes.
A5:

## Next steps

One branch and one pull request per item. Each pull request adds its row to `ROADMAP.md`
and, when a user can see the change, a bullet under `## Unreleased` in `CHANGELOG.md`. Run
the check before each pull request:
`uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest`

1. Upper limits in `pyproject.toml`: `typer>=0.29.3,<0.30`, `textual>=8.2.8,<9`,
   `huggingface-hub>=2.5.0,<3`. Then `uv lock` and the check. (H-1)
2. Correct `README.md:30` and `README.md:48` (0.1.0 to 0.1.1) and the `ROADMAP.md` row of
   #36 ("open" to "merged"). (L-1)
3. Proxy: add a `trust_env` parameter to `create_client` in `src/yyama/core/http.py`; set it
   to `False` in `open_health_client` (`src/yyama/server/network.py`) and in the sampler
   (`src/yyama/metrics/sampler.py`). Keep the default for GitHub. Add a test with
   `HTTP_PROXY` set. (H-2)
4. `llama install --force`: in `install_llama` (`src/yyama/installer/install.py`), call
   `servers_using_install` and raise the same error as `remove_install`. Add a test. (M-1)
5. CI: a GitHub Actions workflow that runs the check on `ubuntu-latest` and
   `windows-latest` for each pull request. Fix what the Linux run finds. Then change the
   "There is no CI" lines in `CLAUDE.md` and `README.md`. (H-3)
6. The author does the manual run on a Linux server (`ROADMAP.md`, row "One run of the whole
   flow on a Linux server"). (H-3)
7. `schema_version` in the record files, after answer A3. (M-2)
8. README: a server log is rotated only at a start. (M-3)
9. A log line when an install archive has no digest. (L-2)
10. `pytest-xdist`, after the one file-lock test is independent of load. (M-4)

## Resume prompt

> Read `docs/HANDOFF.md` and `docs/PROGRESS.md` in the yyama repository, then the review
> report `.review/2026-12-17-2315/01-findings.md`. Check my A# answers in "Open questions".
> Verify with `git log` and `git status` that `main` has no newer work than the handoff
> states. Then start with next step 1 (the upper version limits in `pyproject.toml`, finding
> H-1) on a new branch from `main`, and continue down the list, one pull request per item.
