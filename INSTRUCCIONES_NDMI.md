# Automatización NDMI de MetVlc con Google Earth Engine

GitHub Actions está preparado para recalcular y publicar el NDMI los **días 1 y 15 de cada mes**. Se mantiene la capa **Layer0.png** original y el visor sigue mostrando SPI/SPEI de forma independiente.

## Procesamiento científico del NDMI original

- Proyecto de Earth Engine: **incendios-245615**.
- Colección: **COPERNICUS/S2_SR_HARMONIZED**.
- NDMI: (B8A - B11) / (B8A + B11), 20 m de resolución efectiva en origen.
- Últimos 45 días, filtrando escenas con menos de 30 % de nubosidad.
- Máscara SCL que excluye las clases 3, 8, 9, 10 y 11.
- Mosaico de escenas ascendente: cada píxel usa la adquisición válida más reciente.
- Recorte con el asset de provincia de Valencia: projects/incendios-245615/assets/provincia_valencia.
- Mismos seis colores y límites de la paleta SLD: −0.8, −0.24, −0.032, 0.032, 0.24, 0.8.
- Mismos límites geográficos del NDMI actual, mismo PNG de 1009 × 1024 píxeles.
- No incluye máscara forestal, en coherencia con la última variante aprobada.
- La resolución científica sigue siendo 20 m; los 1009 × 1024 píxeles son una visualización para el visor.

## Configuración que debe hacer el titular de Google Cloud

No publiques el archivo privado de Google en GitHub ni lo compartas por el chat.

1. Abre https://console.cloud.google.com/iam-admin/serviceaccounts?project=incendios-245615 y selecciona el proyecto existente.
2. Comprueba en Google Cloud que la **Earth Engine API** está habilitada y que tu proyecto está registrado con la modalidad de uso correcta.
3. Crea una **cuenta de servicio exclusiva para MetVlc NDMI** en el proyecto. Asígnale los permisos mínimos necesarios para consultar Google Earth Engine y el asset de provincia de Valencia. Puede necesitar los roles **Earth Engine Resource Viewer** y **Service Usage Consumer**, además de acceso al asset privado.
4. Si Google Cloud permite crear una clave privada JSON de esta cuenta de servicio, descárgala.
5. Abre https://github.com/miguegolas-cell/visor-ndmi/settings/secrets/actions → New repository secret. Nombre: **GEE_SERVICE_ACCOUNT_JSON**. Valor: **todo el contenido del archivo JSON**.
6. Ejecuta https://github.com/miguegolas-cell/visor-ndmi/actions → Actualizar NDMI desde Google Earth Engine → Run workflow.

Si no hay ningún secreto configurado, la ejecución muestra un aviso y conserva Layer0.png. Nunca se muestra el contenido de la credencial.

Para servicios de larga duración con acceso a datos sensibles, es preferible sustituir la clave JSON por Workload Identity Federation (sin claves privadas persistentes).

## Salvaguardas automáticas

- Si no hay escenas, se mantiene Layer0.png.
- Si la cobertura válida después de eliminar nubes/sombras es inferior al 55 %, se mantiene el PNG anterior.
- Si no aparece una escena más reciente desde la última actualización, no vuelve a generar los archivos.
- Se rechazan errores de descarga, PNG con dimensiones incorrectas, ausencia de transparencia o imágenes casi vacías.
- Solo tras las validaciones se sustituyen juntos el PNG y el manifiesto de fechas en un commit.
- El programa también permite la opción de comprobación sin escritura: --verificar-acceso.
- Se conserva el comportamiento del visor SPI/SPEI, que se actualiza por separado.

## Archivos

- scripts/actualizar_ndmi_ee.py: procesamiento Earth Engine.
- requirements-ndmi.txt: dependencias.
- .github/workflows/actualizar-ndmi.yml: dos ejecuciones mensuales.
- tests/test_ndmi.py y .github/workflows/test-ndmi.yml: validaciones offline.
- datos/ndmi/manifest.json: se genera automáticamente con la primera descarga válida.
- Layer0.png: imagen utilizada por Leaflet (no se modifica hasta tener una descarga válida).

Guía oficial de cuentas de servicio de Earth Engine:
https://developers.google.com/earth-engine/guides/service_account

Nota sobre permisos/licencias: Earth Engine exige registro del proyecto y condiciones de uso comercial/no comercial; determinados proyectos no comerciales requieren cuenta de facturación activa aunque el uso admitido no tenga costes Earth Engine.
