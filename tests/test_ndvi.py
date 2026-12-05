"""Pruebas offline: sin credenciales ni consultas a Google Earth Engine."""
from datetime import datetime, timezone
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PIL import Image, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "actualizar_ndvi_ee.py"
spec = importlib.util.spec_from_file_location("ndvi_ee", SCRIPT)
ndvi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ndvi)


class TestNDVI(unittest.TestCase):
    def test_sld_original(self):
        xml = ndvi.make_sld()
        self.assertIn('ColorMap type="ramp"', xml)
        for value, color in ndvi.COLOR_STOPS:
            self.assertIn(f'quantity="{value:.3f}"', xml)
            self.assertIn(color, xml)
        self.assertEqual(len(ndvi.COLOR_STOPS), 7)

    def test_original_configuration(self):
        self.assertEqual(ndvi.PROVINCE_ASSET,
                         "projects/incendios-245615/assets/provincia_valencia")
        self.assertEqual(ndvi.COLLECTION, "COPERNICUS/S2_SR_HARMONIZED")
        self.assertEqual(ndvi.WINDOW_DAYS, 45)
        self.assertEqual(ndvi.MAX_CLOUD_SCENE, 30)
        self.assertEqual(ndvi.SCL_EXCLUDED, (3, 8, 9, 10, 11))
        self.assertEqual((ndvi.WIDTH, ndvi.HEIGHT), (1009, 1024))
        self.assertEqual(ndvi.OUT_IMAGE.name, "ndvi_valencia.png")
        self.assertIn("datos/ndvi", ndvi.OUT_IMAGE.as_posix())
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('normalizedDifference(["B8", "B4"])', source)
        self.assertNotIn('normalizedDifference(["B8A", "B11"])', source)

    def test_utc_window_inclusive(self):
        start, end = ndvi.utc_window(datetime(2026, 12, 5, tzinfo=timezone.utc))
        self.assertEqual((start, end), ("2026-10-22", "2026-12-06"))

    def test_credentials_not_optional_and_not_logged(self):
        with mock.patch.dict(os.environ, {"GEE_SERVICE_ACCOUNT_JSON": ""}):
            with self.assertRaisesRegex(RuntimeError, "GEE_SERVICE_ACCOUNT_JSON"):
                ndvi.init_ee()

    def test_valid_png_keeps_original_size_and_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ndvi_valencia.png"
            with mock.patch.object(ndvi, "WIDTH", 100), mock.patch.object(ndvi, "HEIGHT", 100):
                image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
                ImageDraw.Draw(image).ellipse((10, 12, 89, 87), fill=(20, 90, 200, 255))
                image.save(path)
                result = ndvi.check_png(path)
                self.assertGreater(result["fraccion_png_visible"], .08)
                self.assertEqual((result["ancho"], result["alto"]), (100, 100))
                image.putpixel((0, 0), (0, 0, 0, 255))
                image.save(path)
                with self.assertRaisesRegex(ValueError, "recorte transparente"):
                    ndvi.check_png(path)

    def test_reject_incomplete_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "download.png"
            path.write_bytes(b"not-a-png")
            with self.assertRaises(Exception):
                ndvi.check_png(path)


if __name__ == "__main__":
    unittest.main()
