@echo off
REM Opens two chat windows on this PC (Alice listens on 5050, Bob connects to it from 5051).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call run_windows.bat --version
start "Alice" ".venv\Scripts\pythonw.exe" main.py --nickname Alice --port 5050 --listen
timeout /t 2 /nobreak >nul
start "Bob" ".venv\Scripts\pythonw.exe" main.py --nickname Bob --port 5051 --connect 127.0.0.1:5050
