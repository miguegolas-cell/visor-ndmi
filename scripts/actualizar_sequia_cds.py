#!/usr/bin/env python3
"""MetVlc: publica SPI-3, SPEI-3, SPEI-6 y SPEI-12 de ERA5-Drought (Copernicus CDS).

Descarga mensual bajo demanda, no recalcula los índices. Requiere CDSAPI_KEY
y aceptar la licencia del conjunto de datos en Copernicus CDS.
También admite --archivo <ZIP/NetCDF> para validar una descarga manual.
No elimina capas publicadas si falla la descarga o el procesamiento.
"""
from __future__ import annotations

import argparse
import gzip
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
import zipfile

import numpy as np
from PIL import Image, ImageChops, ImageDraw
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datos" / "sequia"
MANIFEST = OUT / "manifest.json"
BOUNDARY_FILE = ROOT / "datos" / "base" / "limites_cv.polyline.json.gz"
DATASET = "derived-drought-historical-monthly"
TARGETS = {
    "spi_3": ("spi", 3),
    "spei_3": ("spei", 3),
    "spei_6": ("spei", 6),
    "spei_12": ("spei", 12),
}
# Extensión REAL de Alicante, Castellón y Valencia; no la del NDMI provincial.
WEST, SOUTH, EAST, NORTH = -1.5289155851, 37.8438987327, 0.6886664515, 40.7886311989
# La rejilla fuente sigue a 0,25°. El PNG se pinta a mayor tamaño únicamente
# para recortar el borde con antialias, no para crear detalle meteorológico.
EXPORT_WIDTH = 1400
MASK_SUPERSAMPLE = 2
COLORS = [
    (-3.0, (128, 0, 38)),
    (-2.0, (175, 0, 42)),
    (-1.5, (215, 48, 39)),
    (-1.0, (244, 109, 67)),
    (-0.5, (253, 174, 97)),
    (0.0, (247, 247, 247)),
    (0.5, (171, 217, 233)),
    (1.0, (116, 173, 209)),
    (1.5, (69, 117, 180)),
    (2.0, (49, 54, 149)),
    (3.0, (28, 27, 96)),
]


def months_back(n: int) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    total = now.year * 12 + now.month - 1 - n
    return str(total // 12), f"{total % 12 + 1:02d}"


def request_period(client, year: str, month: str, dataset_type: str, path: Path) -> None:
    req = {
        "variable": [
            "standardised_precipitation_index",
            "standardised_precipitation_evapotranspiration_index",
        ],
        "accumulation_period": ["3", "6", "12"],
        "version": "1_0",
        "product_type": ["reanalysis"],
        "dataset_type": dataset_type,
        "year": [year],
        "month": [month],
        "area": [41.05, -1.85, 37.60, 1.05],
    }
    client.retrieve(DATASET, req, str(path))


def source_members(path: Path) -> list[tuple[str, bytes]]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            members = []
            for item in archive.infolist():
                if item.filename.lower().endswith(".nc") and not item.is_dir():
                    if item.file_size > 60_000_000:
                        raise ValueError(f"Archivo NetCDF demasiado grande: {item.filename}")
                    members.append((Path(item.filename).name, archive.read(item)))
            return members
    if path.suffix.lower() == ".nc":
        return [(path.name, path.read_bytes())]
    raise ValueError("La descarga no es un ZIP con NetCDF ni un archivo .nc")


from contextlib import contextmanager


@contextmanager
def open_netcdf(payload: bytes):
    """netCDF4 abre un fichero temporal real (admite NetCDF3 y NetCDF4)."""
    with tempfile.NamedTemporaryFile(suffix=".nc") as tmp:
        tmp.write(payload)
        tmp.flush()
        with xr.open_dataset(tmp.name, engine="netcdf4") as dataset:
            yield dataset


def names_for_member(payload: bytes, filename: str) -> list[tuple[str, str]]:
    """Identify index and accumulation from NetCDF variable names or source filename."""
    identified = {}
    with open_netcdf(payload) as ds:
        for variable in ds.data_vars:
            name = variable.lower().replace("-", "").replace("_", "")
            match = re.search(r"(spei|spi)0?(3|6|12)(?![0-9])", name)
            if not match:
                # A descriptive filename can disambiguate a generic NetCDF variable.
                match = re.search(r"(spei|spi)0?(3|6|12)(?![0-9])", filename.lower())
            if match:
                key = f"{match.group(1)}_{int(match.group(2))}"
                if key in TARGETS and key not in identified:
                    identified[key] = variable
    return list(identified.items())



def mercator_y(latitude: float | np.ndarray):
    """Coordenada vertical Mercator (igual que la proyección EPSG:3857 de Leaflet)."""
    return np.log(np.tan(np.pi / 4.0 + np.radians(latitude) / 2.0))


def decode_polyline(text: str, precision: int = 4) -> list[tuple[float, float]]:
    """Descodifica pares lat/lon en delta encoding; devuelve (lon, lat)."""
    accum = [0, 0]
    points = []
    pos = 0
    while pos < len(text):
        for axis in (0, 1):
            shift = 0
            value = 0
            while True:
                if pos >= len(text):
                    raise ValueError("Anillo cartográfico truncado")
                b = ord(text[pos]) - 63
                pos += 1
                if b < 0:
                    raise ValueError("Anillo cartográfico corrupto")
                value |= (b & 0x1F) << shift
                if b < 0x20:
                    break
                shift += 5
                if shift > 32:
                    raise ValueError("Coordenada cartográfica inválida")
            accum[axis] += ~(value >> 1) if value & 1 else value >> 1
        points.append((accum[1] / (10**precision), accum[0] / (10**precision)))
    return points


def load_cv_polygons() -> list[list[list[tuple[float, float]]]]:
    if not BOUNDARY_FILE.is_file():
        raise FileNotFoundError(f"Falta el límite geográfico obligatorio: {BOUNDARY_FILE}")
    with gzip.open(BOUNDARY_FILE, "rt", encoding="utf-8") as file:
        data = json.load(file)
    if data.get("format") != "metvlc-polyline-polygons-v1":
        raise ValueError("Formato de límite de la Comunitat Valenciana incorrecto")
    polygons = [[decode_polyline(ring, data["precision"]) for ring in polygon]
                for polygon in data.get("poligonos", [])]
    if len(polygons) < 3 or not all(polygon and len(polygon[0]) >= 4 for polygon in polygons):
        raise ValueError("El límite geográfico no contiene las tres provincias")
    return polygons


def soft_clip_cv(rgba: Image.Image, bounds: list) -> Image.Image:
    """Recorta los valores por la Comunitat Valenciana, antialias SOLO en el borde.

    Importante: se usa Mercator para que la costa y la frontera coincidan
    con el mapa base de Leaflet, que muestra las imágenes en EPSG:3857.
    """
    polygons = load_cv_polygons()
    width, height = rgba.size
    south, west = bounds[0]
    north, east = bounds[1]
    top_y, bottom_y = float(mercator_y(north)), float(mercator_y(south))
    sc = MASK_SUPERSAMPLE
    mask_large = Image.new("L", (width * sc, height * sc), 0)
    draw = ImageDraw.Draw(mask_large)

    def convert(points):
        return [
            ((lon - west) / (east - west) * width * sc,
             (top_y - float(mercator_y(lat))) / (top_y - bottom_y) * height * sc)
            for lon, lat in points
        ]

    for polygon in polygons:
        draw.polygon(convert(polygon[0]), fill=255)
        for hole in polygon[1:]:
            draw.polygon(convert(hole), fill=0)

    boundary_alpha = mask_large.resize((width, height), Image.Resampling.LANCZOS)
    if not boundary_alpha.getbbox():
        raise RuntimeError("La máscara de la Comunitat Valenciana ha quedado vacía")
    clipped = rgba.copy()
    clipped.putalpha(ImageChops.multiply(clipped.getchannel("A"), boundary_alpha))
    return clipped


def render_cv_image(rgba_south_north: np.ndarray, lats: np.ndarray,
                    lons: np.ndarray, bounds: list) -> Image.Image:
    """Remuestreo visual al píxel climático más cercano, SIN interpolación.

    El PNG incluye píxeles suficientes para reproducir el perímetro fino;
    la resolución real continúa siendo 0,25 grados.
    """
    south, west = bounds[0]
    north, east = bounds[1]
    top_y, bottom_y = float(mercator_y(north)), float(mercator_y(south))
    width = EXPORT_WIDTH
    height = max(900, round(width * (top_y - bottom_y) / math.radians(east - west)))
    # Centros de los píxeles de la imagen proyectada.
    longitudes = west + ((np.arange(width) + 0.5) / width) * (east - west)
    y_values = top_y - ((np.arange(height) + 0.5) / height) * (top_y - bottom_y)
    latitudes = np.degrees(2 * np.arctan(np.exp(y_values)) - np.pi / 2)
    dx = float(np.median(np.diff(lons)))
    dy = float(np.median(np.diff(lats)))
    xindices = np.clip(np.rint((longitudes - lons[0]) / dx).astype(int), 0, len(lons) - 1)
    yindices = np.clip(np.rint((latitudes - lats[0]) / dy).astype(int), 0, len(lats) - 1)
    image = Image.fromarray(rgba_south_north[yindices[:, None], xindices[None, :], :], "RGBA")
    return soft_clip_cv(image, bounds)


def extract_layer(payload: bytes, filename: str, variable: str) -> tuple[Image.Image, list, int, float]:
    with open_netcdf(payload) as ds:
        data = ds[variable]
        lat = next((name for name in ("latitude", "lat") if name in data.coords), None)
        lon = next((name for name in ("longitude", "lon") if name in data.coords), None)
        if not lat or not lon:
            raise ValueError(f"Sin coordenadas geográficas en {filename}")
        data = data.assign_coords({lon: ((data[lon] + 180) % 360) - 180})
        data = data.sortby(lon).sortby(lat)
        data = data.sel({lat: slice(SOUTH - .35, NORTH + .35), lon: slice(WEST - .35, EAST + .35)})
        if "time" in data.coords:
            stamps = np.atleast_1d(data["time"].values)
            if len(stamps) > 1:
                data = data.isel(time=-1)
        data = data.squeeze(drop=True)
        if data.ndim != 2 or set(data.dims) != {lat, lon}:
            raise ValueError(f"Dimensiones inesperadas en {filename}: {data.dims}")
        data = data.transpose(lat, lon)
        lats = np.asarray(data[lat].values, dtype=float)
        lons = np.asarray(data[lon].values, dtype=float)
        if len(lats) < 2 or len(lons) < 2:
            raise ValueError(f"La rejilla no cubre Valencia: {filename}")
        values = np.asarray(data.values, dtype=float)
    finite = np.isfinite(values) & (np.abs(values) <= 10)
    if finite.sum() < 3:
        raise ValueError(f"Sin valores válidos en {filename}")
    rgba = np.zeros((*values.shape, 4), dtype=np.uint8)
    anchors = [stop[0] for stop in COLORS]
    for channel in range(3):
        rgba[:, :, channel] = np.interp(
            np.nan_to_num(values, nan=0.0),
            anchors, [stop[1][channel] for stop in COLORS],
        ).astype(np.uint8)
    rgba[:, :, 3] = np.where(finite, 205, 0).astype(np.uint8)
    # Leaflet imageOverlay espera la primera fila orientada hacia el norte.
    # Se conserva la matriz orientada de sur a norte para remuestrear en Mercator.
    dx = float(np.median(np.diff(lons)))
    dy = float(np.median(np.diff(lats)))
    bounds = [
        [round(float(lats.min() - dy / 2), 8), round(float(lons.min() - dx / 2), 8)],
        [round(float(lats.max() + dy / 2), 8), round(float(lons.max() + dx / 2), 8)],
    ]
    if not (bounds[0][0] <= SOUTH and bounds[0][1] <= WEST and
            bounds[1][0] >= NORTH and bounds[1][1] >= EAST):
        raise ValueError(f"Rejilla insuficiente para las tres provincias: {bounds}")
    image = render_cv_image(rgba, lats, lons, bounds)
    return image, bounds, int(finite.sum()), max(abs(dx), abs(dy))


def prepare(path: Path, period: str, version: str) -> dict:
    by_id: dict[str, tuple[Image.Image, list, int, float]] = {}
    seen = set()
    for filename, payload in source_members(path):
        for key, variable in names_for_member(payload, filename):
            if key in seen:
                raise ValueError(f"Producto repetido en descarga: {key}")
            seen.add(key)
            by_id[key] = extract_layer(payload, filename, variable)
    missing = set(TARGETS) - set(by_id)
    if missing:
        raise ValueError(f"Faltan índices {sorted(missing)} para el periodo {period}")
    OUT.mkdir(parents=True, exist_ok=True)
    records = {}
    # Guardamos primero todas las imágenes y después publicamos el manifiesto.
    for key, (img, bounds, count, resolution) in by_id.items():
        dest = OUT / f"{key}.png"
        with tempfile.NamedTemporaryFile(suffix=".png", dir=OUT, delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            img.save(tmp_path, "PNG", optimize=True)
            os.replace(tmp_path, dest)
        finally:
            tmp_path.unlink(missing_ok=True)
        records[key] = {
            "archivo": f"{key}.png", "bounds": bounds,
            "periodo": period, "fuente": "Copernicus C3S · ERA5-Drought",
            "resolucion_aprox_grados": round(resolution, 4),
            "pixeles_validos": count,
            "recorte": "Comunitat Valenciana · Alicante, Castellón y Valencia",
            "borde": "antialias 2x; valores fuente sin interpolar",
            "resolucion_visual_px": list(img.size),
        }
    manifest = {
        "producto": "SPI/SPEI ERA5-Drought",
        "periodo": period,
        "dataset_type": version,
        "actualizado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fuente_url": "https://cds.climate.copernicus.eu/datasets/derived-drought-historical-monthly",
        "licencia": "CC-BY 4.0 - Copernicus Climate Change Service (C3S), ECMWF",
        "indicadores": records,
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json", dir=OUT, delete=False) as tmp:
        json.dump(manifest, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
        tmp_path = Path(tmp.name)
    os.replace(tmp_path, MANIFEST)
    return manifest


def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archivo", type=Path, help="ZIP/NetCDF local de ERA5-Drought, para pruebas")
    parser.add_argument("--periodo", help="AAAA-MM del archivo local")
    args = parser.parse_args()
    if args.archivo:
        if not args.periodo or not re.fullmatch(r"\d{4}-\d{2}", args.periodo):
            parser.error("--archivo requiere --periodo AAAA-MM")
        result = prepare(args.archivo, args.periodo, "archivo_local")
        print("Procesado:", result["periodo"], ", ".join(sorted(result["indicadores"])))
        return

    api_key = os.environ.get("CDSAPI_KEY", "").strip()
    if not api_key:
        raise SystemExit("Falta CDSAPI_KEY en GitHub Actions Secrets; no se modifican datos.")
    import cdsapi
    client = cdsapi.Client(url="https://cds.climate.copernicus.eu/api", key=api_key)
    old = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.exists() else {}
    errors = []
    # ERA5T intermedio puede tardar ~1 mes; el consolidado, 2-3 meses.
    attempts = [(n, "intermediate_dataset") for n in (1, 2, 3)] + [
        (n, "consolidated_dataset") for n in (2, 3, 4)
    ]
    for n, category in attempts:
        year, month = months_back(n)
        period = f"{year}-{month}"
        if old.get("periodo", "") > period:
            continue  # no reemplazar datos más recientes por un mes antiguo
        if old.get("periodo") == period and old.get("dataset_type") == "consolidated_dataset":
            print(f"Periodo {period} consolidado ya publicado.")
            return
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "drought.zip"
                print(f"Solicitando {category} {period}...")
                request_period(client, year, month, category, path)
                result = prepare(path, period, category)
                print("Publicado:", result["periodo"], ", ".join(sorted(result["indicadores"])))
                return
        except Exception as exc:
            errors.append(f"{period}/{category}: {exc}")
            print(f"Fallo de datos para {period}/{category}: {exc}", flush=True)
    raise SystemExit("No se han publicado datos nuevos; se conserva el último mapa válido.\n" + "\n".join(errors))


if __name__ == "__main__":
    run()
