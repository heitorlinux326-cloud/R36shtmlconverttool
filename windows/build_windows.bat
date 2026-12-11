@echo off
rem Build the Windows .exe (run on Windows with Python 3.12 x64 installed,
rem or under Wine with the same). Produces dist\HTML2R36S-1.1.0-windows-x64.exe
setlocal
cd /d %~dp0\..
python -m pip install --upgrade pyinstaller || exit /b 1
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name HTML2R36S-1.1.0-windows-x64 ^
  --paths src ^
  --add-data "src\assets;assets" ^
  --distpath windows\dist --workpath windows\build --specpath windows ^
  windows\html2r36s_win.py || exit /b 1
echo Built windows\dist\HTML2R36S-1.1.0-windows-x64.exe
