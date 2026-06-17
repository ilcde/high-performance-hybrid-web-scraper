#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "Preparing Python virtual environment..."
if [ ! -d ".venv" ] || [ ! -f ".venv/bin/activate" ]; then
  if [ -d ".venv" ]; then
    echo "Existing .venv is incomplete; recreating it."
    rm -rf .venv
  fi
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers"

echo "Installing Python dependencies..."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

echo "Installing Playwright Chromium..."
if find .playwright-browsers -maxdepth 1 -type d -name "chromium-*" 2>/dev/null | grep -q .; then
  echo "Playwright Chromium already installed in .playwright-browsers."
else
  python -m playwright install chromium
fi

echo "Resolving pybind11 CMake directory..."
PYBIND11_DIR="$(python -m pybind11 --cmakedir)"
echo "pybind11_DIR=${PYBIND11_DIR}"

if [ "${CLEAN_BUILD:-0}" = "1" ] && [ -d "cpp_core/build" ]; then
  echo "Removing previous CMake build directory..."
  rm -rf cpp_core/build
fi

echo "Configuring CMake..."
cmake -S cpp_core -B cpp_core/build \
  -Dpybind11_DIR="$PYBIND11_DIR" \
  -DPython3_EXECUTABLE="$(python -c 'import sys; print(sys.executable)')" \
  -DCMAKE_BUILD_TYPE=Release

echo "Building C++ native module..."
cmake --build cpp_core/build --config Release

echo "Copying native module into backend/native..."
python scripts/copy_native_module.py

echo "Verifying cpp_scraper import..."
python -c "import sys, json; sys.path.insert(0, 'backend/native'); import cpp_scraper; print('cpp_scraper imported:', cpp_scraper.__doc__); print('signature smoke test available')"

echo "Build complete. Run ./run.sh and open http://localhost:8000"
