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


## Instalar como aplicación (recomendado)

Descarga **Pasaportes-Instalador.exe** desde la última versión:
https://github.com/alejoco626/pasaportes/releases/latest/download/Pasaportes-Instalador.exe

Se instala sin permisos de administrador, crea acceso directo (escritorio y menú Inicio) e incluye el escáner (Tesseract) dentro.
La app busca sola actualizaciones al abrirse; también con el botón ⟳ de la cabecera.

### Publicar una versión nueva
1. Sube los cambios y crea una etiqueta: `git tag v2.8.0 && git push origin v2.8.0`
2. GitHub Actions compila en Windows, prueba que la app arranca y publica `Pasaportes.exe` y `Pasaportes-Instalador.exe` en Releases.
