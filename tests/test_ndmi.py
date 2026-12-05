"""Pruebas offline: sin credenciales ni consultas a Google Earth Engine."""
from datetime import datetime, timezone
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PIL import Image, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "actualizar_ndmi_ee.py"
spec = importlib.util.spec_from_file_location("ndmi_ee", SCRIPT)
ndmi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ndmi)


class TestNDMI(unittest.TestCase):
    def test_sld_original(self):
        xml = ndmi.make_sld()
        self.assertIn('ColorMap type="ramp"', xml)
        for value, color in ndmi.COLOR_STOPS:
            self.assertIn(f'quantity="{value:.3f}"', xml)
            self.assertIn(color, xml)
        self.assertEqual(len(ndmi.COLOR_STOPS), 6)

    def test_original_configuration(self):
        self.assertEqual(ndmi.PROVINCE_ASSET,
                         "projects/incendios-245615/assets/provincia_valencia")
        self.assertEqual(ndmi.COLLECTION, "COPERNICUS/S2_SR_HARMONIZED")
        self.assertEqual(ndmi.WINDOW_DAYS, 45)
        self.assertEqual(ndmi.MAX_CLOUD_SCENE, 30)
        self.assertEqual(ndmi.SCL_EXCLUDED, (3, 8, 9, 10, 11))
        self.assertEqual((ndmi.WIDTH, ndmi.HEIGHT), (1009, 1024))
        self.assertEqual(ndmi.OUT_IMAGE.name, "Layer0.png")

    def test_utc_window_inclusive(self):
        start, end = ndmi.utc_window(datetime(2026, 12, 5, tzinfo=timezone.utc))
        self.assertEqual((start, end), ("2026-10-22", "2026-12-06"))

    def test_credentials_not_optional_and_not_logged(self):
        with mock.patch.dict(os.environ, {"GEE_SERVICE_ACCOUNT_JSON": ""}):
            with self.assertRaisesRegex(RuntimeError, "GEE_SERVICE_ACCOUNT_JSON"):
                ndmi.init_ee()

    def test_valid_png_keeps_original_size_and_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Layer0.png"
            with mock.patch.object(ndmi, "WIDTH", 100), mock.patch.object(ndmi, "HEIGHT", 100):
                image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
                ImageDraw.Draw(image).ellipse((10, 12, 89, 87), fill=(20, 90, 200, 255))
                image.save(path)
                result = ndmi.check_png(path)
                self.assertGreater(result["fraccion_png_visible"], .08)
                self.assertEqual((result["ancho"], result["alto"]), (100, 100))
                image.putpixel((0, 0), (0, 0, 0, 255))
                image.save(path)
                with self.assertRaisesRegex(ValueError, "recorte transparente"):
                    ndmi.check_png(path)

    def test_reject_incomplete_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "download.png"
            path.write_bytes(b"not-a-png")
            with self.assertRaises(Exception):
                ndmi.check_png(path)


if __name__ == "__main__":
    unittest.main()
