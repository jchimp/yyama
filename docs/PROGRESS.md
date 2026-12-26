# Project Progress

## Current Focus
Version 0.1.1 is released. The work is the list of the senior review of 2026-12-17
(`docs/private/review/2026-12-17-2315/01-findings.md`). All items are done but
one: the manual Linux run by the author.

## Open Todos
Items of the senior review, in the recommended order. The identifier in parentheses is the
finding in the review file.

- [x] Add upper version limits for `typer`, `textual` and `huggingface-hub` in `pyproject.toml` (H-1)
- [x] Make the health and metrics HTTP clients ignore proxy settings (`trust_env=False`), with a test (H-2)
- [x] Add a GitHub Actions workflow that runs the check on Ubuntu and Windows (H-3)
- [x] Refuse `llama install --force` while a running server uses the install (M-1)
- [x] Correct the README version lines (0.1.0 to 0.1.1) and the `ROADMAP.md` row of #36 ("open" to "merged") (L-1)
- [ ] Do the manual run of the whole flow on a Linux server, by the author (H-3)
- [x] Add `schema_version` to the record files and a "written by a newer yyama" error (M-2)
- [x] Print a line when an install archive has no digest, so the SHA-256 check did not run (L-2)
- [x] State in the README that a server log is rotated only at a start (M-3)
- [x] Run the tests in parallel with `pytest-xdist` (M-4)
- [x] Decide: delete `.review/` or add it to `.gitignore` (moved to `docs/private/review/`, which is ignored)
- [x] Delete the local branches `docs/records-30-31` and `fix/details-blank-lines` (merged, removed on GitHub)
- [x] Find the cause of the Files tab test failure under load (`NoMatches` for `#label-path` in `FilesScreen._show_fields`): a fault of the tests, corrected in #48

## Progress Log

### 2026-12-26
- Pull requests #38 to #45 opened for the review list and merged.
- The first CI run on Ubuntu found two tests that depended on the terminal of the
  workstation, and no defect of the program (#43).
- The check fails now and then on the workstation under load, in TUI tests: a test read a
  widget of a new screen before the screen had composed it. #41 and #48 correct it. The
  error from the Files screen was a second effect of the same fault.
- Answers of the author: macOS is not supported; no downgrade support for the record files.
- `schema_version` (M-2) is pull request #47: written only from version 2 on, profiles
  included.
- #46 to #48 merged. `ROADMAP.md` and this file had lines two times after the merges;
  corrected.
- `pytest-xdist` (M-4): the check and the CI run `pytest -n auto`, about 1 minute on the
  workstation. The lock test with eight threads has a long time limit now.
- Next: the manual Linux run by the author.

### 2026-12-25
- Compared the senior review of 2026-12-17 with the repository: `main` is still at `b76441c`
  (Release 0.1.1), the commit that was reviewed. No finding is fixed; all 10 items are open.
- Confirmed in the files: no upper limits in `pyproject.toml`, no `trust_env` and no
  `schema_version` in `src`, no `.github` folder, README still says 0.1.0, the #36 row still
  says "open".
- Added this file and `docs/HANDOFF.md`.
- Next: the upper version limits (H-1), then the proxy fix (H-2), then CI (H-3).
