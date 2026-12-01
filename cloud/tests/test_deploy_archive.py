import importlib.util
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_deploy_archive.py"
FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def load_script():
    spec = importlib.util.spec_from_file_location("build_deploy_archive", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(path: Path, content: bytes = b"") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


class DeployArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.site = self.tmp / "site"
        self.src = self.tmp / "src" / "parentsense_cloud"
        self.placeholder = self.tmp / "placeholder.zip"
        self.mod = load_script()

        for name in ("portal", "handin"):
            write(self.site / "parentsense_cloud" / name / "__init__.py")
            write(self.site / "parentsense_cloud" / name / "handler.py", b"real " + name.encode())
            write(self.src / name / "__init__.py")
        write(self.site / "parentsense_cloud" / "__init__.py")
        write(self.site / "parentsense_cloud" / "portal" / "__pycache__" / "x.cpython-312.pyc", b"\0")
        write(self.site / "parentsense_cloud" / "portal" / "stray.pyc", b"\0")
        write(self.site / "boto3" / "__init__.py", b"boto")
        (self.site / "empty_dir").mkdir()

        with zipfile.ZipFile(self.placeholder, "w") as zf:
            zf.writestr("parentsense_cloud/__init__.py", "")
            for name in ("portal", "handin", "report"):
                zf.writestr(f"parentsense_cloud/{name}/__init__.py", "")
                zf.writestr(f"parentsense_cloud/{name}/handler.py", "stub")

    def build(self, name: str) -> Path:
        out = self.tmp / name / "lambda.zip"
        self.added = self.mod.build_archive(self.site, self.placeholder, self.src, out)
        return out

    def test_identical_bytes_across_builds(self):
        out1 = self.build("one")
        for path in self.site.rglob("*"):
            os.utime(path, (1_900_000_000, 1_900_000_000))
        out2 = self.build("two")
        self.assertEqual(out1.read_bytes(), out2.read_bytes())

    def test_adds_only_missing_stubs(self):
        out = self.build("one")
        self.assertEqual(self.added, ["report"])
        with zipfile.ZipFile(out) as zf:
            self.assertEqual(zf.read("parentsense_cloud/portal/handler.py"), b"real portal")
            self.assertEqual(zf.read("parentsense_cloud/report/handler.py"), b"stub")
            self.assertIn("parentsense_cloud/report/__init__.py", zf.namelist())

    def test_excludes_bytecode(self):
        with zipfile.ZipFile(self.build("one")) as zf:
            names = zf.namelist()
        self.assertFalse([n for n in names if "__pycache__" in n or n.endswith(".pyc")])
        self.assertIn("boto3/__init__.py", names)

    def test_entries_sorted_with_fixed_time_and_mode(self):
        with zipfile.ZipFile(self.build("one")) as zf:
            infos = zf.infolist()
        names = [i.filename for i in infos]
        self.assertEqual(names, sorted(names))
        self.assertTrue(all(not n.endswith("/") for n in names))
        for info in infos:
            self.assertEqual(info.date_time, FIXED_TIME)
            self.assertEqual(info.external_attr >> 16, 0o644)


if __name__ == "__main__":
    unittest.main()
