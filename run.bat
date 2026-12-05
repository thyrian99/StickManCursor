@echo off
rem Starts the stick-figure cursor (no console). Ctrl+Alt+Q quits, Ctrl+Alt+P toggles the precision dot.
cd /d "%~dp0"
start "" pyw -3 stickcursor.py %*
