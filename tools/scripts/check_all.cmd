@echo off
setlocal

where python3 >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  python3 "%~dp0check_all.py" %*
  exit /b %ERRORLEVEL%
)

where vpython3 >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  vpython3 "%~dp0check_all.py" %*
  exit /b %ERRORLEVEL%
)

echo error: neither python3 nor vpython3 was found in PATH
exit /b 1
