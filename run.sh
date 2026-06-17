#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Missing .venv. Run ./build.sh first."
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers"

if ! ls backend/native/cpp_scraper* >/dev/null 2>&1; then
  echo "Missing native cpp_scraper module in backend/native. Run ./build.sh first."
  exit 1
fi

PORT="${PORT:-8000}"

echo "Starting FastAPI on http://localhost:${PORT}"
echo "Frontend: http://localhost:${PORT}"
echo "API docs: http://localhost:${PORT}/docs"

python -m uvicorn backend.main:app --host 0.0.0.0 --port "$PORT"
