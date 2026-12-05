# Límite territorial para recorte SPI/SPEI

El archivo `limites_cv.polyline.json.gz` contiene una geometría de recorte de la **Comunitat Valenciana completa (Alicante, Castellón y Valencia)**. Se ha preparado a partir de la capa de tres provincias `CV.shp` (WGS84) disponible en el proyecto, con simplificación de aproximadamente 0,0015 grados para la máscara visual.

El formato es un conjunto de anillos Polyline con latitud/longitud a precisión 1e-4. Se descomprime con la biblioteca estándar `gzip` y se decodifica directamente desde `scripts/actualizar_sequia_cds.py`. El propio PNG se dibuja a mayor tamaño para antialias **solo en el contorno**; cada celda de SPI/SPEI sigue representando la misma cuadrícula climática original de **0,25°**.

Si este archivo falta, está corrupto o no contiene la geometría, el programa detiene la actualización para evitar publicar un PNG sin recortar.

**Aviso:** este recorte afecta únicamente a SPI/SPEI de Copernicus. La capa NDMI histórica (`Layer0.png`) no se modifica.
