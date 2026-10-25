"""Package the built Windows setup with a short guide and publish checksums."""

from __future__ import annotations

import hashlib
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "release"
SETUP = RELEASE / "ClockworkPDF-Setup-0.1.1.exe"
SOURCE = RELEASE / "ClockworkPDF-0.1.1-source.zip"
WINDOWS_ZIP = RELEASE / "ClockworkPDF-0.1.1-Windows.zip"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    if not SETUP.is_file() or SETUP.stat().st_size == 0:
        raise FileNotFoundError(f"Build the Windows installer first: {SETUP}")
    if not SOURCE.is_file() or SOURCE.stat().st_size == 0:
        raise FileNotFoundError(f"Create the source archive first: {SOURCE}")
    contents = [
        (SETUP, "Setup.exe"),
        (ROOT / "QUICK_START.md", "QUICK_START.md"),
    ]
    manifest = RELEASE / "ClockworkPDF-Setup-0.1.1.manifest.json"
    if manifest.is_file():
        contents.append((manifest, manifest.name))
    with zipfile.ZipFile(WINDOWS_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for source, name in contents:
            if not source.is_file():
                raise FileNotFoundError(source)
            archive.write(source, name)

    checksum_paths = [SETUP, WINDOWS_ZIP, SOURCE]
    lines = [f"{sha256(path)}  {path.name}" for path in checksum_paths]
    checksums = RELEASE / "SHA256SUMS-0.1.1.txt"
    checksums.write_text("\n".join(lines) + "\n", encoding="ascii")
    print(WINDOWS_ZIP)
    print(checksums)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
