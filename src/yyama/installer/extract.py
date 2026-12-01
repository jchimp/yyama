"""Extract release archives (zip and tar.gz) and find `llama-server`.

The standard library does the work, not a `tar` program: nothing depends on which `tar` is
installed, and no child process is needed.
"""

import shutil
import tarfile
import zipfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from yyama.core.errors import YyamaError
from yyama.installer.assets import Target


def assert_safe_entries(entries: Sequence[str], archive_name: str) -> None:
    """Refuse archive entries that would be written outside the destination folder.

    The check is the same for every archive type, and does not depend on the behavior of the
    library that extracts.

    Args:
        entries: The entry names.
        archive_name: The archive file name, for the message.

    Raises:
        YyamaError: An entry is absolute, has a drive letter, or has `..`.
    """
    for entry in entries:
        name = entry.replace("\\", "/")
        parts = name.split("/")
        if name.startswith("/") or (len(name) > 1 and name[1] == ":") or ".." in parts:
            raise YyamaError(
                f"Archive {archive_name} has an entry that points outside the install folder: "
                f"'{entry}'."
            )


def strip_depth(entries: Sequence[str]) -> int:
    """Return 1 when every entry is inside one top-level folder, else 0.

    The tar.gz assets put all files in one folder (`llama-b12800/`), and the CUDA runtime
    archive uses a different folder name. Removing that level puts the programs and the runtime
    libraries in the same folder, where the loader finds them.
    """
    top: str | None = None
    for entry in entries:
        name = entry.replace("\\", "/").removeprefix("./")
        first, slash, _ = name.partition("/")
        if not slash:
            # A file at the root of the archive.
            return 0
        if top is not None and first != top:
            return 0
        top = first
    return 0 if top is None else 1


def _stripped(name: str, depth: int) -> str:
    parts = [part for part in name.replace("\\", "/").split("/") if part not in ("", ".")]
    return "/".join(parts[depth:])


def _extract_zip(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        infos = bundle.infolist()
        names = [info.filename for info in infos]
        if not names:
            raise YyamaError(f"Archive {archive.name} is empty.")
        assert_safe_entries(names, archive.name)
        depth = strip_depth(names)
        root = destination.resolve()
        for info in infos:
            relative = _stripped(info.filename, depth)
            if not relative:
                continue
            target = destination / PurePosixPath(relative)
            if not target.resolve().is_relative_to(root):
                raise YyamaError(
                    f"Archive {archive.name} has an entry that points outside the install "
                    f"folder: '{info.filename}'."
                )
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)


def _extract_tar(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, "r:*") as bundle:
        members = bundle.getmembers()
        if not members:
            raise YyamaError(f"Archive {archive.name} is empty.")
        assert_safe_entries([member.name for member in members], archive.name)
        depth = strip_depth([member.name for member in members])

        def strip_and_check(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo | None:
            relative = _stripped(member.name, depth)
            if not relative:
                return None
            # A hard link names another entry by its archive path, so it loses the folder too.
            linkname = _stripped(member.linkname, depth) if member.islnk() else member.linkname
            changed = member.replace(name=relative, linkname=linkname, deep=False)
            # The `data` filter refuses links that leave the folder, device files, and
            # setuid bits. It is what makes the Linux archives (with library links) safe.
            return tarfile.data_filter(changed, path)

        bundle.extractall(destination, members=members, filter=strip_and_check)


def extract_archive(archive: Path, destination: Path) -> None:
    """Extract one archive into a folder, after a check of its entry names.

    A single top-level folder of the archive is removed, so that the files of several archives
    (the programs and the CUDA runtime) end in one folder.

    Args:
        archive: A `.zip` or `.tar.gz` file.
        destination: The folder. It is created when it does not exist.

    Raises:
        YyamaError: The archive is not readable, is empty, has an unsafe entry, or has a type
            that yyama does not read.
    """
    destination.mkdir(parents=True, exist_ok=True)
    name = archive.name
    try:
        if name.endswith(".zip"):
            _extract_zip(archive, destination)
        elif name.endswith(".tar.gz"):
            _extract_tar(archive, destination)
        else:
            raise YyamaError(f"Archive {name} is not a .zip or .tar.gz file.")
    except (zipfile.BadZipFile, tarfile.TarError, EOFError) as error:
        raise YyamaError(f"Could not extract archive {name}: {error}") from error
    except OSError as error:
        raise YyamaError(f"Could not extract archive {name}: {error}") from error


def find_server(root: Path, target: Target) -> str | None:
    """Find the `llama-server` program in an extracted install.

    Args:
        root: The folder of the install.
        target: The system. Windows programs end in `.exe`.

    Returns:
        The path relative to `root`, with `/` separators, so that the stored value is the same
        on every system. None when the folder has none.
    """
    wanted = "llama-server.exe" if target.os == "win" else "llama-server"
    found: list[str] = []
    for path in root.rglob(wanted):
        # A link that is named llama-server but points nowhere must not count, so a link is
        # accepted only when its target exists.
        if path.is_file():
            found.append(path.relative_to(root).as_posix())
    # The shortest path is the real program when an archive also has a copy in a subfolder.
    found.sort(key=lambda text: (text.count("/"), text))
    return found[0] if found else None
