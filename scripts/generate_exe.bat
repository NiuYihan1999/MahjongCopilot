@echo off
setlocal
rem Activate a Python 3.11 x64 venv and install requirements.txt first.
pushd "%~dp0.." || exit /b 1
python scripts\build_portable.py
set "result=%errorlevel%"
popd
exit /b %result%
