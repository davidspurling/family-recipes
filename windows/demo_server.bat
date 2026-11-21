@echo off
rem Runs a demo copy of the site at http://127.0.0.1:5001, filled with
rem made-up recipes and people (scripts/demo_data.json) - no real data.
rem Log in as rose@example.com (admin), password demo-recipes.
rem The demo lives in demo_data\ - delete that folder to start it over.
rem Its own port (5001), so it can run next to dev_server.bat (5000, real data)
rem and the two are never mixed up.
rem Press Ctrl+C to stop.

rem Run from the site folder, above this one
pushd "%~dp0.."

if not exist "demo_data\recipe.db" (
   ".venv\Scripts\python.exe" scripts\make_demo_site.py demo_data
   if errorlevel 1 (
      popd
      exit /b 1
   )
)

set RECIPE_DATA_DIR=%CD%\demo_data
set RECIPE_ICON_DIR=
".venv\Scripts\python.exe" -m flask --app app run --debug --port 5001

popd
