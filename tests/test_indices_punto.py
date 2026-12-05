"""Pruebas offline de los raster numéricos publicados para MetVlc."""
import gzip
import importlib.util
import io
from pathlib import Path
import unittest

import numpy as np


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/publicar_indices_numericos.py"
spec = importlib.util.spec_from_file_location("publicar_indices", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class TestNumericos(unittest.TestCase):
    def test_roundtrip(self):
        raw = np.full((20, 20), np.nan, dtype="float32")
        raw[5:15, 5:15] = np.float32(0.23527)
        compressed = mod.encode_grid(raw)
        decoded = np.frombuffer(gzip.decompress(compressed), dtype="<i2").reshape(20, 20)
        self.assertEqual(int(decoded[0, 0]), -32768)
        self.assertEqual(int(decoded[10, 10]), 2353)

    def test_reject_empty_and_uncropped(self):
        with self.assertRaises(ValueError):
            mod.encode_grid(np.full((20, 20), np.nan, dtype="float32"))
        with self.assertRaises(ValueError):
            mod.encode_grid(np.zeros((20, 20), dtype="float32"))

    def test_npy_structured(self):
        values = np.zeros((3, 5), dtype=[("NDMI", "f4")])
        values["NDMI"] = 0.3
        buf = io.BytesIO()
        np.save(buf, values)
        got = mod.decode_npy(buf.getvalue(), "NDMI", 5, 3)
        self.assertEqual(got.shape, (3, 5))
        self.assertAlmostEqual(float(got[0, 0]), 0.3, places=5)


if __name__ == "__main__":
    unittest.main()
