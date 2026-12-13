"""Exercise output preservation and offline verification with a tiny local corpus."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import corpus_gen as corpus


class CorpusSafety(unittest.TestCase):
    def test_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / "keep.txt"
            marker.write_bytes(b"previous result")
            with self.assertRaisesRegex(SystemExit, "not empty"):
                corpus.output_directory(root, fresh=False)
            first = corpus.output_directory(root, fresh=True)
            second = corpus.output_directory(root, fresh=True)
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, root.resolve())
            self.assertEqual(second.parent, root.resolve())
            self.assertEqual(marker.read_bytes(), b"previous result")

    def test_check_reports_incomplete_and_integrity_failures(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            samples = root / "samples"
            samples.mkdir()
            fixtures = root / "fixtures"
            fixtures.mkdir()
            data = b"example fixture"
            fixture = corpus.write_fixture_file(fixtures, "plain", "plain.bin", data)
            archive = samples / "plain.gz"
            archive.write_bytes(gzip.compress(data, mtime=0))
            record = {"id": "plain-gzip", "archive": "samples/plain.gz", "format": "gzip",
                      "archive_sha256": corpus.sha256_file(archive), "source_fixture": "plain",
                      "options": [], "tags": [], "status": "created",
                      "members": [{"path": "plain.bin", "sha256": fixture["sha256"], "bytes": len(data)}]}
            capability_skip = {"id": "unsupported-by-cli", "status": "skipped", "archive": None}

            def check(records):
                (root / "manifest.json").write_text(json.dumps({"fixtures": [fixture], "samples": records}),
                                                    encoding="utf-8")
                report = io.StringIO()
                with patch.object(corpus, "detect_brotli", return_value=(None, None)), \
                        patch.object(corpus, "detect_sevenzip", return_value=(None, None)) as detect, \
                        contextlib.redirect_stdout(report):
                    status = corpus.main(["--check", str(root), "--sevenzip", "explicit-7z"])
                detect.assert_called_once_with(Path("explicit-7z"))
                return status, report.getvalue()

            status, report = check([record, capability_skip])
            self.assertEqual(status, 0, report)
            self.assertIn("1 verified, 1 unavailable at generation, 0 incomplete", report)

            # A generated archive with a missing decoder must stay incomplete,
            # including one marked skipped when it was originally generated.
            needs_7z = dict(record, id="needs-7z", format="7z", status="skipped")
            status, report = check([record, needs_7z])
            self.assertNotEqual(status, 0)
            self.assertIn("INCOMPLETE needs-7z", report)

            (fixtures / fixture["path"]).write_bytes(b"changed fixture")
            archive.write_bytes(gzip.compress(b"changed sample", mtime=0))
            status, report = check([record])
            self.assertNotEqual(status, 0)
            self.assertIn("fixture missing or sha256 changed", report)
            self.assertIn("archive sha256 changed", report)


if __name__ == "__main__":
    unittest.main()
