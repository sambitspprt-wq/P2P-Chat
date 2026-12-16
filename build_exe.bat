@echo off
REM ---------------------------------------------------------------------------
REM Builds a standalone Windows program:  dist\P2PChat.exe
REM (no Python installation needed on the computers that run it)
REM Run this ON WINDOWS from the project folder.
REM ---------------------------------------------------------------------------
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3 -m venv .venv || python -m venv .venv
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller

".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --windowed ^
    --name P2PChat ^
    --icon assets\icons\app_icon.ico ^
    --add-data "assets;assets" ^
    --collect-data customtkinter ^
    main.py

echo.
if exist "dist\P2PChat.exe" (
    echo Done:  %cd%\dist\P2PChat.exe
) else (
    echo Build failed - see the messages above.
)
pause
