"""Tests of the GGUF metadata read, on real small files and on one 3 GiB file."""

import gc
import time
from pathlib import Path

import numpy as np
import psutil
import pytest
from gguf import GGMLQuantizationType, GGUFWriter

from tests.files.gguf_files import make_gguf
from yyama.files.gguf_meta import (
    GgufMetadata,
    GgufReadError,
    quantization_name,
    read_gguf_metadata,
    read_gguf_metadata_or_warn,
)


def test_reads_the_stored_values(tmp_path: Path) -> None:
    file = make_gguf(tmp_path / "m.gguf", arch="qwen3", name="Qwen3 Test", context_length=40960)

    assert read_gguf_metadata(file) == GgufMetadata(
        display_name="Qwen3 Test",
        architecture="qwen3",
        context_length=40960,
        block_count=32,
        quantization="Q4_K_M",
    )


def test_a_missing_key_is_none(tmp_path: Path) -> None:
    file = make_gguf(
        tmp_path / "m.gguf", name=None, context_length=None, block_count=None, file_type=None
    )

    assert read_gguf_metadata(file) == GgufMetadata(architecture="llama")


@pytest.mark.parametrize(
    ("file_type", "name"), [(0, "F32"), (1, "F16"), (7, "Q8_0"), (18, "Q6_K"), (32, "BF16")]
)
def test_quantization_names(file_type: int, name: str) -> None:
    assert quantization_name(file_type) == name


def test_an_unknown_file_type_keeps_its_number() -> None:
    assert quantization_name(9999) == "ftype 9999"


@pytest.mark.parametrize(
    "content", [b"", b"not a gguf file at all", b"GGUF", b"GGUF\x03\x00\x00\x00" + b"\xff" * 16]
)
def test_a_file_that_cannot_be_parsed_raises_one_error(tmp_path: Path, content: bytes) -> None:
    file = tmp_path / "bad.gguf"
    file.write_bytes(content)

    with pytest.raises(GgufReadError, match=r"bad\.gguf"):
        read_gguf_metadata(file)


def test_a_truncated_file_raises_one_error(tmp_path: Path) -> None:
    good = make_gguf(tmp_path / "good.gguf")
    cut = tmp_path / "cut.gguf"
    cut.write_bytes(good.read_bytes()[:40])

    with pytest.raises(GgufReadError):
        read_gguf_metadata(cut)


def test_a_file_that_does_not_exist_raises_one_error(tmp_path: Path) -> None:
    with pytest.raises(GgufReadError):
        read_gguf_metadata(tmp_path / "none.gguf")


def test_or_warn_gives_empty_metadata_and_a_warning(tmp_path: Path) -> None:
    file = tmp_path / "bad.gguf"
    file.write_bytes(b"junk")

    metadata, warning = read_gguf_metadata_or_warn(file)

    assert metadata == GgufMetadata()
    assert warning is not None
    assert "bad.gguf" in warning
    assert "without metadata" in warning


def test_the_file_can_be_deleted_after_the_read(tmp_path: Path) -> None:
    # On Windows a live memory map blocks the delete, and `files rm` follows a read.
    file = make_gguf(tmp_path / "m.gguf")
    read_gguf_metadata(file)

    file.unlink()

    assert not file.exists()


def test_a_multi_gigabyte_file_opens_fast_and_is_not_read(tmp_path: Path) -> None:
    # A header that declares a 3 GiB tensor, then the file is extended to that size. If the
    # reader read tensor data, this would take seconds and grow the memory by 3 GiB.
    size = 3 * 1024**3
    file = tmp_path / "big.gguf"
    writer = GGUFWriter(file, "llama")
    writer.add_name("Big")
    writer.add_context_length(131072)
    writer.add_block_count(80)
    writer.add_file_type(15)
    writer.add_tensor_info(
        "blk.0.w", (size // 2,), np.dtype(np.float16), size, GGMLQuantizationType.F16
    )
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_ti_data_to_file()
    writer.close()
    # A write of the last byte, not `truncate()`: on Windows, Python's `truncate()` writes every
    # zero byte of the extension (3 s and 3 GiB of disk writes here). After the write of one
    # byte, the file has the same size; Linux keeps it sparse, and NTFS writes no zeros.
    with file.open("r+b") as handle:
        handle.seek(file.stat().st_size + 64 + size - 1)
        handle.write(b"\0")
    try:
        assert file.stat().st_size > size
        gc.collect()
        process = psutil.Process()
        before = process.memory_info().rss

        started = time.perf_counter()
        metadata = read_gguf_metadata(file)
        elapsed = time.perf_counter() - started

        assert metadata.context_length == 131072
        assert metadata.block_count == 80
        assert elapsed < 5.0
        assert process.memory_info().rss - before < 200 * 1024**2
    finally:
        # NTFS keeps 3 GiB of disk for the file, and pytest keeps the folders of three runs.
        file.unlink()
