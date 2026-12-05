@echo off
setlocal
cd /d "%~dp0"

if not exist .venv (
    py -3 -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat

python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller || goto :error

python make_icon.py || goto :error

pyinstaller --noconfirm --clean --onefile --windowed ^
    --name "Vireo" ^
    --icon "docs\logo.ico" ^
    --collect-all nodriver ^
    --collect-all curl_cffi ^
    main.py || goto :error

echo.
echo Done: dist\Vireo.exe
echo Note: Chrome or Edge must be installed on the system (for the captcha solver).
pause
exit /b 0

:error
echo.
echo Build failed.
pause
exit /b 1
