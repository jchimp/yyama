from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from yyama.core.errors import YyamaError
from yyama.core.schemas import (
    Config,
    Install,
    ModelFile,
    ModelSource,
    Profile,
    RunningServer,
    StateFile,
    check_name,
    is_valid_name,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class TestName:
    @pytest.mark.parametrize("name", ["fast", "qwen-2.5_coder", "A1", "b6123-cuda", "x" * 64])
    def test_accepts(self, name: str) -> None:
        assert is_valid_name(name)
        assert check_name(name) == name

    @pytest.mark.parametrize(
        "name", ["", "-fast", ".hidden", "a b", "a/b", "a\\b", "..", "a:b", "x" * 65, "é"]
    )
    def test_refuses(self, name: str) -> None:
        assert not is_valid_name(name)
        with pytest.raises(YyamaError, match="Use 1 to 64 characters"):
            check_name(name, "profile name")


class TestProfile:
    def test_fills_the_defaults(self) -> None:
        profile = Profile(name="fast", model="tiny")
        assert profile.model_dump() == {
            "name": "fast",
            "model": "tiny",
            "install": None,
            "host": "127.0.0.1",
            "port": None,
            "ctx_size": None,
            "gpu_layers": None,
            "threads": None,
            "mmproj": None,
            "draft_model": None,
            "flags": {},
            "extra_args": [],
        }

    @pytest.mark.parametrize("port", [0, 70000, "8080", True])
    def test_refuses_a_bad_port(self, port: object) -> None:
        with pytest.raises(ValidationError):
            Profile.model_validate({"name": "fast", "model": "tiny", "port": port})

    @pytest.mark.parametrize("layers", [0, 33, "auto", "all"])
    def test_accepts_gpu_layers(self, layers: object) -> None:
        Profile.model_validate({"name": "fast", "model": "tiny", "gpu_layers": layers})

    @pytest.mark.parametrize("layers", [-1, 1.5, "33", "most", "ALL", True])
    def test_refuses_bad_gpu_layers(self, layers: object) -> None:
        with pytest.raises(ValidationError):
            Profile.model_validate({"name": "fast", "model": "tiny", "gpu_layers": layers})

    def test_checks_the_flags_against_the_catalog(self) -> None:
        profile = Profile.model_validate({"name": "f", "model": "m", "flags": {"temp": 1}})
        assert profile.flags == {"temp": 1}
        for flags in ({"temp": True}, {"mlock": "on"}, {"top-p": 2}, "temp=1"):
            with pytest.raises(ValidationError):
                Profile.model_validate({"name": "f", "model": "m", "flags": flags})

    def test_refuses_an_unknown_field(self) -> None:
        with pytest.raises(ValidationError, match="ctx_sise"):
            Profile.model_validate({"name": "f", "model": "m", "ctx_sise": 4096})

    def test_checks_an_assignment(self) -> None:
        profile = Profile(name="f", model="m")
        with pytest.raises(ValidationError):
            profile.port = 0


class TestModelFile:
    def _record(self, **changes: object) -> dict[str, object]:
        record: dict[str, object] = {
            "alias": "smol",
            "file": "bartowski/SmolLM2-GGUF/smol-Q4_K_M.gguf",
            "size_bytes": 100,
            "added_at": NOW,
        }
        record.update(changes)
        return record

    def test_defaults_to_a_model_with_no_metadata(self) -> None:
        record = ModelFile.model_validate(self._record())
        assert record.kind == "model"
        assert record.source is None
        assert record.context_length is None

    def test_keeps_the_gguf_metadata_and_the_source(self) -> None:
        record = ModelFile.model_validate(
            self._record(
                kind="mmproj",
                architecture="llama",
                context_length=8192,
                block_count=30,
                quantization="Q4_K_M",
                display_name="SmolLM2 135M",
                source={"repo": "bartowski/SmolLM2-GGUF", "filename": "smol.gguf"},
            )
        )
        assert record.kind == "mmproj"
        assert record.source == ModelSource(repo="bartowski/SmolLM2-GGUF", filename="smol.gguf")

    @pytest.mark.parametrize(
        "file", ["", "/abs/x.gguf", "C:/x.gguf", "C:x.gguf", "\\\\server\\x.gguf", "a/../x.gguf"]
    )
    def test_refuses_a_path_that_is_not_relative(self, file: str) -> None:
        with pytest.raises(ValidationError):
            ModelFile.model_validate(self._record(file=file))

    def test_refuses_a_timestamp_with_no_time_zone(self) -> None:
        with pytest.raises(ValidationError):
            ModelFile.model_validate(self._record(added_at=datetime(2026, 1, 1)))

    def test_refuses_an_unknown_kind(self) -> None:
        with pytest.raises(ValidationError):
            ModelFile.model_validate(self._record(kind="draft"))

    @pytest.mark.parametrize("repo", ["user", "user/repo/x", "user/repo:Q4", "a b/c"])
    def test_refuses_a_source_repo_that_is_not_user_repo(self, repo: str) -> None:
        with pytest.raises(ValidationError):
            ModelSource(repo=repo, filename="x.gguf")


class TestInstall:
    def test_accepts_a_record(self) -> None:
        install = Install(
            id="b6123-cuda",
            tag="b6123",
            backend="cuda",
            server_path="llama-server.exe",
            installed_at=NOW,
        )
        assert install.backend == "cuda"

    def test_refuses_an_unknown_backend(self) -> None:
        with pytest.raises(ValidationError):
            Install.model_validate(
                {
                    "id": "b1-rocm",
                    "tag": "b1",
                    "backend": "rocm",
                    "server_path": "llama-server",
                    "installed_at": NOW,
                }
            )


class TestRunningServer:
    def test_reads_an_iso_timestamp_from_json(self) -> None:
        text = (
            '{"servers": [{"name": "fast", "model": "tiny", "install": "b1-cpu", "pid": 10,'
            ' "host": "127.0.0.1", "port": 8080, "started_at": "2026-11-30T12:00:00Z"}]}'
        )
        state = StateFile.model_validate_json(text)
        assert state.servers[0].started_at == NOW

    def test_refuses_a_timestamp_that_is_not_iso_8601(self) -> None:
        with pytest.raises(ValidationError):
            RunningServer.model_validate(
                {
                    "name": "fast",
                    "model": "tiny",
                    "install": "b1-cpu",
                    "pid": 10,
                    "host": "127.0.0.1",
                    "port": 8080,
                    "started_at": "yesterday",
                }
            )


class TestConfig:
    def test_is_complete_when_empty(self) -> None:
        assert Config().model_dump() == {
            "installs_dir": None,
            "models_dir": None,
            "theme": None,
            "dashboard_layout": None,
            "default_install": None,
            "default_profile": None,
            "port_range_start": 8080,
        }

    def test_refuses_a_relative_folder(self) -> None:
        with pytest.raises(ValidationError, match="not an absolute path"):
            Config.model_validate({"models_dir": "models"})

    def test_accepts_an_absolute_folder(self, tmp_path: Path) -> None:
        assert Config.model_validate({"models_dir": str(tmp_path)}).models_dir == tmp_path

    def test_refuses_an_unknown_theme_and_key(self) -> None:
        with pytest.raises(ValidationError):
            Config.model_validate({"theme": "solarized"})
        with pytest.raises(ValidationError):
            Config.model_validate({"colour": "dark"})
