@echo off
rem Run tableau_cli.py on the prepared Python of .venv-cli (no uv work per call).
rem One-time setup, also after deleting .venv-cli:   tableau-cli.cmd --setup-env
setlocal
set "HERE=%~dp0"
set "PY=%HERE%.venv-cli\Scripts\python.exe"
if /i "%~1"=="--setup-env" goto setup
if not exist "%PY%" (
  echo tableau-cli: no prepared Python in %HERE%.venv-cli. Run: "%~f0" --setup-env 1>&2
  exit /b 2
)
"%PY%" -X utf8 "%HERE%tableau_cli.py" %*
exit /b %ERRORLEVEL%
:setup
uv venv "%HERE%.venv-cli" --python 3.13 --allow-existing || exit /b 1
uv pip install --python "%PY%" -r "%HERE%cli-requirements.txt" || exit /b 1
"%PY%" -X utf8 "%HERE%tableau_cli.py" --help >nul || exit /b 1
echo tableau-cli ready: %HERE%.venv-cli
exit /b 0
