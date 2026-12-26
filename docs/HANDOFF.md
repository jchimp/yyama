# Handoff — yyama
_Last updated: 2026-12-26 · branch: docs/handoff-answers · phase/checkpoint: n/a (after release 0.1.1, review work list in work)_

## Status

- **Released:** version 0.1.1 (tag `v0.1.1`, commit `b76441c` on `main`).
- **Senior review:** the report of 2026-12-17 is
  `docs/private/review/2026-12-17-2315/01-findings.md` (a map of the repository is
  `00-map.md` next to it). The folder `docs/private/` is not in git; it comes to another
  machine through Dropbox only. The work list of the report is in `docs/PROGRESS.md` as
  check boxes.
- **Merged from the work list:** #38 (upper version limits, H-1), #39 (stale README and
  roadmap lines, L-1), #40 (the health and metrics clients do not use the proxy of the
  environment, H-2), #42 (`llama install --force` is refused while a running server uses the
  install, M-1), #43 (a GitHub Actions workflow runs the check on Ubuntu and Windows for
  each pull request, H-3), #44 (the README says that a server log is rotated only at a
  start, M-3) and #45 (a warning when a release archive has no SHA-256 digest, L-2). Also
  #41, which is not in the review list: the `open_tab` helpers of the Profiles and llama.cpp
  TUI tests wait for the table (see "Known defects").
- **Record files and parallel pull requests:** each pull request adds a row at the end of
  the table in `ROADMAP.md`; some add a bullet in `CHANGELOG.md` and tick a line in
  `docs/PROGRESS.md`. Pull requests that are open at the same time conflict in these files
  after each merge. The resolution is always: keep the lines of both sides.
- **Not tested:** a real server on Linux. The CI runs the unit tests on Ubuntu, but they use
  fakes for processes. The manual Linux run of the author is still to do. macOS is not
  supported (answer A2).
- **Known defects (open):**
  - The check does not pass reliably on the Windows workstation when the machine is under
    load (seen on 2026-12-25, when Dropbox used much CPU): each full `pytest` run had 1 to 3
    failures in TUI tests, in other tests each time, and each passed alone. #41 corrects the
    most frequent cause. On the CI machines the suite passed two times.
  - One of these failures was raised in application code:
    `tests/tui/test_files.py::test_a_rename_that_the_feature_refuses_reopens_the_dialog_with_the_text`
    failed once with `NoMatches: No nodes match '#label-path' on FilesScreen`, from
    `FilesScreen._show_fields` (`src/yyama/tui/screens/files.py`). The cause is not known.
    If it is a race in the screen, the Files tab of the real program can stop the same way
    under heavy load.
  - `tests/tui/test_settings.py::test_a_move_that_cannot_be_done_has_no_move_button` failed
    once under load. Not examined.
  - `scripts/release.ps1` does not write the version into `README.md`, so the version lines
    of the README go stale at each release.
- **Workstation:** `uv` 0.11.24 on this machine writes `uv.lock` with `revision = 3`; `main`
  has `revision = 5`. After `uv lock` here, set the line back to 5, or update `uv`.
- **Local leftovers:** the local branch `docs/progress-handoff` has one commit that is not in
  `main` ("Answer questions"). Its content is in this file now, so the branch can be deleted.

## This session

- Checked `main` against the handoff of 2026-12-25: no newer work.
- Opened #38 to #45 (see "Status"). All are merged.
- Merged `main` into the open branches after each merge and resolved the conflicts of the
  record files.
- Recorded the answers A1 to A5 (below). After A2, the README says that macOS is not
  supported.
- Deleted the merged local branches `docs/records-30-31`, `fix/details-blank-lines`,
  `fix/dependency-upper-limits` and `docs/stale-records` (answer A5).

## Open questions

Q1: Does `uv tool install git+https://github.com/jchimp/yyama` use `uv.lock` in your uv  
version? If it does, the dependency finding (H-1) is less urgent. Recommendation: add the  
upper limits in both cases; the wheel on the release page has open ranges anyway.  
A1: add the limit, not sure.

Q2: Is macOS in scope? The code has a `metal` backend and `DYLD_LIBRARY_PATH`, but the  
README and the classifiers name only Windows and Linux. Recommendation: no; say "not  
supported" in the README and leave the code.  
A2: no, not supported right now

Q3: Do you want to support a downgrade (0.2 back to 0.1) of the record files? The answer
decides the size of the schema version work (M-2). Recommendation: no downgrade support;
add only `schema_version` and a clear "written by a newer yyama, upgrade" error.  
A3: no.

Q4: The `.review/` folder: delete it, ignore it in `.gitignore`, or commit it?
Recommendation: add `.review/` to `.gitignore`, the same as `docs/private/`.  
A4: moved to docs/private

Q5: Delete the two merged local branches (`docs/records-30-31`, `fix/details-blank-lines`)?  
Recommendation: yes.  
A5: yes

## Next steps

One branch and one pull request per item. Each pull request adds its row to `ROADMAP.md`
and, when a user can see the change, a bullet under `## Unreleased` in `CHANGELOG.md`. Run
the check before each pull request:
`uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest`

1. `schema_version` in the record files, the config and the profiles (M-2). Decisions of the
   author: no downgrade support (A3); the field is written only from version 2 on, so a
   file without the field is version 1 and stays readable by yyama 0.1.1; a file with a
   higher version than the program knows gives the error "written by a newer yyama,
   upgrade".
2. Find the cause of the Files tab failure (see "Known defects"). Run
   `tests/tui/test_files.py` many times under CPU load and keep the full traceback.
3. The author does the manual run on a Linux server (`ROADMAP.md`, row "One run of the whole
   flow on a Linux server"). (H-3)
4. `pytest-xdist` (M-4), after step 2: parallel runs put more load on the TUI tests,
   and the one file-lock test must be independent of load first.

## Resume prompt

> Read `docs/HANDOFF.md` and `docs/PROGRESS.md` in the yyama repository. Verify with
> `git log`, `git status` and `gh pr list` that `main` has no newer work than the handoff
> states and which pull requests are open. Then continue with the first next step that is
> not done.
