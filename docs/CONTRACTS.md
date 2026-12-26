# Contracts for feature work

This page tells a feature author what `core/`, `cli.py` and the test helpers give. Do not
change `pyproject.toml`, `uv.lock`, `cli.py` or `core/` in a feature PR. If you need a change
there, say so in the PR and do it in a separate PR.

## Add commands

1. Write the commands in `src/yyama/<feature>/commands.py`, in
   `register(app: typer.Typer) -> None`. `cli.py` calls it already.
2. A sub-group: make a `typer.Typer(no_args_is_help=True)`, add commands, then
   `app.add_typer(group, name="profile")`. A top-level command: `app.command("run")(run)`.
3. A command function parses, calls a plain function, and prints. Put the plain function in
   another module of the feature, so that the TUI can call it.
4. Raise `YyamaError` for a problem that the user can fix. `cli.py` prints `Error: <message>`
   and the hint to stderr, and exits with code 1. Do not catch it in the command.
5. Do not import `textual` outside `tui/`. `tests/test_cli.py` fails when `--help` loads it.
6. Keep the import of `commands.py` cheap: every command, also `--help`, imports all of them
   to build the command tree. At the top, import only `typer`, `core.console`, `core.errors`,
   `core.paths`, `core.constants` and modules that import no library. Import the other
   modules of the feature inside the command functions, and the types for annotations under
   `if TYPE_CHECKING:`. A value that a signature shows in `--help` (a default, a list of
   choices) goes in a module without imports, as `core/constants.py`, `config/keys.py` and
   `server/defaults.py` do. `tests/test_cli.py` fails when `import yyama.cli` loads Pydantic,
   Rich, `httpx`, `gguf` or another heavy library.

`src/yyama/config/commands.py` is a complete example.

## `core` modules

| Module | Exports |
|---|---|
| `errors` | `YyamaError(message, hint=None)`, attributes `message`, `hint` |
| `paths` | `HOME_ENV_VAR`, `resolve_home(env=None) -> Path`, `Paths`, `get_paths(home=None, *, installs_dir=None, models_dir=None) -> Paths`, `load_paths(home=None) -> Paths`, `ensure_dirs(paths)`, `to_record_path(base, path) -> str` |
| `constants` | The plain values of `schemas`, without Pydantic: `NAME_PATTERN`, `NAME_RULE`, `is_valid_name`, `check_name`, `DEFAULT_HOST`, `DEFAULT_PORT_RANGE_START`, `Backend`, `BACKENDS`, `ThemeName`, `THEMES`, `DEFAULT_THEME`, `FileKind`. `schemas` exports them too. |
| `schemas` | `Install`, `ModelFile`, `ModelSource`, `Profile`, `RunningServer`, `Config`, `InstallsFile`, `ModelsFile`, `StateFile`; types `Name`, `RecordPath`, `Port`, `GpuLayers`, `Backend`, `ThemeName`, `FileKind`; `BACKENDS`, `THEMES`, `DEFAULT_THEME`, `DEFAULT_HOST`, `DEFAULT_PORT_RANGE_START`; `NAME_PATTERN`, `NAME_RULE`, `is_valid_name(text) -> bool`, `check_name(text, what="name") -> str` |
| `flags` | `FLAGS`, `FLAG_GROUPS`, `LLAMA_CPP_RELEASE_CHECKED`, `FlagSpec`, `IntType`, `FloatType`, `ChoiceType`, `ToggleType`, `LayersType`, `TextType`, `FlagValue`, `ProfileFlags`; `find_flag(name)`, `flag_value_error(spec, value) -> str \| None`, `parse_flag_value(spec, text) -> FlagValue`, `flag_name(text) -> str`, `parse_flag_assignment(text) -> (name, value)`, `validate_profile_flags(flags)`, `flag_args(flags) -> list[str]`, `merge_flags(current, set_values, unset_names) -> ProfileFlags` |
| `model_ref` | `ModelRef(repo, quant=None)` (`str()` gives the text back), `is_model_ref(text) -> bool`, `parse_model_ref(text) -> ModelRef` |
| `model_files` | `is_projector_file(file) -> bool` (the `mmproj` name rule) |
| `store` | `JsonStore[T]` with `read() -> T` and `update(change) -> T`; `Stores(installs, models, state)`, `open_stores(paths, *, lock_timeout=10.0) -> Stores`; `read_config(paths)`, `update_config(paths, change)`; `list_profile_names(paths)`, `profile_exists(paths, name)`, `read_profile(paths, name)`, `write_profile(paths, profile) -> Path`, `delete_profile_file(paths, name) -> Path`, `rename_profile_file(paths, old, new) -> Path`; `read_toml`, `write_toml`, `write_text_atomic`, `replace_file`, `describe_validation_error` |
| `console` | `echo(text)`, `warn(text)`, `print_error(error)`, `print_table(columns, rows, *, title=None)`, `print_json(data)`, `make_console(*, stderr=False)`, `colors_enabled()`, `confirm(question, *, yes, dry_run, ask=None) -> bool`, `ask_on_terminal(question)`, `DRY_RUN_DONE`; option types `JsonOption`, `YesOption`, `DryRunOption` |
| `process` | `run_command(args, *, timeout=15.0, spawn=spawn_piped) -> CommandResult`, `CommandResult(code, stdout, stderr)`, `CommandTimeoutError` (a `YyamaError`), `ChildProcess` (protocol), `SpawnFn`, `spawn_piped`, `DEFAULT_COMMAND_TIMEOUT` |
| `clock` | `Clock` (protocol: `now()`, `monotonic()`, `sleep(seconds)`), `SystemClock`, `SYSTEM_CLOCK` |
| `http` | `create_client(*, transport=None, timeout=30.0, headers=None, base_url="") -> httpx.Client`, `USER_AGENT` (`yyama/<version>`) |

Import from the module: `from yyama.core.paths import load_paths`. `yyama.core` does not
re-export.

## Paths

- Commands use `load_paths()`. It applies the `installs_dir` and `models_dir` settings.
- `Paths` has `home`, `installs_dir`, `models_dir`, `profiles_dir`, `logs_dir`,
  `config_file`, `installs_file`, `models_file`, `state_file`, and the methods
  `install_dir(id)`, `profile_file(name)`, `log_file(name)`, `old_log_file(name)`
  (`<name>.log.1`), `model_path(record_path)`, `install_path(id, record_path)`.
- A method that takes a name refuses a name that breaks the name rule (`YyamaError`), so a
  name can never point outside its folder.
- A record stores a path relative to its folder, with `/`: use `to_record_path(base, path)`
  to write it and `paths.model_path(record.file)` to read it. The schema refuses an absolute
  path and `..`.

## Records and settings

- `installs.json`, `models.json`, `state.json`: only through `open_stores(paths)`. Change a
  file only with `update()`. The function gets the current contents and returns the new
  contents. It runs under a file lock; when it raises, nothing is written. Do not call
  `update()` of the same file inside it (that raises `RuntimeError`).

  ```python
  def add(current: ModelsFile) -> ModelsFile:
      current.models.append(record)
      return current


  open_stores(paths).models.update(add)
  ```

- A file that is not valid raises `YyamaError` with the file name. The file is not changed.
- File format version: the record files, `config.toml` and the profile files can have the
  key `schema_version`. The store reads and writes it; it is not a field of the models, so
  a feature never sees it. A file without the key has version 1. A file with a version above
  `store.SCHEMA_VERSION` raises `YyamaError` with the advice to upgrade. The key is written
  only from version 2 on, so that yyama 0.1.x can read the files of version 1. When a change
  makes a file that an older yyama cannot read (a new or renamed key, a new meaning of a
  value), raise `SCHEMA_VERSION` by 1 in the same PR. There is no downgrade support.
- `config.toml`: `read_config(paths)` and `update_config(paths, change)`. A field that is
  None or has its default is not written.
- Profiles: the file name is the profile name; `name` is not in the file. The store functions
  are file operations only. Rules such as "in use" or "default profile" belong to the profiles
  feature.
- All models refuse unknown fields.

## Lists and deletes

- A list command takes `as_json: JsonOption = False` and calls `print_json(models)` for it.
- A table: `print_table(["Alias", "Size"], rows)`. Write `n/a` for a value that is not
  available.
- A delete takes `yes: YesOption = False` and `dry_run: DryRunOption = False`. Print the plan
  first, then:

  ```python
  if not confirm(f"Delete profile '{name}'?", yes=yes, dry_run=dry_run):
      return  # dry run: confirm() printed "Dry run: nothing was changed."
  delete(...)
  ```

  `confirm()` raises `YyamaError` when the user says no, or when stdin is not a terminal and
  `--yes` is not given. Check "in use" rules before `confirm()`, also for a dry run.

## Outside world as parameters

- HTTP: take an `httpx.Client`. Make it with `create_client()`. A token goes only to its
  host.
- Child processes: take a `SpawnFn` and call `run_command(..., spawn=spawn)`.
- Time: take a `Clock`. Store timestamps as `clock.now()` (UTC, with time zone).

## Test fixtures (`tests/conftest.py`, classes in `tests/support.py`)

| Fixture | Gives |
|---|---|
| `yyama_home` | Autouse. `YYAMA_HOME` is a new temporary folder (not created yet). `NO_COLOR` is removed. |
| `paths` | `get_paths(yyama_home)` |
| `cli` | `cli("config", "get", input=None, env=None) -> CliResult(exit_code, stdout, stderr)`. Runs in this process. A bug raises in the test. |
| `fake_clock` | `FakeClock`: `now()`, `monotonic()`, `sleep()` (records and advances), `advance(seconds)` |
| `fake_spawn` | `FakeSpawn`: records `calls`; set `child = FakeChild(stdout=..., code=..., hang=True)` or `error = FileNotFoundError()` |
| `answer_prompts` | Replaces the terminal question. Set `reply` (default True); read `questions`. |

Put the tests of a feature in `tests/<feature>/`. No network and no real process in a unit
test.
