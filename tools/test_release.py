"""Test the release boundary with a stubbed stage validator and disposable files."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

if __package__:
    from . import release
else:
    import release


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "character"
        self.output = self.base / "new.zip"
        self.assets = {"out/model.vrm": b"model", "src/build.sh": b"source",
                       "qa/複審.json": b"{}", "out/comparison.mp4": b"film"}
        self.files = {name: sha(data) for name, data in self.assets.items()}
        for name, data in self.assets.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (self.root / "src/build.sh").chmod(0o755)
        (self.root / "private.txt").write_bytes(b"not validated")
        self.validate = Mock(return_value=self.files)
        validator = patch.dict(sys.modules, {"check_stage": SimpleNamespace(validate=self.validate)})
        validator.start()
        self.addCleanup(validator.stop)

    def tearDown(self):
        self.assertEqual(list(self.base.rglob(".release-*.tmp")), [])

    def reject(self, root=None, output=None):
        out = output or self.output
        with self.assertRaises((ValueError, OSError)):
            release.release(root or self.root, out)
        self.assertFalse(out.exists())

    def test_cli_packages_only_checked_files_and_keeps_paths(self):
        args = ["release.py", str(self.root), "--output", str(self.output)]
        with patch.object(sys, "argv", args), patch.object(sys, "stdout", io.StringIO()) as stdout:
            release.main()
        self.assertIn("只核對", stdout.getvalue())
        self.assertIn("目視", stdout.getvalue())
        self.assertEqual(self.validate.call_args_list, [call(self.root, stage=8)] * 2)
        with ZipFile(self.output) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), sorted(self.files))
            self.assertTrue(archive.getinfo("src/build.sh").external_attr >> 16 & 0o111)
            for name, data in self.assets.items():
                self.assertEqual(archive.read(name), data)

    def test_stage_failure_cli_has_nonzero_exit_and_no_package(self):
        self.validate.side_effect = ValueError("missing review")
        args = ["release.py", str(self.root), "--output", str(self.output)]
        with patch.object(sys, "argv", args), patch.object(sys, "stderr", io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as error:
                release.main()
        self.assertEqual(error.exception.code, 1)
        self.assertIn("missing review", stderr.getvalue())
        self.assertFalse(self.output.exists())

    def test_incomplete_or_stale_manifest_rejected(self):
        for files in ({}, {"absent": sha(b"x")}, {"out/model.vrm": "invalid"},
                      {"out/model.vrm": sha(b"edited")}, {"out": sha(b"directory")}):
            with self.subTest(files=files):
                self.validate.return_value = files
                self.reject()

    def test_unsafe_or_duplicate_paths(self):
        outside = self.base / "secret"
        outside.write_bytes(b"other")
        for name in ("../secret", str(outside), "out/../private.txt", "out//model.vrm",
                     "./out/model.vrm", "out\\model.vrm", "C:/file", "out/model.vrm\0extra", "OUT/MODEL.VRM"):
            with self.subTest(name=name):
                self.validate.return_value = {**self.files, name: sha(b"other")}
                with self.assertRaisesRegex(ValueError, "路徑"):
                    release.release(self.root, self.output)
                self.assertFalse(self.output.exists())

    def test_reject_symlink_in_source_directory_and_file(self):
        link = self.base / "alias"
        link.symlink_to(self.root, target_is_directory=True)
        self.reject(root=link)
        self.reject(output=link / "out/new.zip")
        (self.root / "redirect").symlink_to(self.root / "out", target_is_directory=True)
        (self.root / "link").symlink_to(self.root / "out/model.vrm")
        for name in ("link", "redirect/model.vrm"):
            self.validate.return_value = {name: sha(b"model")}
            self.reject()

    def test_existing_output_and_dangling_symlink_never_overwritten(self):
        self.output.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            release.release(self.root, self.output)
        self.assertEqual(self.output.read_bytes(), b"keep")
        alias = self.base / "dangling.zip"
        alias.symlink_to(self.base / "nowhere")
        with self.assertRaises(FileExistsError):
            release.release(self.root, alias)
        self.assertTrue(alias.is_symlink())
        self.assertFalse((self.base / "nowhere").exists())

    def test_output_created_during_packaging_wins(self):
        def compete(root, stage):
            if self.validate.call_count == 2:
                self.output.write_bytes(b"first")
            return self.files

        self.validate.side_effect = compete
        with self.assertRaises(FileExistsError):
            release.release(self.root, self.output)
        self.assertEqual(self.output.read_bytes(), b"first")

    def test_staging_file_tampered_between_checks(self):
        def edit(root, stage):
            if self.validate.call_count == 2:
                next(self.base.glob(".release-*.tmp")).write_bytes(b"other")
            return self.files

        self.validate.side_effect = edit
        self.reject()

    def test_list_or_file_changes_after_copy(self):
        self.validate.side_effect = [self.files, {"out/model.vrm": sha(b"model")}]
        self.reject()
        self.validate.side_effect = [self.files, ValueError("review invalidated")]
        self.reject()

        def edit(root, stage):
            if self.validate.call_count == 2:
                (root / "out/model.vrm").write_bytes(b"new version")
            return self.files

        self.validate.reset_mock()
        self.validate.side_effect = edit
        self.reject()

    def test_interrupted_archive_leaves_nothing(self):
        with patch.object(release.ZipFile, "open", side_effect=OSError("disk full")):
            self.reject()


if __name__ == "__main__":
    unittest.main()
