@echo off
rem Builds the printable cookbook PDF into static\cookbook.pdf on this PC.
rem (Admins can also build it on the site: Admin > Printable Cookbook.)
rem   windows\make_cookbook.bat --live         whole book from the live recipes (usual)
rem   windows\make_cookbook.bat                whole book from local_data\recipe.db
rem   windows\make_cookbook.bat --sample       first two categories, to check the look
rem   windows\make_cookbook.bat --html-only    HTML preview only
rem   windows\make_cookbook.bat --one-per-page every recipe on its own page
rem Deploy afterwards to put the new PDF on the site.

rem Run from the site folder, above this one
pushd "%~dp0.."
".venv\Scripts\python.exe" scripts\make_cookbook.py %*
popd
