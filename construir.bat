@echo off
chcp 65001 >nul
echo === Dream ^& Travel - Pasaportes: generar ejecutable ===
python -m pip install -r requirements.txt
if errorlevel 1 goto error

set TESS=
if exist "tesseract\tesseract.exe" set TESS=--add-data "tesseract;tesseract"
if not defined TESS if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  echo Copiando Tesseract para incluirlo en el .exe...
  xcopy /E /I /Y "C:\Program Files\Tesseract-OCR" "tesseract" >nul
  set TESS=--add-data "tesseract;tesseract"
)

python -m PyInstaller --noconfirm --onedir --windowed --name "Pasaportes" %TESS% ^
  --icon "Icono_Pasaporte.ico" ^
  --add-data "web;web" --add-data "Icono_Pasaporte.ico;." ^
  --collect-all pypdfium2 ^
  --hidden-import winrt.windows.media.ocr ^
  --hidden-import winrt.windows.graphics.imaging ^
  --hidden-import winrt.windows.storage.streams ^
  --hidden-import winrt.windows.globalization ^
  --hidden-import pytesseract ^
  --hidden-import nombres_comunes ^
  pasaporte.py
if errorlevel 1 goto error

echo.
echo Listo: dist\Pasaportes\Pasaportes.exe
echo (Si se incluyo Tesseract, la carpeta dist\Pasaportes ya lo lleva dentro)
pause
exit /b 0

:error
echo.
echo Algo fallo. Revise el mensaje de arriba.
pause
exit /b 1
