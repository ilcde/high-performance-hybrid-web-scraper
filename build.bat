@echo off
setlocal

cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY_CMD=py -3"
) else (
  set "PY_CMD=python"
)

echo Preparing Python virtual environment...
if not exist ".venv\Scripts\activate.bat" (
  if exist ".venv" (
    echo Existing .venv is incomplete; recreating it.
    rmdir /s /q ".venv"
    if errorlevel 1 (
      echo Failed to remove incomplete .venv.
      exit /b 1
    )
  )
  %PY_CMD% -m venv .venv
  if errorlevel 1 (
    echo Failed to create Python virtual environment.
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 (
  echo Failed to activate Python virtual environment.
  exit /b 1
)

set "PLAYWRIGHT_BROWSERS_PATH=%CD%\.playwright-browsers"

echo Installing Python dependencies...
python -m pip install --upgrade pip
if errorlevel 1 exit /b 1

python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

echo Installing Playwright Chromium...
dir /b ".playwright-browsers\chromium-*" >nul 2>nul
if errorlevel 1 (
  python -m playwright install chromium
  if errorlevel 1 exit /b 1
) else (
  echo Playwright Chromium already installed in .playwright-browsers.
)

echo Resolving pybind11 CMake directory...
for /f "delims=" %%i in ('python -m pybind11 --cmakedir') do set "PYBIND11_DIR=%%i"
if "%PYBIND11_DIR%"=="" (
  echo Failed to resolve pybind11_DIR.
  exit /b 1
)
echo pybind11_DIR=%PYBIND11_DIR%

set "CMAKE_GENERATOR_ARGS="
if "%CMAKE_GENERATOR%"=="" (
  cmake -E capabilities | findstr /C:"Visual Studio 18 2026" >nul
  if not errorlevel 1 set CMAKE_GENERATOR_ARGS=-G "Visual Studio 18 2026" -A x64
  if not defined CMAKE_GENERATOR_ARGS (
    cmake -E capabilities | findstr /C:"Visual Studio 17 2022" >nul
    if not errorlevel 1 set CMAKE_GENERATOR_ARGS=-G "Visual Studio 17 2022" -A x64
  )
  if not defined CMAKE_GENERATOR_ARGS (
    cmake -E capabilities | findstr /C:"Visual Studio 16 2019" >nul
    if not errorlevel 1 set CMAKE_GENERATOR_ARGS=-G "Visual Studio 16 2019" -A x64
  )
)

if "%CLEAN_BUILD%"=="1" (
  if exist "cpp_core\build" (
    echo Removing previous CMake build directory...
    rmdir /s /q "cpp_core\build"
    if errorlevel 1 exit /b 1
  )
)

if exist "cpp_core\build\CMakeCache.txt" (
  findstr /C:"CMAKE_GENERATOR:INTERNAL=NMake Makefiles" "cpp_core\build\CMakeCache.txt" >nul
  if not errorlevel 1 (
    echo Removing incompatible NMake CMake cache...
    rmdir /s /q "cpp_core\build"
    if errorlevel 1 exit /b 1
  )
)

echo Configuring CMake...
cmake -S cpp_core -B cpp_core/build %CMAKE_GENERATOR_ARGS% -Dpybind11_DIR="%PYBIND11_DIR%" -DPython3_EXECUTABLE="%CD%\.venv\Scripts\python.exe"
if errorlevel 1 (
  echo CMake configuration failed.
  exit /b 1
)

echo Building C++ native module...
cmake --build cpp_core/build --config Release
if errorlevel 1 (
  echo C++ build failed.
  exit /b 1
)

echo Copying native module into backend\native...
python scripts\copy_native_module.py
if errorlevel 1 (
  echo Native module copy failed.
  exit /b 1
)

echo Verifying cpp_scraper import...
python -c "import sys; sys.path.insert(0, r'backend\native'); import cpp_scraper; print('cpp_scraper imported:', cpp_scraper.__doc__)"
if errorlevel 1 (
  echo cpp_scraper import verification failed.
  exit /b 1
)

echo Build complete. Run run.bat and open http://localhost:8000
