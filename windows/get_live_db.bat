@echo off
rem Downloads a fresh copy of the live database into local_data\recipe.db.
rem The old copy is kept in local_data\backups. Needs the deploy settings
rem (deploy.config.psd1, server.env), the SSH key and WinSCP, like deploy.

rem Run from the site folder, above this one
pushd "%~dp0.."
".venv\Scripts\python.exe" scripts\get_live_db.py %*
popd
