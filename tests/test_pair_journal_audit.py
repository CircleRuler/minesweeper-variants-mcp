"""Verify the release gate rejects corrupt/incomplete ledgers (synthetic IDs only)."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    from .audit_pair_journals import FAMILIES, audit
except ImportError:
    from audit_pair_journals import FAMILIES, audit


class PairAuditTests(unittest.TestCase):
    @contextmanager
    def fixture(self, families=FAMILIES):
        entries, rows = [], []
        for pair in families:
            for width in range(5,9):
                for index in range(200):
                    pid = f"{pair}{width}x{width}-1-{index}"
                    raw = f"{pid}\tfq" + "Q" * (width * width - 2) + "\tm"
                    rows.append(raw)
                    entries.append(dict(puzzle_id=pid, record_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                                        pair=pair, width=width, height=width, total=1, flags=1, reveals=1,
                                        outcome="solved", remaining=0, calls=1, solver_statuses={"complete":1},
                                        seconds=0.01, budget=6))
        with TemporaryDirectory() as folder:
            corpus, log = (Path(folder) / name for name in ("corpus", "ledger"))
            corpus.write_text("\n".join(rows), encoding="utf-8")
            yield corpus, log, entries

    def test_each_new_family_requires_exact_coverage_and_six_second_budget(self):
        for family in ("[Q][X]", "[T][X]"):
            with self.subTest(family=family), self.fixture(FAMILIES + (family,)) as (corpus, log, rows):
                target = [r for r in rows if r["pair"] == family]
                def check(records):
                    log.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
                    return audit(corpus, [log], (family,))
                self.assertEqual(check(target)["families"][family]["puzzles"], 800)
                with self.assertRaises(ValueError):
                    audit(corpus, [log])  # default still needs DX + QT
                for bad in (target[:-1], target[:-1]+[target[0]], target+[rows[0]],
                            [dict(r, budget=5) for r in target],
                            target[:-1]+[dict(target[-1], solver_statuses={"complete": True})],
                            target[:-1]+[dict(target[-1], record_sha256="bad")]):
                    with self.assertRaises(ValueError):
                        check(bad)

    def test_checks_every_id_batch_source_hash_and_action_count(self):
        with self.fixture() as (corpus, log, rows):
            def check(records):
                log.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
                return audit(corpus, [log])
            valid = check(rows)
            self.assertEqual(valid["families"]["[D][X]"]["calls"], 800)
            for bad in (rows[:-1], rows+[rows[0]],
                        rows[:-1]+[dict(rows[-1], record_sha256="bad")],
                        rows[:-1]+[dict(rows[-1], flags=0)],
                        rows[:-1]+[dict(rows[-1], solver_statuses={"timeout":1})]):
                with self.assertRaises(ValueError):
                    check(bad)
