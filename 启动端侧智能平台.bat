@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting EdgeAI Studio...

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
  echo.
  echo [ERROR] Missing .venv
  echo   uv venv --python 3.12 .venv
  echo   .venv\Scripts\activate
  echo   pip install -e .
  echo.
  pause
  exit /b 1
)

REM 直接用 venv 解释器，避免 conda/系统 PATH 抢先导致找不到 PyQt6
"%VENV_PY%" -m edgeai_studio
if errorlevel 1 (
  echo.
  echo Failed. ExitCode=%ERRORLEVEL%
  echo.
  echo 若仍报缺包，可在本目录执行：
  echo   .venv\Scripts\python.exe -m pip install -e .
  echo.
  pause
)
