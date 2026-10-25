"""Output handling shared by the local engines."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
from typing import Callable, Iterator

Progress = Callable[[int, str], None] | None


def notify(progress: Progress, percent: int, message: str) -> None:
    if progress is not None:
        progress(max(0, min(100, int(percent))), message)


def prepare_dir(output_dir: str) -> Path:
    if not output_dir:
        raise ValueError("An output folder is required.")
    folder = Path(output_dir).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.is_dir():
        raise NotADirectoryError(f"Output folder is not a directory: {folder}")
    return folder.resolve()


def safe_filename(filename: str) -> str:
    """Accept a leaf filename only; never let options escape the output folder."""
    candidate = Path(filename)
    if candidate.name != filename or "/" in filename or "\\" in filename or filename in {"", ".", ".."}:
        raise ValueError("Output names must be a simple file name.")
    return filename


@contextmanager
def output_slot(output_dir: Path, filename: str) -> Iterator[tuple[Path, Path]]:
    """Reserve a unique final name and atomically publish a completed file."""
    filename = safe_filename(filename)
    desired = output_dir / filename
    stem, suffix = desired.stem, desired.suffix
    index = 1
    while True:
        candidate = desired if index == 1 else output_dir / f"{stem} ({index}){suffix}"
        try:
            descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            final_path = candidate
            break
        except FileExistsError:
            index += 1

    try:
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".clockwork-", suffix=suffix or ".tmp", dir=output_dir
        )
    except Exception:
        final_path.unlink(missing_ok=True)
        raise
    os.close(descriptor)
    temp_path = Path(temp_name)
    committed = False
    try:
        yield temp_path, final_path
        if not temp_path.is_file():
            raise RuntimeError("The operation did not create its output file.")
        os.replace(temp_path, final_path)
        committed = True
    finally:
        temp_path.unlink(missing_ok=True)
        if not committed:
            final_path.unlink(missing_ok=True)
