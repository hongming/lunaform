import tempfile
import unittest
from pathlib import Path

from dem_cropper.cache_manager import (
    cache_paths_for_sources,
    clear_caches,
    format_bytes,
    summarize_caches,
)


class CacheManagerTests(unittest.TestCase):
    def test_summary_and_clear_only_owned_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "moon.tif"
            source.touch()
            unrelated = root / "keep.txt"
            unrelated.write_bytes(b"keep")
            paths = cache_paths_for_sources([source])
            for path in paths:
                path.mkdir()
                (path / "cache.bin").write_bytes(b"12345")
            summary = summarize_caches(paths)
            self.assertEqual(summary.file_count, 2)
            self.assertEqual(summary.size_bytes, 10)
            clear_caches(paths)
            self.assertTrue(unrelated.is_file())
            self.assertTrue(all(not path.exists() for path in paths))

    def test_duplicate_source_parents_are_deduplicated(self):
        source = Path("/private/tmp/a.tif")
        self.assertEqual(len(cache_paths_for_sources([source, source])), 2)

    def test_format_bytes(self):
        self.assertEqual(format_bytes(1024), "1.0 KB")


if __name__ == "__main__":
    unittest.main()
