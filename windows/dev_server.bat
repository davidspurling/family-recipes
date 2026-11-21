@echo off
rem Runs the recipe site locally for testing, at http://127.0.0.1:5000
rem Uses the database copy in local_data\recipe.db, never the live one.
rem Debug mode reloads the app when a file is saved. Press Ctrl+C to stop.

rem Run from the site folder, above this one
pushd "%~dp0.."

if not exist "local_data\recipe.db" (
   echo local_data\recipe.db not found - download a copy of the live database first.
   popd
   exit /b 1
)

rem All local data (database, logs, secret key, settings.toml) is in local_data\
set RECIPE_DATA_DIR=%CD%\local_data
rem The live site's own icons, when there's a copy of them
if exist "local_data\icons" set RECIPE_ICON_DIR=%CD%\local_data\icons
".venv\Scripts\python.exe" -m flask --app app run --debug

popd
