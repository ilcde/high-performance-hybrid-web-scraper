@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv" (
  echo Missing .venv. Run build.bat first.
  exit /b 1
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 exit /b 1

set "PLAYWRIGHT_BROWSERS_PATH=%CD%\.playwright-browsers"

if not exist "backend\native\cpp_scraper.pyd" (
  if not exist "backend\native\cpp_scraper*.so" (
    echo Missing native cpp_scraper module in backend\native. Run build.bat first.
    exit /b 1
  )
)

if "%PORT%"=="" set "PORT=8000"

echo Starting FastAPI on http://localhost:%PORT%
echo Frontend: http://localhost:%PORT%
echo API docs: http://localhost:%PORT%/docs

python -m uvicorn backend.main:app --host 0.0.0.0 --port %PORT%
pause
