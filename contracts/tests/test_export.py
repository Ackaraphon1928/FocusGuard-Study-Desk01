import tempfile
import unittest
from pathlib import Path

from parentsense_contracts.export import MODELS, export

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"


class ExportTests(unittest.TestCase):
    def test_committed_schema_is_fresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            written = export(Path(tmp))
            fresh = {path.name: path.read_bytes() for path in written}
        committed = {path.name: path.read_bytes() for path in SCHEMA_DIR.glob("*.json")}
        self.assertEqual(set(fresh), set(committed))
        for name, content in fresh.items():
            self.assertEqual(content, committed[name], f"{name} is stale; regenerate the schema")

    def test_one_file_per_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            written = export(Path(tmp))
        self.assertEqual([path.name for path in written], [f"{m.__name__}.schema.json" for m in MODELS])


if __name__ == "__main__":
    unittest.main()
