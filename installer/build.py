#!/usr/bin/env python3
"""Builds the MooHopper installer for the machine it runs on.

    macOS    -> installer/dist/MooHopper_Setup_Mac_<arch>_<version>_<date>.pkg
    Windows  -> installer/dist/MooHopper_Setup_<version>_<date>.exe   (needs Inno Setup 6)
                installer/dist/MooHopper_Windows_<version>_<date>.zip (spare: unzip by hand)

The installer holds the Grasshopper plug-in together with its own Python environment (a
standalone CPython with moohopper and its dependencies already installed), and puts them
in the user's Grasshopper Libraries folder. Nothing runs on the user's machine at install
time and nothing is downloaded there; the only thing they need beforehand is Rhino 8.

    python installer/build.py            build
    python installer/build.py --lock     first rewrite installer/requirements.lock with
                                         the newest versions of the dependencies

Requires Python 3.9+, the .NET SDK and a network connection (downloads are cached in
installer/build/downloads). See docs/インストーラ作成.md.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

# The Python that gets bundled: https://github.com/astral-sh/python-build-standalone
# To change it, pick a release that has the version for every platform below and copy
# the SHA-256 of each archive from the release page.
PYTHON_VERSION = "3.13.18"
PYTHON_RELEASE = "20261215"
PYTHON_BUILDS = {
    ("Darwin", "arm64"): ("aarch64-apple-darwin", "d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8"),
    ("Darwin", "x86_64"): ("x86_64-apple-darwin", "f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0"),
    ("Windows", "AMD64"): ("x86_64-pc-windows-msvc", "8eeb270d51cc9cd544cb6c314719f170b251859b61016ec7915494d016ef5932"),
}

IDENTIFIER = "io.github.design-engineering-laboratory-ku.moohopper"
# Grasshopper's per-user plug-in folder on macOS, relative to the home directory.
MAC_LIBRARIES = (
    "/Library/Application Support/McNeel/Rhinoceros/8.0/Plug-ins/"
    "Grasshopper (b45a29b1-4343-4035-989e-044e8580d9cf)/Libraries"
)
BUNDLED_MARKER = "MOOHOPPER_BUNDLED"  # keep in step with moohopper/cli.py

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / "build"
DIST = HERE / "dist"
LOCK = HERE / "requirements.lock"
STAGE = BUILD / "stage" / "MooHopper"

WINDOWS = platform.system() == "Windows"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--lock", action="store_true", help="rewrite requirements.lock from the newest versions")
    args = parser.parse_args()

    key = (platform.system(), platform.machine())
    if key not in PYTHON_BUILDS:
        fail(f"no bundled Python is configured for {key[0]} {key[1]}")
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    stamp = datetime.date.today().strftime("%Y%m%d")

    for folder in (BUILD / "stage", BUILD / "gha", BUILD / "pkg"):
        shutil.rmtree(folder, ignore_errors=True)
    STAGE.mkdir(parents=True)
    DIST.mkdir(exist_ok=True)

    step(f"Python {PYTHON_VERSION} ({key[0]} {key[1]})")
    python = stage_python(*PYTHON_BUILDS[key])

    step(f"moohopper {version} and its dependencies")
    install_packages(python, update_lock=args.lock)
    (STAGE / "python" / BUNDLED_MARKER).write_text(f"{version}\n", encoding="utf-8")
    # Launchers that pip generates start with the absolute path of this build folder and
    # would not work once installed. The plug-in runs "python -m moohopper", so only the
    # interpreter needs to stay.
    if WINDOWS:
        shutil.rmtree(STAGE / "python" / "Scripts", ignore_errors=True)
    else:
        for script in (STAGE / "python" / "bin").iterdir():
            if not script.name.startswith("python"):
                script.unlink()
    # The check a builder would otherwise do by hand on every build: the staged
    # environment runs an optimization step using nothing from this machine.
    run([str(python), "-m", "moohopper", "doctor", "--require-bundled"], env=isolated_env())

    step("Grasshopper plug-in")
    # Rebuilt every time, so a stale .gha from an earlier build can never be shipped.
    run(["dotnet", "build", str(ROOT / "grasshopper" / "src" / "MooHopper.Grasshopper"),
         "--configuration", "Release", "--output", str(BUILD / "gha"), "--nologo", "--verbosity", "quiet"])
    for name in ("MooHopper.gha", "MooHopper.Client.dll"):
        shutil.copy2(BUILD / "gha" / name, STAGE / name)

    step("package")
    outputs = package_windows(version, stamp) if WINDOWS else package_mac(version, stamp, key[1])
    staged = sum(f.stat().st_size for f in STAGE.rglob("*") if f.is_file())
    print(f"installed size: {staged / 1e6:.0f} MB")
    for output in outputs:
        print(f"built {output} ({output.stat().st_size / 1e6:.0f} MB)")
    return 0


# --- the bundled Python -------------------------------------------------------


def stage_python(triple: str, sha256: str) -> Path:
    archive = f"cpython-{PYTHON_VERSION}+{PYTHON_RELEASE}-{triple}-install_only_stripped.tar.gz"
    cached = BUILD / "downloads" / archive
    if not cached.exists():
        cached.parent.mkdir(parents=True, exist_ok=True)
        url = (
            "https://github.com/astral-sh/python-build-standalone/releases/download/"
            f"{PYTHON_RELEASE}/{archive.replace('+', '%2B')}"
        )
        partial = cached.with_suffix(".part")
        with urllib.request.urlopen(url) as response, open(partial, "wb") as file:
            shutil.copyfileobj(response, file)
        partial.replace(cached)
    actual = hashlib.sha256(cached.read_bytes()).hexdigest()
    if actual != sha256:
        fail(f"{cached} has SHA-256 {actual}, expected {sha256}. Delete it and build again.")
    with tarfile.open(cached) as tar:  # unpacks to STAGE/python
        tar.extractall(STAGE, filter="tar") if sys.version_info >= (3, 12) else tar.extractall(STAGE)
    return STAGE / "python" / ("python.exe" if WINDOWS else "bin/python3")


def install_packages(python: Path, update_lock: bool) -> None:
    pip = [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-warn-script-location"]
    if update_lock:
        run(pip + [str(ROOT / "core")], env=isolated_env())
        frozen = run([str(python), "-m", "pip", "freeze", "--exclude", "moohopper"],
                     env=isolated_env(), capture=True).splitlines()
        # pip freeze only lists what this platform needs. Lines for other platforms carry
        # a marker ("; sys_platform == ...") and are kept from the existing file.
        mine = {line.split("==")[0].lower() for line in frozen}
        kept = [
            line for line in (LOCK.read_text(encoding="utf-8").splitlines() if LOCK.exists() else [])
            if ";" in line and line.split("==")[0].lower() not in mine
        ]
        LOCK.write_text("\n".join(sorted(frozen + kept, key=str.lower)) + "\n", encoding="utf-8")
        print(f"rewrote {LOCK}")
    else:
        run(pip + ["--requirement", str(LOCK)], env=isolated_env())
        run(pip + ["--no-deps", str(ROOT / "core")], env=isolated_env())
    # Fails when the lock file lacks something this platform needs (a dependency that
    # only exists on Windows, say), instead of shipping an environment that breaks later.
    run([str(python), "-m", "pip", "check", "--disable-pip-version-check"], env=isolated_env())


def isolated_env() -> dict[str, str]:
    """This machine's environment without anything that points Python or pip elsewhere."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("PYTHON", "PIP_", "CONDA"))
        and key.upper() not in ("VIRTUAL_ENV", "__PYVENV_LAUNCHER__")
    }
    env["PYTHONNOUSERSITE"] = "1"
    env["PIP_CONFIG_FILE"] = os.devnull
    env["PYTHONUTF8"] = "1"
    return env


# --- packaging ----------------------------------------------------------------


def package_mac(version: str, stamp: str, arch: str) -> list[Path]:
    work = BUILD / "pkg"
    work.mkdir(parents=True)
    scripts = work / "scripts"
    shutil.copytree(HERE / "macos" / "scripts", scripts)
    for script in scripts.iterdir():
        script.chmod(0o755)
    # Files copied from a download can carry the quarantine flag; it must not be packaged.
    subprocess.run(["xattr", "-cr", str(BUILD / "stage")], check=False)
    run(["pkgbuild", "--quiet", "--root", str(BUILD / "stage"), "--install-location", MAC_LIBRARIES,
         "--scripts", str(scripts), "--identifier", IDENTIFIER, "--version", version,
         str(work / "MooHopper-files.pkg")])
    (work / "distribution.xml").write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
  <title>MooHopper {version}</title>
  <options customize="never" hostArchitectures="{arch}"/>
  <!-- Installs into the user's own Library ("Install for me only"); no administrator
       password is asked for, and the scripts run as that user. -->
  <domains enable_currentUserHome="true" enable_localSystem="false" enable_anywhere="false"/>
  <choices-outline><line choice="default"/></choices-outline>
  <choice id="default"><pkg-ref id="{IDENTIFIER}"/></choice>
  <pkg-ref id="{IDENTIFIER}" version="{version}">MooHopper-files.pkg</pkg-ref>
</installer-gui-script>
""",
        encoding="utf-8",
    )
    output = DIST / f"MooHopper_Setup_Mac_{arch}_{version}_{stamp}.pkg"
    run(["productbuild", "--quiet", "--distribution", str(work / "distribution.xml"),
         "--package-path", str(work), str(output)])
    return [output]


def package_windows(version: str, stamp: str) -> list[Path]:
    outputs = []
    archive = DIST / f"MooHopper_Windows_{version}_{stamp}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as file:
        for path in sorted(STAGE.rglob("*")):
            if path.is_file():
                file.write(path, Path("MooHopper") / path.relative_to(STAGE))
    outputs.append(archive)

    compiler = shutil.which("ISCC") or next(
        (str(path) for path in (
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        ) if path.is_file()),
        None,
    )
    if compiler is None:
        print("warning: Inno Setup 6 was not found, so only the zip was built. "
              "Install it from https://jrsoftware.org/isdl.php and build again for the Setup.exe.")
        return outputs
    name = f"MooHopper_Setup_{version}_{stamp}"
    run([compiler, "/Qp", f"/DMyAppVersion={version}", f"/DSourceDir={STAGE}", f"/DOutputDir={DIST}",
         f"/DOutputName={name}", str(HERE / "windows" / "MooHopper.iss")])
    outputs.insert(0, DIST / f"{name}.exe")
    return outputs


# --- helpers ------------------------------------------------------------------


def run(command: list[str], env: dict[str, str] | None = None, capture: bool = False) -> str:
    # Tools such as dotnet print in the system language; on a Japanese Windows that is not
    # UTF-8, and reading it with the wrong codec would stop the build.
    result = subprocess.run(command, env=env, text=True, encoding="utf-8", errors="replace",
                            stdout=subprocess.PIPE if capture else None)
    if result.returncode != 0:
        fail(f"command failed with exit code {result.returncode}: {' '.join(command)}")
    return result.stdout or ""


def step(title: str) -> None:
    print(f"== {title}", flush=True)


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


if __name__ == "__main__":
    raise SystemExit(main())
