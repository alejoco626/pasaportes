# Control de pasaportes · Dream & Travel

App de escritorio (Windows) para validar la vigencia de un pasaporte: debe tener **más de 185 días de vigencia a la fecha de regreso**. Incluye escáner de pasaportes (imagen, PDF o pegar) con lectura de la franja MRZ y de los datos impresos.

## Descargar

**[Descargar el programa (ZIP)](https://github.com/alejoco626/pasaportes/archive/refs/heads/main.zip)**

## Usar

1. Descomprimir el ZIP.
2. Instalar Python 3.11+ y ejecutar `pip install -r requirements.txt`.
3. Para el escáner, instalar [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) (con el idioma inglés).
4. Ejecutar `python pasaporte.py`.

Para generar el `.exe`, ejecutar `construir.bat`. Más detalles en `LEEME.txt`.
