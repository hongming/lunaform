import tempfile
import unittest
from pathlib import Path

from dem_cropper.print_guidance import find_bambu_studio, guidance_for
from dem_cropper.stl_job import StlJob


def job(**changes):
    values = dict(input_dem="input.tif", output_stl="output.stl")
    values.update(changes)
    return StlJob(**values)


class PrintGuidanceTests(unittest.TestCase):
    def test_balanced_point_four_nozzle_uses_practical_layer_range(self):
        self.assertEqual(guidance_for(job()).layer_height, "0.16–0.20 mm")

    def test_fine_mesh_suggests_finer_layers(self):
        self.assertEqual(guidance_for(job(mesh_quality="fine")).layer_height, "0.12–0.16 mm")

    def test_large_thin_model_has_warping_caution(self):
        self.assertEqual(guidance_for(job(model_size_mm=200, base_thickness_mm=1)).caution, "large_thin_base")

    def test_bambu_lookup_uses_first_existing_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "Missing.app"
            found = Path(folder) / "BambuStudio.app"
            found.mkdir()
            self.assertEqual(find_bambu_studio((missing, found)), found)


if __name__ == "__main__":
    unittest.main()
