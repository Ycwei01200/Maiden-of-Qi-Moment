"""Create a clean source-only release archive."""

from __future__ import annotations

from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "release" / "ClockworkPDF-0.1.1-source.zip"
EXCLUDED_PARTS = {
    ".git",
    ".pytest_cache",
    ".venv-build",
    "__pycache__",
    "build",
    "dist",
    "release",
    ".scratch",
    "wheelhouse",
    "wheelhouses",
    "runtime",
    "stage",
    "clockwork",  # retired duplicate package name; app package is clockwork_pdf
}


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if OUTPUT.exists():
        OUTPUT.unlink()
    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file() or any(part in EXCLUDED_PARTS for part in path.relative_to(ROOT).parts):
                continue
            archive.write(path, Path("ClockworkPDF") / path.relative_to(ROOT))
    print(OUTPUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
