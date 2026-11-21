@echo off
rem Runs the automated tests. Uses temporary databases only - never the
rem local copy in local_data\ or the live site.
rem   windows\test.bat                        run all tests (4 at a time)
rem   windows\test.bat -k delete              run only tests with "delete" in their name
rem   windows\test.bat tests\test_login.py    run one file

rem Run from the site folder, above this one
pushd "%~dp0.."
if "%~1"=="" (
   ".venv\Scripts\python.exe" -m pytest -n 4
) else (
   ".venv\Scripts\python.exe" -m pytest %*
)
set RESULT=%ERRORLEVEL%
popd
exit /b %RESULT%
