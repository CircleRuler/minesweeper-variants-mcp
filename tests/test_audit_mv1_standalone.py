import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_mv1_standalone as audit


class InventoryTests(unittest.TestCase):
    def test_keep_metadata_but_skip_combinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.txt"
            path.write_text("!!CLEARED\n[#'][@c]5x5-1-1\traw\n[Q][T]5x5-1-2\traw\n", encoding="utf8")
            self.assertEqual(audit.inventory(path), {"[#'][@c]": {"[#'][@c]5x5-1-1": "5x5"}})

    def test_outcome_is_not_synonymous_with_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.jsonl"
            pid = "[S]5x5-1-1"
            p2 = "[S]5x5-1-2"
            corpus = Path(tmp) / "source.txt"
            corpus.write_text(f"{pid}\traw\n{p2}\traw\n", encoding="utf8")
            digest = hashlib.sha256(corpus.read_bytes()).hexdigest()
            with patch.object(audit, "DB", corpus), patch.object(audit, "HISTORICAL_DB_SHA256", digest):
                row = json.dumps(dict(puzzle_id=pid, outcome="timeout")) + "\n"
                path.write_text(row, encoding="utf8")
                report = audit.reconcile([path])
                self.assertEqual(report["totals"], {"puzzles": 2, "attempted": 1, "solved": 0})
                self.assertEqual(report["rules"]["[S]"]["missing_ids"], [p2])
                path.write_text(row + row, encoding="utf8")
                with self.assertRaisesRegex(ValueError, "overlapping"):
                    audit.reconcile([path])
