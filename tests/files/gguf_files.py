"""Build small real GGUF files for the tests, with `gguf.GGUFWriter`. No binary fixture in git."""

from pathlib import Path

from gguf import GGUFWriter

from yyama.core.paths import Paths


def make_gguf(
    path: Path,
    *,
    arch: str = "llama",
    name: str | None = "Test Model",
    context_length: int | None = 4096,
    block_count: int | None = 32,
    file_type: int | None = 15,
    pad_bytes: int = 0,
) -> Path:
    """Write a GGUF file that has metadata and no tensors.

    Args:
        path: The file to write. Its folder is made.
        arch: `general.architecture`.
        name: `general.name`. None leaves it out.
        context_length: `<arch>.context_length`. None leaves it out.
        block_count: `<arch>.block_count`. None leaves it out.
        file_type: `general.file_type`. None leaves it out.
        pad_bytes: Zero bytes to add at the end, to give the file a size.

    Returns:
        The path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = GGUFWriter(path, arch)
    if name is not None:
        writer.add_name(name)
    if context_length is not None:
        writer.add_context_length(context_length)
    if block_count is not None:
        writer.add_block_count(block_count)
    if file_type is not None:
        writer.add_file_type(file_type)
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_ti_data_to_file()
    writer.close()
    if pad_bytes:
        with path.open("ab") as handle:
            handle.write(b"\0" * pad_bytes)
    return path


def add_file(paths: Paths, record_path: str, *, pad_bytes: int = 0) -> Path:
    """Write a GGUF file at a path relative to the models folder. See `make_gguf`."""
    return make_gguf(paths.model_path(record_path), pad_bytes=pad_bytes)
