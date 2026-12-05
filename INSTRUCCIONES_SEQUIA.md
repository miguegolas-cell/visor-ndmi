# MetVlc — Integración SPI/SPEI (borrador)

Esta rama añade un selector de **NDMI, SPI-3, SPEI-3, SPEI-6 y SPEI-12** sin modificar la imagen \`Layer0.png\`.

## Fuente y limitaciones
- **Copernicus Climate Change Service (C3S), ECMWF**: [ERA5-Drought mensual](https://cds.climate.copernicus.eu/datasets/derived-drought-historical-monthly), DOI 10.24381/9bea5e16.
- Productos descargados: índices SPI y SPEI ya calculados, sin recalcular la estadística.
- Cuadrícula de **0,25°**; no tiene la resolución espacial del NDMI de Sentinel-2.
- Producto **intermedio** con ~1 mes de retraso o **consolidado** con 2–3 meses.
- El mapa identifica el mes real de datos, no lo confunde con el día de descarga.

## Activación (no compartir el token por chat)
1. Entrar en https://cds.climate.copernicus.eu/ y registrar una cuenta gratuita.
2. Abrir la [ficha ERA5-Drought](https://cds.climate.copernicus.eu/datasets/derived-drought-historical-monthly?tab=download), iniciar sesión y aceptar la licencia **CC BY 4.0**.
3. En https://cds.climate.copernicus.eu/how-to-api, copiar **solo el token personal** (la parte de \`key:\`).
4. En GitHub, repositorio \`miguegolas-cell/visor-ndmi\`: **Settings → Secrets and variables → Actions → New repository secret**. Nombre: \`CDSAPI_KEY\`; valor: token personal.
5. Con el secret configurado, hacer un pequeño cambio o pulsar «Re-run all jobs» sobre la última validación del PR para ejecutar \`Validar integración SPI/SPEI\`.
6. Comprobar la ejecución \`validar-descarga-real\`; si funciona, descargar el artefacto \`mapas-sequia-validacion\`. NO fusionar el PR sin inspeccionar el mapa, el mes y la coherencia espacial.

## Publicación
Una vez verificada la descarga y corregido cualquier problema, fusionar el PR a \`main\`. El workflow \`Actualizar SPI y SPEI (Copernicus CDS)\` permite activación manual y comprobaciones los días 6, 16 y 26 de cada mes a las 07:21 UTC. Solo guardará los resultados después de descargar y validar las cuatro capas. Si falla la descarga no deberá publicarse el nuevo manifiesto.

## Estructura
- \`index.html\`: mapa Leaflet actual, selector y leyendas.
- \`scripts/actualizar_sequia_cds.py\`: descarga, parseo y exportación PNG georreferenciada.
- \`.github/workflows/test-sequia.yml\`: tests sin red + validación opcional con CDS y artefacto.
- \`.github/workflows/actualizar-sequia.yml\`: actualización automática.
- \`datos/sequia/manifest.json\`: se creará después de la primera descarga correcta.

**No hay capas SPI/SPEI reales publicadas aún**; las opciones aparecen deshabilitadas hasta que exista un manifiesto con datos válidos.
