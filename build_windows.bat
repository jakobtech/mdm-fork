@echo off
setlocal
cd /d "%~dp0"

if not exist .venv (
    py -3 -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat

python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller || goto :error

pyinstaller --noconfirm --clean --onefile --windowed ^
    --name "MDM-Fork" ^
    --collect-all nodriver ^
    --collect-all curl_cffi ^
    main.py || goto :error

echo.
echo Fertig: dist\MDM-Fork.exe
echo Hinweis: Chrome oder Edge muss auf dem System installiert sein (fuer den Captcha-Loeser).
pause
exit /b 0

:error
echo.
echo Build fehlgeschlagen.
pause
exit /b 1
