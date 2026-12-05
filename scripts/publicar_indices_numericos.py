#!/usr/bin/env python3
"""Publica datos numéricos reales NDMI/NDVI, nunca deducidos del color del PNG.

La rejilla compacta de consulta tiene ~150-200 m/celda, NO 10/20 m.
Se exporta el mosaico exacto y los filtros que usan los PNG del visor.
"""
from __future__ import annotations

import gzip
import importlib.util
import io
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datos" / "indices_punto"
SOURCE = ROOT / "scripts" / "actualizar_ndmi_ee.py"
NDVI_SOURCE = ROOT / "scripts" / "actualizar_ndvi_ee.py"


def load_source(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def decode_npy(payload: bytes, band: str, width: int, height: int) -> np.ndarray:
    content = np.load(io.BytesIO(payload), allow_pickle=False)
    if content.dtype.names:
        if band not in content.dtype.names:
            raise ValueError(f"Falta banda {band} en el NPY: {content.dtype.names}")
        content = content[band]
    content = np.squeeze(content)
    if content.shape != (height, width):
        raise ValueError(f"Dimensiones de rejilla inesperadas: {content.shape}")
    return content.astype("float32")


def encode_grid(values: np.ndarray) -> bytes:
    # Escala 1/10000; -32768 equivale a píxel sin observación válida.
    valid = np.isfinite(values) & (values >= -1) & (values <= 1)
    result = np.full(values.shape, -32768, dtype="<i2")
    result[valid] = np.rint(values[valid] * 10000).astype("<i2")
    coverage = np.count_nonzero(valid) / valid.size
    if not 0.08 < coverage < 0.90:
        raise ValueError(f"Rejilla fuera del recorte provincial: cobertura {coverage:.1%}")
    for y, x in [(0, 0), (0, -1), (-1, 0), (-1, -1)]:
        if valid[y, x]:
            raise ValueError("Rejilla no recortada: esquina no transparente")
    return gzip.compress(result.tobytes(order="C"), compresslevel=8, mtime=0)


def download_grid(image, rectangle, band, width, height):
    # Earth Engine devuelve una matriz binaria float32 estructurada, no una paleta.
    url = image.unmask(-9, sameFootprint=False).toFloat().getDownloadURL({
        "region": rectangle,
        "dimensions": f"{width}x{height}",
        "format": "NPY",
    })
    response = requests.get(url, timeout=(20, 180))
    response.raise_for_status()
    if len(response.content) > 30_000_000:
        raise RuntimeError("Respuesta NPY demasiado grande")
    return decode_npy(response.content, band, width, height)


def main():
    ndmi = load_source(SOURCE, "source_ndmi")
    ndvi = load_source(NDVI_SOURCE, "source_ndvi")
    ee = ndmi.init_ee()
    start, end = ndmi.utc_window()
    scenes, province = ndmi.collection_and_geometry(ee, start, end)
    count = int(scenes.size().getInfo())
    if not count:
        raise RuntimeError("No hay escenas Sentinel-2 utilizables")
    latest = datetime.fromtimestamp(
        int(scenes.aggregate_max("system:time_start").getInfo()) / 1000,
        tz=timezone.utc,
    ).isoformat()
    manifest_path = OUT / "manifest.json"
    if manifest_path.is_file():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if previous.get("ultima_escena_utc") == latest:
            print("La colección no presenta escenas más recientes: se conserva la rejilla.")
            return

    rectangle = ee.Geometry.Rectangle(
        list(ndmi.BOUNDING_BOX), proj="EPSG:4326", geodesic=False
    )
    layers = {
        "ndmi": ndmi.make_ndmi(scenes, province, ee),
        "ndvi": ndvi.make_ndvi(scenes, province, ee),
    }
    fraction = ndmi.clear_fraction(layers["ndmi"], province, ee)
    if fraction < ndmi.MIN_CLEAR_FRACTION:
        raise RuntimeError(f"Cobertura útil insuficiente ({fraction:.1%})")

    manifest = {
        "fuente": ndmi.COLLECTION,
        "metodo": "mosaico Sentinel-2 SR, máscara SCL, último píxel válido",
        "periodo_inicio": start,
        "periodo_fin_exclusivo": end,
        "ultima_escena_utc": latest,
        "advertencia_fecha": "Fecha de última escena de la colección, no necesariamente del píxel.",
        "numero_escenas": count,
        "cobertura_valida": round(fraction, 4),
        "bounds": [[ndmi.BOUNDING_BOX[1], ndmi.BOUNDING_BOX[0]],
                   [ndmi.BOUNDING_BOX[3], ndmi.BOUNDING_BOX[2]]],
        "width": ndmi.WIDTH,
        "height": ndmi.HEIGHT,
        "tipo": "int16-le-gzip",
        "factor": 0.0001,
        "nodata": -32768,
        "resolucion": "rejilla de exportación ~150-200 m; no 10/20 m nativos",
        "archivos": {"ndmi": "ndmi.i16.gz", "ndvi": "ndvi.i16.gz"},
        "publicado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with tempfile.TemporaryDirectory() as temporary:
        temp_dir = Path(temporary)
        for key, image in layers.items():
            raw = download_grid(image, rectangle, key.upper(), ndmi.WIDTH, ndmi.HEIGHT)
            encoded = encode_grid(raw)
            (temp_dir / manifest["archivos"][key]).write_bytes(encoded)
            print(f"{key.upper()}: {len(encoded)} bytes comprimidos")
        # No publicar ninguno de los dos si el otro falla.
        OUT.mkdir(parents=True, exist_ok=True)
        for filename in manifest["archivos"].values():
            (temp_dir / filename).replace(OUT / filename)
        temp_manifest = OUT / ".manifest.json.pending"
        temp_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temp_manifest.replace(manifest_path)
    print(f"Índices numéricos publicados. Última escena: {latest}")


if __name__ == "__main__":
    main()
