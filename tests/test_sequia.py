"""Pruebas offline del procesador ERA5-Drought: no requieren credenciales de CDS."""
import importlib.util
import json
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
        sequia.OUT = self.root / "datos" / "sequia"
        sequia.MANIFEST = sequia.OUT / "manifest.json"
        self.addCleanup(self.restore)

    def restore(self):
        sequia.OUT, sequia.MANIFEST = self.old_out, self.old_manifest

    def make_zip(self, keys, period="202610"):
        path = self.root / "descarga.zip"
        lat = np.array([38.50, 39.0, 39.5, 40.0])
        lon = np.array([-1.50, -1.0, -0.5, 0.0])
        with zipfile.ZipFile(path, "w") as archive:
            for index, key in enumerate(keys):
                name, duration = key.split("_")
                values = np.ones((4, 4), dtype=np.float64) * (index - 2)
                values[0, 0] = np.nan
                values[3, 0] = -2.0
                values[0, 3] = 2.0
                ds = xr.Dataset(
                    {name: (("latitude", "longitude"), values)},
                    coords={"latitude": lat, "longitude": lon},
                )
                file_path = self.root / f"{name}{duration}_gamma_global_era5t_moda_ref1991to2020_{period}.nc"
                ds.to_netcdf(file_path, engine="netcdf4")
                archive.write(file_path, file_path.name)
        return path

    def test_four_indices_generated_with_bounds_and_transparency(self):
        path = self.make_zip(sequia.TARGETS)
        result = sequia.prepare(path, "2026-10", "intermediate_dataset")
        self.assertEqual(set(result["indicadores"]), set(sequia.TARGETS))
        self.assertEqual(result["periodo"], "2026-10")
        for key in sequia.TARGETS:
            item = result["indicadores"][key]
            self.assertEqual(item["pixeles_validos"], 15)
            self.assertLess(item["bounds"][0][0], item["bounds"][1][0])
            self.assertLess(item["bounds"][0][1], item["bounds"][1][1])
            with Image.open(sequia.OUT / f"{key}.png") as im:
                self.assertEqual(im.size, (4, 4))
                self.assertEqual(im.getpixel((0, 3))[3], 0)  # suroeste: NaN
                self.assertEqual(im.getpixel((0, 0))[3], 205)  # noroeste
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
