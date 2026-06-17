from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUILD_DIR = PROJECT_ROOT / "cpp_core" / "build"
DEFAULT_DEST_DIR = PROJECT_ROOT / "backend" / "native"
MODULE_NAME = "cpp_scraper"
MODULE_SUFFIXES = {".pyd", ".so"}


def resolve_project_path(value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def is_candidate(path: Path) -> bool:
    if not path.is_file() or path.suffix.lower() not in MODULE_SUFFIXES:
        return False

    lower_parts = {part.lower() for part in path.parts}
    if "cmakefiles" in lower_parts:
        return False

    name = path.name.lower()
    if name.startswith("libcurl") or name.startswith("curl") or name.startswith("cpr"):
        return False

    return True


def find_native_module(build_dir: Path, module_name: str = MODULE_NAME) -> Path:
    candidates = [path for path in build_dir.rglob("*") if is_candidate(path)]
    preferred = [path for path in candidates if module_name.lower() in path.name.lower()]

    selected_pool = preferred or candidates
    if not selected_pool:
        raise FileNotFoundError(
            f"No Python native module was found under {build_dir}. "
            "Expected a compiled .pyd or .so file. Run the CMake build first."
        )

    if not preferred and len(selected_pool) > 1:
        formatted = "\n".join(f"  - {path}" for path in selected_pool)
        raise RuntimeError(
            "Multiple native-looking modules were found but none contained "
            f"'{module_name}' in the name:\n{formatted}"
        )

    return max(selected_pool, key=lambda path: path.stat().st_mtime)


def destination_name(source: Path, module_name: str = MODULE_NAME) -> str:
    if os.name == "nt" or sys.platform.startswith("win"):
        return f"{module_name}.pyd"

    if source.name.startswith(module_name) and source.suffix == ".so":
        return source.name

    return f"{module_name}.so"


def clean_existing_modules(dest_dir: Path, module_name: str = MODULE_NAME) -> None:
    for suffix in MODULE_SUFFIXES:
        for old_file in dest_dir.glob(f"{module_name}*{suffix}"):
            try:
                old_file.unlink()
            except PermissionError as exc:
                raise PermissionError(
                    f"Cannot replace locked native module: {old_file}. "
                    "Stop any running FastAPI/Uvicorn or Python process that imported cpp_scraper, "
                    "then rerun the build script."
                ) from exc


def copy_native_module(build_dir: Path, dest_dir: Path) -> Path:
    source = find_native_module(build_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    clean_existing_modules(dest_dir)

    destination = dest_dir / destination_name(source)
    try:
        shutil.copy2(source, destination)
    except PermissionError as exc:
        raise PermissionError(
            f"Cannot write native module destination: {destination}. "
            "Stop any running FastAPI/Uvicorn or Python process that imported cpp_scraper, "
            "then rerun the build script."
        ) from exc

    print(f"Native module source: {source}")
    print(f"Native module destination: {destination}")
    print("Native module copy completed successfully.")
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description="Copy compiled cpp_scraper pybind11 module into backend/native.")
    parser.add_argument("--build-dir", default=str(DEFAULT_BUILD_DIR), help="CMake build directory.")
    parser.add_argument("--dest", default=str(DEFAULT_DEST_DIR), help="Destination directory for Python import.")
    args = parser.parse_args()

    build_dir = resolve_project_path(args.build_dir)
    dest_dir = resolve_project_path(args.dest)

    if not build_dir.exists():
        raise FileNotFoundError(f"Build directory does not exist: {build_dir}")

    copy_native_module(build_dir, dest_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
