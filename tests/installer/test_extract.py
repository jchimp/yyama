import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from tests.installer.helpers import LINUX, WIN, make_archive
from yyama.core.errors import YyamaError
from yyama.installer.extract import assert_safe_entries, extract_archive, find_server, strip_depth


def names(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


class TestAssertSafeEntries:
    def test_accepts_normal_entries(self) -> None:
        assert_safe_entries(["llama-b1/", "llama-b1/llama-server", "a..b/file", "./x"], "a.zip")

    @pytest.mark.parametrize(
        "entry", ["../evil", "llama/../../evil", "/etc/passwd", "C:\\Windows\\evil.dll", "a\\..\\b"]
    )
    def test_refuses_an_entry_that_leaves_the_folder(self, entry: str) -> None:
        with pytest.raises(YyamaError, match="points outside the install folder"):
            assert_safe_entries(["ok.txt", entry], "a.zip")


class TestStripDepth:
    def test_is_1_when_all_entries_are_in_one_folder(self) -> None:
        assert strip_depth(["llama-b1/", "llama-b1/llama-server", "llama-b1/lib/x.so"]) == 1

    def test_is_0_for_a_flat_archive_or_for_more_than_one_top_folder(self) -> None:
        assert strip_depth(["llama-server.exe", "llama.dll"]) == 0
        assert strip_depth(["a/x", "b/y"]) == 0
        assert strip_depth(["a/x", "LICENSE"]) == 0
        assert strip_depth([]) == 0


class TestExtract:
    def test_extracts_a_flat_zip(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.zip"
        archive.write_bytes(make_archive("a.zip", {"llama-server.exe": b"x", "bin/b.dll": b"y"}))
        extract_archive(archive, tmp_path / "out")
        assert names(tmp_path / "out") == ["bin/b.dll", "llama-server.exe"]

    def test_removes_the_single_top_folder_of_a_zip(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.zip"
        archive.write_bytes(
            make_archive("a.zip", {"top/llama-server.exe": b"x", "top/l.dll": b"y"})
        )
        extract_archive(archive, tmp_path / "out")
        assert names(tmp_path / "out") == ["l.dll", "llama-server.exe"]

    def test_removes_the_top_folder_of_a_tar_gz(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.tar.gz"
        archive.write_bytes(make_archive("a.tar.gz", {"llama-server": b"x", "lib/l.so": b"y"}))
        extract_archive(archive, tmp_path / "out")
        assert names(tmp_path / "out") == ["lib/l.so", "llama-server"]

    def test_puts_the_files_of_two_archives_in_one_folder(self, tmp_path: Path) -> None:
        # The programs and the CUDA runtime come in two archives with different top folders.
        main, runtime = tmp_path / "main.tar.gz", tmp_path / "runtime.tar.gz"
        main.write_bytes(make_archive("main.tar.gz", {"llama-server": b"x"}))
        runtime.write_bytes(make_archive("runtime.tar.gz", {"libcudart.so": b"y"}))
        extract_archive(main, tmp_path / "out")
        extract_archive(runtime, tmp_path / "out")
        assert names(tmp_path / "out") == ["libcudart.so", "llama-server"]

    def test_refuses_a_zip_entry_outside_the_folder(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("ok.txt", b"x")
            bundle.writestr("../../evil.exe", b"x")
        with pytest.raises(YyamaError, match="points outside the install folder"):
            extract_archive(archive, tmp_path / "out")
        assert not (tmp_path / "evil.exe").exists()
        assert names(tmp_path / "out") == []

    def test_refuses_a_tar_entry_outside_the_folder(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            info = tarfile.TarInfo("../evil.txt")
            info.size = 1
            bundle.addfile(info, io.BytesIO(b"x"))
        with pytest.raises(YyamaError, match="points outside the install folder"):
            extract_archive(archive, tmp_path / "out")
        assert not (tmp_path / "evil.txt").exists()

    def test_refuses_a_tar_link_that_leaves_the_folder(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            link = tarfile.TarInfo("top/lib.so")
            link.type = tarfile.SYMTYPE
            link.linkname = "../../outside"
            bundle.addfile(link)
        with pytest.raises(YyamaError, match=r"Could not extract archive a\.tar\.gz"):
            extract_archive(archive, tmp_path / "out")

    def test_refuses_a_file_that_is_not_an_archive(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.zip"
        archive.write_bytes(b"this is not a zip")
        with pytest.raises(YyamaError, match=r"Could not extract archive a\.zip"):
            extract_archive(archive, tmp_path / "out")

    def test_refuses_an_empty_archive(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.zip"
        archive.write_bytes(make_archive("a.zip", {}))
        with pytest.raises(YyamaError, match="is empty"):
            extract_archive(archive, tmp_path / "out")

    def test_refuses_an_unknown_archive_type(self, tmp_path: Path) -> None:
        archive = tmp_path / "a.7z"
        archive.write_bytes(b"x")
        with pytest.raises(YyamaError, match=r"not a \.zip or \.tar\.gz"):
            extract_archive(archive, tmp_path / "out")


class TestFindServer:
    def test_prefers_the_program_nearest_to_the_root(self, tmp_path: Path) -> None:
        (tmp_path / "extra" / "bin").mkdir(parents=True)
        (tmp_path / "extra" / "bin" / "llama-server.exe").write_bytes(b"x")
        (tmp_path / "ggml-rpc-server.exe").write_bytes(b"x")
        assert find_server(tmp_path, WIN) == "extra/bin/llama-server.exe"
        (tmp_path / "llama-server.exe").write_bytes(b"x")
        assert find_server(tmp_path, WIN) == "llama-server.exe"

    def test_looks_for_the_name_of_the_system(self, tmp_path: Path) -> None:
        (tmp_path / "llama-server.exe").write_bytes(b"x")
        assert find_server(tmp_path, LINUX) is None
        (tmp_path / "llama-server").write_bytes(b"x")
        assert find_server(tmp_path, LINUX) == "llama-server"
