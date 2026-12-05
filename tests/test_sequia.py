"""Pruebas offline del procesador ERA5-Drought: no requieren credenciales de CDS."""
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import unittest
import zipfile

import numpy as np
from PIL import Image
import xarray as xr


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "actualizar_sequia_cds.py"
spec = importlib.util.spec_from_file_location("sequia", SCRIPT)
sequia = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sequia)


class TestERA5Drought(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old_out, self.old_manifest = sequia.OUT, sequia.MANIFEST
        self.old_width = sequia.EXPORT_WIDTH
        sequia.EXPORT_WIDTH = 360
        sequia.OUT = self.root / "datos" / "sequia"
        sequia.MANIFEST = sequia.OUT / "manifest.json"
        self.addCleanup(self.restore)

    def restore(self):
        sequia.OUT, sequia.MANIFEST = self.old_out, self.old_manifest
        sequia.EXPORT_WIDTH = self.old_width

    def make_zip(self, keys, period="202610"):
        path = self.root / "descarga.zip"
        lat = np.arange(37.50, 41.26, 0.25)
        lon = np.arange(-1.75, 1.26, 0.25)
        with zipfile.ZipFile(path, "w") as archive:
            for index, key in enumerate(keys):
                name, duration = key.split("_")
                values = np.ones((len(lat), len(lon)), dtype=np.float64) * (index - 2)
                values[0, 0] = np.nan
                values[8, 1] = -2.0
                values[4, 7] = 2.0
                ds = xr.Dataset(
                    {name: (("latitude", "longitude"), values)},
                    coords={"latitude": lat, "longitude": lon},
                )
                file_path = self.root / f"{name}{duration}_gamma_global_era5t_moda_ref1991to2020_{period}.nc"
                ds.to_netcdf(file_path, engine="netcdf4")
                archive.write(file_path, file_path.name)
        return path

    @staticmethod
    def at(im, bounds, lat, lon):
        south, west = bounds[0]
        north, east = bounds[1]
        x = round((lon - west) / (east - west) * (im.width - 1))
        y = round((sequia.mercator_y(north) - sequia.mercator_y(lat)) /
                  (sequia.mercator_y(north) - sequia.mercator_y(south)) * (im.height - 1))
        return im.getpixel((x, y))

    def test_shape_uses_all_three_provinces(self):
        polygons = sequia.load_cv_polygons()
        self.assertGreaterEqual(len(polygons), 13)
        self.assertGreater(sum(len(ring) for polygon in polygons for ring in polygon), 100)

    def test_four_indices_generated_with_bounds_and_transparency(self):
        path = self.make_zip(sequia.TARGETS)
        result = sequia.prepare(path, "2026-10", "intermediate_dataset")
        self.assertEqual(set(result["indicadores"]), set(sequia.TARGETS))
        self.assertEqual(result["periodo"], "2026-10")
        for key in sequia.TARGETS:
            item = result["indicadores"][key]
            self.assertGreater(item["pixeles_validos"], 100)
            self.assertLessEqual(item["pixeles_validos"], (16 * 13) - 1)
            self.assertEqual(item["recorte"], "Comunitat Valenciana · Alicante, Castellón y Valencia")
            self.assertLess(item["bounds"][0][0], item["bounds"][1][0])
            self.assertLess(item["bounds"][0][1], item["bounds"][1][1])
            with Image.open(sequia.OUT / f"{key}.png") as im:
                self.assertEqual(im.width, 360)
                self.assertGreater(im.height, 400)
                # Centros dentro de las tres provincias, fuera en el mar y en el oeste.
                for lat, lon in [(39.47, -0.376), (38.35, -0.48), (40.0, -0.1)]:
                    self.assertGreater(self.at(im, item["bounds"], lat, lon)[3], 0)
                for lat, lon in [(39.1, 0.5), (39.4, -1.8)]:
                    if lon >= item["bounds"][0][1]:
                        self.assertEqual(self.at(im, item["bounds"], lat, lon)[3], 0)
                # Una celda climática mantiene el mismo RGB: no inventamos gradientes.
                rgb_a = self.at(im, item["bounds"], 39.47, -0.37)[:3]
                rgb_b = self.at(im, item["bounds"], 39.49, -0.35)[:3]
                self.assertEqual(rgb_a, rgb_b)
        self.assertEqual(json.loads(sequia.MANIFEST.read_text())["periodo"], "2026-10")

    def test_incomplete_download_never_replaces_prior_manifest(self):
        sequia.OUT.mkdir(parents=True, exist_ok=True)
        sequia.MANIFEST.write_text('{"periodo":"2026-09"}')
        path = self.make_zip(["spi_3"])
        with self.assertRaises(ValueError):
            sequia.prepare(path, "2026-10", "intermediate_dataset")
        self.assertEqual(json.loads(sequia.MANIFEST.read_text())["periodo"], "2026-09")


if __name__ == "__main__":
    unittest.main()
