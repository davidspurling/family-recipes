@echo off
rem Runs deploy.ps1 without needing to change PowerShell's script policy.
rem   windows\deploy.bat            upload changes
rem   windows\deploy.bat -Preview   show what would be uploaded
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1" %*
