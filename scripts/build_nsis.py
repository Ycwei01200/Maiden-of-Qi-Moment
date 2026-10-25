"""Stage the self-contained Windows runtime and compile the NSIS installer.

This builder can run on Linux: pip downloads Windows x64 wheels, the official
CPython embeddable ZIP supplies the runtime, and makensis creates the Windows
installer executable. No Windows APIs are executed during this build.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PYTHON_VERSION = "3.13.17"
PYTHON_EMBED_URL = (
    "https://www.python.org/ftp/python/3.13.17/"
    "python-3.13.17-embed-amd64.zip"
)
PYTHON_EMBED_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
WHEEL_REQUIREMENTS = ROOT / "installer" / "windows-requirements.txt"
PYTHON_META_VERSION = "6.12.0"
PYTHON_META_WHEEL = f"PySide6=={PYTHON_META_VERSION}"
DEFAULT_STAGE = ROOT / "installer" / "stage" / "ClockworkPDF"
DEFAULT_CACHE = ROOT / "build" / "nsis-cache"
DEFAULT_RELEASE = ROOT / "release"
BRANDING_DIR = ROOT / "clockwork_pdf" / "resources" / "branding"
ICON_PNG = BRANDING_DIR / "app-icon.png"
ICON_ICO = BRANDING_DIR / "app-icon.ico"


def app_version() -> str:
    source = (ROOT / "clockwork_pdf" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', source, re.MULTILINE)
    if not match:
        raise RuntimeError("Could not read Clockwork PDF version from clockwork_pdf/__init__.py")
    return match.group(1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print("+", subprocess.list2cmdline(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def fetch(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size:
        return
    print(f"Downloading {url}", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "ClockworkPDF build tool"})
    with urllib.request.urlopen(request, timeout=120) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output)


def find_makensis(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if path.is_file():
            return path
        raise FileNotFoundError(f"makensis executable not found: {path}")
    command = shutil.which("makensis")
    if command:
        return Path(command).resolve()
    raise FileNotFoundError(
        "makensis is required to create the Windows installer. Install NSIS 3.x "
        "(for example, `sudo apt install nsis`) and rerun this script."
    )


def find_mingw_tool(explicit: str | None, names: tuple[str, ...], label: str) -> Path:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if path.is_file():
            return path
        raise FileNotFoundError(f"{label} executable not found: {path}")
    for name in names:
        command = shutil.which(name)
        if command:
            return Path(command).resolve()
    raise FileNotFoundError(
        f"{label} is required to build the branded Windows launcher. Install the x86_64 MinGW-w64 "
        "toolchain or pass its path with --launcher-compiler/--windres."
    )


def ensure_icon_ico() -> None:
    if not ICON_PNG.is_file():
        raise FileNotFoundError(f"Branding icon PNG is missing: {ICON_PNG}")
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required to create the multi-size Windows icon resource") from exc
    with Image.open(ICON_PNG) as image:
        image.convert("RGBA").save(
            ICON_ICO,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )


def build_launcher(stage: Path, compiler: Path, windres: Path) -> Path:
    source = ROOT / "launcher" / "clockwork_launcher.c"
    resource_source = ROOT / "launcher" / "clockwork_launcher.rc"
    if not source.is_file() or not resource_source.is_file():
        raise FileNotFoundError("Native launcher source or resource script is missing")
    output = stage / "ClockworkPDF.exe"
    build_dir = ROOT / "build" / "nsis-launcher"
    build_dir.mkdir(parents=True, exist_ok=True)
    resource_object = build_dir / "clockwork_launcher.res.o"
    include_paths: list[Path] = []
    library_paths: list[Path] = []
    for tool_parent in compiler.parents:
        target_root = tool_parent / "x86_64-w64-mingw32"
        target_include = target_root / "include"
        target_lib = target_root / "lib"
        common_include = tool_parent / "share" / "mingw-w64" / "include"
        if target_include.is_dir() and target_include not in include_paths:
            include_paths.append(target_include)
        if common_include.is_dir() and common_include not in include_paths:
            include_paths.append(common_include)
        if target_lib.is_dir() and target_lib not in library_paths:
            library_paths.append(target_lib)

    run([
        str(windres),
        "-F", "pe-x86-64",
        "-i", str(resource_source),
        "-O", "coff",
        "-o", str(resource_object),
    ])
    compile_command = [
        str(compiler),
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Wno-expansion-to-defined",
        "-municode", "-mwindows", "-s",
    ]
    for include_path in include_paths:
        compile_command.extend(["-I", str(include_path)])
    for library_path in library_paths:
        compile_command.extend(["-L", str(library_path)])
    compile_command.extend([
        str(source), str(resource_object), "-o", str(output),
        "-lole32", "-lshell32",
    ])
    run(compile_command)
    if not output.is_file() or not output.stat().st_size:
        raise RuntimeError("MinGW completed without producing the branded ClockworkPDF.exe launcher")
    return output


def clean_stage(stage: Path) -> None:
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "runtime" / "Lib" / "site-packages").mkdir(parents=True)
    (stage / "app").mkdir(parents=True)


def download_runtime(cache: Path) -> Path:
    archive = cache / f"python-{PYTHON_VERSION}-embed-amd64.zip"
    fetch(PYTHON_EMBED_URL, archive)
    actual = sha256(archive)
    if actual != PYTHON_EMBED_SHA256:
        raise RuntimeError(
            f"CPython embeddable archive checksum mismatch: expected {PYTHON_EMBED_SHA256}, got {actual}"
        )
    return archive


def download_wheels(cache: Path) -> tuple[Path, Path]:
    wheelhouse = cache / "windows-wheels"
    wheelhouse.mkdir(parents=True, exist_ok=True)
    common = [
        sys.executable, "-m", "pip", "download",
        "--dest", str(wheelhouse),
        "--platform", "win_amd64",
        "--python-version", "3.13",
        "--implementation", "cp",
        "--abi", "cp313",
        "--only-binary=:all:",
    ]
    run(common + ["-r", str(WHEEL_REQUIREMENTS)])
    # The application uses PySide6-Essentials directly. This small metadata
    # directory lets importlib.metadata report the user-facing PySide6 version
    # without bundling Addons, WebEngine, or the rest of the meta-wheel payload.
    run(common + ["--no-deps", PYTHON_META_WHEEL])
    return wheelhouse, find_named_wheel(wheelhouse, "pyside6-", PYTHON_META_VERSION)


def find_named_wheel(directory: Path, prefix: str, version: str) -> Path:
    normalized_version = version.replace(".", "_")
    candidates = [
        path for path in directory.glob("*.whl")
        if path.name.lower().startswith(prefix.lower())
        and (f"-{version}-" in path.name or f"_{normalized_version}-" in path.name)
    ]
    if len(candidates) != 1:
        raise FileNotFoundError(f"Expected one {prefix} {version} wheel in {directory}, found {candidates}")
    return candidates[0]


def install_wheels(wheelhouse: Path, site_packages: Path) -> None:
    command = [
        sys.executable, "-m", "pip", "install",
        "--no-index",
        "--no-deps",
        "--find-links", str(wheelhouse),
        "--target", str(site_packages),
        "--platform", "win_amd64",
        "--python-version", "3.13",
        "--implementation", "cp",
        "--abi", "cp313",
        "--only-binary=:all:",
        "-r", str(WHEEL_REQUIREMENTS),
    ]
    run(command)


def install_pyside_metadata(meta_wheel: Path, site_packages: Path) -> None:
    with zipfile.ZipFile(meta_wheel) as archive:
        members = [
            name for name in archive.namelist()
            if name.lower().startswith(f"pyside6-{PYTHON_META_VERSION}.dist-info/")
            and not name.endswith("/")
        ]
        if not members:
            raise RuntimeError(f"No PySide6 distribution metadata found in {meta_wheel.name}")
        for member in members:
            target = site_packages / member
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def copy_app(stage: Path) -> None:
    package = ROOT / "clockwork_pdf"
    target = stage / "app" / "clockwork_pdf"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        package,
        target,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", "*.pyo"),
    )


def embed_python(archive: Path, runtime: Path) -> None:
    runtime.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        for item in source.infolist():
            # The official runtime ZIP is trusted, still reject unexpected
            # absolute/traversal members before extraction.
            member = Path(item.filename)
            if member.is_absolute() or ".." in member.parts:
                raise RuntimeError(f"Unsafe path in CPython archive: {item.filename}")
        source.extractall(runtime)
    pth = runtime / "python313._pth"
    pth.write_text(
        "python313.zip\n.\n..\\app\nLib\\site-packages\nimport site\n",
        encoding="ascii",
        newline="\n",
    )


def validate_stage(stage: Path) -> None:
    required = [
        stage / "ClockworkPDF.exe",
        stage / "runtime" / "pythonw.exe",
        stage / "runtime" / "python.exe",
        stage / "runtime" / "python313.dll",
        stage / "runtime" / "python313.zip",
        stage / "runtime" / "python313._pth",
        stage / "runtime" / "Lib" / "site-packages" / "PySide6" / "QtCore.pyd",
        stage / "runtime" / "Lib" / "site-packages" / "PySide6" / "QtGui.pyd",
        stage / "runtime" / "Lib" / "site-packages" / "PySide6" / "QtWidgets.pyd",
        stage / "runtime" / "Lib" / "site-packages" / "PySide6" / "plugins" / "platforms" / "qwindows.dll",
        stage / "runtime" / "Lib" / "site-packages" / "fitz" / "__init__.py",
        stage / "runtime" / "Lib" / "site-packages" / "PIL" / "__init__.py",
        stage / "runtime" / "Lib" / "site-packages" / "win32com" / "client" / "__init__.py",
        stage / "app" / "clockwork_pdf" / "__main__.py",
        stage / "app" / "clockwork_pdf" / "resources" / "tessdata" / "chi_tra.traineddata",
        stage / "app" / "clockwork_pdf" / "resources" / "tessdata" / "eng.traineddata",
        stage / "app" / "clockwork_pdf" / "resources" / "tessdata" / "PROVENANCE.md",
        stage / "app" / "clockwork_pdf" / "resources" / "branding" / "app-icon.png",
        stage / "app" / "clockwork_pdf" / "resources" / "branding" / "app-icon.ico",
    ]
    missing = [str(path.relative_to(stage)) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("Windows payload is incomplete: " + ", ".join(missing))
    pth_text = (stage / "runtime" / "python313._pth").read_text(encoding="ascii")
    if "..\\app" not in pth_text or "Lib\\site-packages" not in pth_text or "import site" not in pth_text:
        raise RuntimeError("Embedded Python path configuration is incomplete")


def file_inventory(root: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == "BUILD-MANIFEST.json":
            continue
        records.append({
            "path": path.relative_to(root).as_posix(),
            "size": path.stat().st_size,
            "sha256": sha256(path),
        })
    return records


def package_inventory(wheelhouse: Path) -> list[dict[str, object]]:
    return [
        {"filename": path.name, "size": path.stat().st_size, "sha256": sha256(path)}
        for path in sorted(wheelhouse.glob("*.whl"))
    ]


def compile_installer(makensis: Path, release: Path, version: str) -> Path:
    release.mkdir(parents=True, exist_ok=True)
    output = release / f"ClockworkPDF-Setup-{version}.exe"
    if output.exists():
        output.unlink()
    env = os.environ.copy()
    if not env.get("NSISDIR"):
        candidate = makensis.parents[1] / "share" / "nsis"
        if candidate.is_dir():
            env["NSISDIR"] = str(candidate)
    file_version = ".".join(version.split(".")[:3] + ["0"])
    run([
        str(makensis), "-NOCD", "-V3", f"-DAPP_VERSION={version}",
        f"-DFILE_VERSION={file_version}", "installer/clockwork_pdf.nsi",
    ], env=env)
    if not output.is_file() or not output.stat().st_size:
        raise RuntimeError(f"makensis completed without producing {output.relative_to(ROOT)}")
    return output


def verify_pe(path: Path) -> dict[str, object]:
    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise RuntimeError("Installer does not have a Windows MZ executable header")
    pe_offset = int.from_bytes(data[0x3C:0x40], "little")
    if pe_offset + 6 > len(data) or data[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise RuntimeError("Installer does not contain a valid PE signature")
    machine = int.from_bytes(data[pe_offset + 4:pe_offset + 6], "little")
    machine_name = {0x014C: "x86", 0x8664: "x64", 0xAA64: "ARM64"}.get(machine, f"0x{machine:04x}")
    return {"pe_machine": machine_name, "size": len(data), "sha256": sha256(path)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makensis", help="Path to NSIS 3.x makensis executable")
    parser.add_argument("--launcher-compiler", help="Path to the x86_64 MinGW-w64 GCC cross compiler")
    parser.add_argument("--windres", help="Path to the x86_64 MinGW-w64 windres resource compiler")
    parser.add_argument("--stage-only", action="store_true", help="Prepare payload without compiling an installer")
    parser.add_argument("--stage-dir", type=Path, default=DEFAULT_STAGE)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    args = parser.parse_args()

    stage = args.stage_dir.resolve()
    cache = args.cache_dir.resolve()
    release = DEFAULT_RELEASE
    cache.mkdir(parents=True, exist_ok=True)
    archive = download_runtime(cache)
    wheelhouse, pyside_meta_wheel = download_wheels(cache)
    version = app_version()

    ensure_icon_ico()
    clean_stage(stage)
    embed_python(archive, stage / "runtime")
    install_wheels(wheelhouse, stage / "runtime" / "Lib" / "site-packages")
    install_pyside_metadata(pyside_meta_wheel, stage / "runtime" / "Lib" / "site-packages")
    copy_app(stage)
    compiler = find_mingw_tool(
        args.launcher_compiler,
        ("x86_64-w64-mingw32-gcc", "x86_64-w64-mingw32-gcc-posix", "x86_64-w64-mingw32-gcc-13-posix"),
        "MinGW-w64 GCC",
    )
    windres = find_mingw_tool(
        args.windres,
        ("x86_64-w64-mingw32-windres", "x86_64-w64-mingw32ucrt-windres"),
        "MinGW-w64 windres",
    )
    launcher = build_launcher(stage, compiler, windres)
    validate_stage(stage)

    manifest = {
        "product": "Clockwork PDF",
        "product_version": version,
        "target": "Windows x64, CPython embeddable runtime",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "runtime": {
            "version": PYTHON_VERSION,
            "url": PYTHON_EMBED_URL,
            "sha256": sha256(archive),
        },
        "branded_launcher": {
            "filename": launcher.name,
            "size": launcher.stat().st_size,
            "sha256": sha256(launcher),
            "source": "launcher/clockwork_launcher.c",
        },
        "pyside6_metadata_wheel": {
            "filename": pyside_meta_wheel.name,
            "sha256": sha256(pyside_meta_wheel),
            "installed": "dist-info only; QtCore/Gui/Widgets come from PySide6-Essentials",
        },
        "wheels": package_inventory(wheelhouse),
        "staged_files": file_inventory(stage),
    }
    (stage / "BUILD-MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if args.stage_only:
        print(f"Staged Windows payload at {stage}")
        return 0

    makensis = find_makensis(args.makensis)
    installer = compile_installer(makensis, release, version)
    pe = verify_pe(installer)
    source_packager = ROOT / "scripts" / "package_source.py"
    if source_packager.is_file():
        run([sys.executable, str(source_packager)])
    source_archive = release / f"ClockworkPDF-{version}-source.zip"
    stage_manifest = json.loads((stage / "BUILD-MANIFEST.json").read_text(encoding="utf-8"))
    release_manifest = {
        "product": "Clockwork PDF",
        "product_version": version,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "build_host": sys.platform,
        "compiler": str(makensis),
        "runtime_sha256": sha256(archive),
        "installer": {"filename": installer.name, **pe},
        "staged_manifest_sha256": sha256(stage / "BUILD-MANIFEST.json"),
        "branded_launcher": stage_manifest.get("branded_launcher"),
        "branding_icons": [
            item for item in stage_manifest.get("staged_files", [])
            if item.get("path", "").startswith("app/clockwork_pdf/resources/branding/")
        ],
    }
    if not source_archive.is_file():
        raise FileNotFoundError(f"Versioned source archive was not created: {source_archive}")
    release_manifest["source_archive"] = {
        "filename": source_archive.name,
        "size": source_archive.stat().st_size,
        "sha256": sha256(source_archive),
    }
    (release / f"ClockworkPDF-Setup-{version}.manifest.json").write_text(
        json.dumps(release_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"Installer: {installer} ({pe['size']:,} bytes, {pe['pe_machine']}, SHA256 {pe['sha256']})")
    print(f"Manifest: {release / f'ClockworkPDF-Setup-{version}.manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

