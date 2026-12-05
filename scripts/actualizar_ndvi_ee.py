#!/usr/bin/env python3
"""MetVlc: NDVI Sentinel-2 con Earth Engine, ejecución no interactiva.

Usa los mismos criterios de periodo y nubes que NDMI: S2 SR Harmonized, 45 días, nubes <30 %,
SCL excluye 3/8/9/10/11, NDVI (B8-B4)/(B8+B4), mosaico con la
adquisición más reciente por píxel y una rampa NDVI de marrones a verdes. No modifica
ndvi_valencia.png ni los metadatos cuando falla cualquier paso o la cobertura
válida es insuficiente.

Autenticación: secreto GitHub GEE_SERVICE_ACCOUNT_JSON (JSON de una
cuenta de servicio), en el proyecto EE_PROJECT_ID = incendios-245615.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT_IMAGE = ROOT / "datos" / "ndvi" / "ndvi_valencia.png"
OUT_MANIFEST = ROOT / "datos" / "ndvi" / "manifest.json"
PROJECT_ID = os.environ.get("EE_PROJECT_ID", "incendios-245615").strip()
PROVINCE_ASSET = "projects/incendios-245615/assets/provincia_valencia"
COLLECTION = "COPERNICUS/S2_SR_HARMONIZED"
# Límites geográficos originales del visor actual: [O, S, E, N].
BOUNDING_BOX = (-1.679271175927163, 38.534098589468,
                0.1249959139165868, 40.363559526968)
WIDTH, HEIGHT = 1009, 1024
WINDOW_DAYS = 45
MAX_CLOUD_SCENE = 30
MIN_CLEAR_FRACTION = 0.55
SCL_EXCLUDED = (3, 8, 9, 10, 11)
# Paleta NDVI propia; no sustituir por paletas NDMI/SPI/SPEI.
# Paleta NDVI: valores bajos -> marrones; vegetación vigorosa -> verdes.
# El NDVI refleja verdor, NO mide directamente humedad de combustibles.
COLOR_STOPS = (
    (-0.200, "#6b3f25"),
    (0.000, "#b8864d"),
    (0.150, "#e1c66c"),
    (0.300, "#dbe69a"),
    (0.500, "#81bd63"),
    (0.700, "#318a4d"),
    (0.900, "#0b5734"),
)


def make_sld() -> str:
    entries = "\n".join(
        f'      <ColorMapEntry color="{hex_color}" quantity="{number:.3f}" opacity="1"/>'
        for number, hex_color in COLOR_STOPS
    )
    return (
        "<RasterSymbolizer>\n"
        '  <ColorMap type="ramp" extended="false">\n'
        f"{entries}\n"
        "  </ColorMap>\n"
        "</RasterSymbolizer>"
    )


def utc_window(today: datetime | None = None) -> tuple[str, str]:
    current = today or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("Se necesita una fecha UTC con zona horaria")
    end = current.astimezone(timezone.utc).date()
    # filterDate es [inicio, fin), incluir la fecha del día de ejecución.
    return ((end - timedelta(days=WINDOW_DAYS - 1)).isoformat(),
            (end + timedelta(days=1)).isoformat())


def init_ee():
    raw = os.getenv("GEE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise RuntimeError(
            "Falta GEE_SERVICE_ACCOUNT_JSON. Guarda el JSON privado en "
            "Settings > Secrets and variables > Actions. No publiques la clave."
        )
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as err:
        raise RuntimeError("GEE_SERVICE_ACCOUNT_JSON no contiene JSON válido") from err
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise RuntimeError("La credencial debe ser JSON de tipo service_account")
    if not info.get("client_email") or not info.get("private_key"):
        raise RuntimeError("La credencial carece de client_email/private_key")

    import ee
    from google.oauth2 import service_account

    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    ee.Initialize(credentials, project=PROJECT_ID)
    return ee


def collection_and_geometry(ee, start_date: str, end_date: str):
    province = ee.FeatureCollection(PROVINCE_ASSET).geometry()
    scenes = (
        ee.ImageCollection(COLLECTION)
        .filterBounds(province)
        .filterDate(start_date, end_date)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", MAX_CLOUD_SCENE))
    )
    return scenes, province


def apply_scl_cloud_mask(image, ee):
    scl = image.select("SCL")
    clear = scl.neq(SCL_EXCLUDED[0])
    for excluded in SCL_EXCLUDED[1:]:
        clear = clear.And(scl.neq(excluded))
    return image.updateMask(clear)


def make_ndvi(scenes, province, ee):
    # Orden ascendente: mosaic() deja por encima la escena más reciente.
    mosaic = scenes.map(lambda img: apply_scl_cloud_mask(img, ee)).sort(
        "system:time_start"
    ).mosaic()
    return mosaic.normalizedDifference(["B8", "B4"]).rename("NDVI").clip(province)


def clear_fraction(ndvi, province, ee) -> float:
    # ¡Importante! mean sobre ndvi.mask() SIN unmask(0) daría 100 %
    # porque omitiría los píxeles nublados.
    valid = ndvi.mask().unmask(0)
    fraction = valid.reduceRegion(
        reducer=ee.Reducer.mean(),
        geometry=province,
        scale=350,
        maxPixels=20_000_000,
        bestEffort=True,
        tileScale=4,
    ).get("NDVI").getInfo()
    if fraction is None:
        raise RuntimeError("Earth Engine no ha devuelto la cobertura válida")
    return float(fraction)


def check_png(path: Path) -> dict:
    # Comprobar archivo descargado antes de reemplazar el NDVI público.
    with Image.open(path) as raw:
        raw.verify()
    with Image.open(path) as image:
        if image.format != "PNG":
            raise ValueError("Earth Engine no devolvió un PNG")
        if image.width != WIDTH or image.height != HEIGHT:
            raise ValueError(
                f"Dimensiones incompatibles con visor NDVI: {image.size}; "
                f"se esperaban {WIDTH}x{HEIGHT}"
            )
        if image.mode not in ("RGBA", "LA", "P"):
            raise ValueError("El NDVI debe tener transparencia fuera de la provincia")
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        histogram = alpha.histogram()
        valid_pixels = sum(histogram[1:])
        valid_ratio = valid_pixels / (WIDTH * HEIGHT)
        if valid_ratio < 0.08:
            raise ValueError(f"PNG casi vacío: {valid_ratio:.1%} de píxeles visibles")
        # La geometría provincial debe dejar las esquinas vacías.
        if any(alpha.getpixel(point) > 0 for point in
               ((0, 0), (WIDTH - 1, 0), (0, HEIGHT - 1), (WIDTH - 1, HEIGHT - 1))):
            raise ValueError("PNG sin recorte transparente de provincia de Valencia")
        return {"ancho": image.width, "alto": image.height,
                "fraccion_png_visible": round(valid_ratio, 4)}


def download_thumb(url: str, target: Path) -> None:
    import requests

    # El enlace temporal de EE no es una credencial; nunca imprimirlo en logs.
    with requests.get(url, timeout=(20, 180), stream=True) as response:
        response.raise_for_status()
        with target.open("wb") as file:
            size = 0
            for part in response.iter_content(chunk_size=128 * 1024):
                if not part:
                    continue
                size += len(part)
                if size > 35_000_000:
                    raise RuntimeError("La miniatura NDVI excede 35 MB")
                file.write(part)


def current_manifest() -> dict:
    if OUT_MANIFEST.is_file():
        try:
            return json.loads(OUT_MANIFEST.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise RuntimeError("Manifiesto NDVI existente inválido; no sobrescribir")
    return {}


def generate(*, verify_only: bool = False) -> dict:
    ee = init_ee()
    start, end = utc_window()
    scenes, province = collection_and_geometry(ee, start, end)
    count = int(scenes.size().getInfo())
    if count < 1:
        raise RuntimeError(f"No hay escenas Sentinel-2 adecuadas en {start} a {end}")

    latest_ms = int(scenes.aggregate_max("system:time_start").getInfo())
    latest_utc = datetime.fromtimestamp(latest_ms / 1000, tz=timezone.utc).isoformat()
    old = current_manifest()
    if not verify_only and old.get("ultima_escena_utc") == latest_utc:
        print(f"NDVI ya actualizado con última escena {latest_utc}; sin cambios.")
        return {"sin_cambios": True, **old}

    ndvi = make_ndvi(scenes, province, ee)
    fraction = clear_fraction(ndvi, province, ee)
    if not (MIN_CLEAR_FRACTION <= fraction <= 1):
        raise RuntimeError(
            f"Cobertura útil insuficiente ({fraction:.1%}); "
            f"mínimo exigido {MIN_CLEAR_FRACTION:.0%}. "
            "Se conserva la versión anterior."
        )

    info = {
        "producto": "NDVI Sentinel-2 SR Harmonized",
        "fuente": COLLECTION,
        "proyecto_earth_engine": PROJECT_ID,
        "asset_recorte": PROVINCE_ASSET,
        "periodo_inicio": start,
        "periodo_fin_exclusivo": end,
        "ultima_escena_utc": latest_utc,
        "numero_escenas": count,
        "nubosidad_maxima_por_escena_pct": MAX_CLOUD_SCENE,
        "cobertura_valida": round(fraction, 4),
        "bandas": ["B8", "B4"],
        "ventana_dias": WINDOW_DAYS,
        "scl_excluidas": list(SCL_EXCLUDED),
        "bounds": [[BOUNDING_BOX[1], BOUNDING_BOX[0]],
                   [BOUNDING_BOX[3], BOUNDING_BOX[2]]],
        "archivo": "ndvi_valencia.png",
        "actualizado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    if verify_only:
        print(
            f"Earth Engine OK: {count} escenas; cobertura {fraction:.1%}; "
            f"última escena {latest_utc}. No se ha modificado ndvi_valencia.png."
        )
        return info

    import ee as ee_module
    rectangle = ee_module.Geometry.Rectangle(
        list(BOUNDING_BOX), proj="EPSG:4326", geodesic=False
    )
    thumbnail_url = ndvi.sldStyle(make_sld()).getThumbURL({
        "region": rectangle,
        "dimensions": f"{WIDTH}x{HEIGHT}",
        "format": "png",
    })
    with tempfile.TemporaryDirectory() as workdir:
        candidate = Path(workdir) / "ndvi.png"
        download_thumb(thumbnail_url, candidate)
        info["imagen"] = check_png(candidate)
        # Escribir primero en temporal; si hay excepción, el visor queda intacto.
        OUT_IMAGE.parent.mkdir(parents=True, exist_ok=True)
        OUT_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        temp_image = OUT_IMAGE.with_name(".ndvi_valencia.png.pending")
        temp_manifest = OUT_MANIFEST.with_name(".manifest.ndvi.pending")
        try:
            temp_image.write_bytes(candidate.read_bytes())
            temp_manifest.write_text(
                json.dumps(info, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            # GitHub Actions publicará ambos archivos juntos en un mismo commit.
            os.replace(temp_image, OUT_IMAGE)
            os.replace(temp_manifest, OUT_MANIFEST)
        finally:
            temp_image.unlink(missing_ok=True)
            temp_manifest.unlink(missing_ok=True)
    print(
        f"NDVI generado: escenas={count}, cobertura={fraction:.1%}, "
        f"última escena={latest_utc}. PNG y manifiesto listos para commit."
    )
    return info


def main():
    parser = argparse.ArgumentParser(description="Actualizar NDVI de MetVlc desde EE")
    parser.add_argument("--verificar-acceso", action="store_true",
                        help="Valida credenciales, assets, imágenes y nubosidad sin escribir")
    args = parser.parse_args()
    generate(verify_only=args.verificar_acceso)


if __name__ == "__main__":
    main()
