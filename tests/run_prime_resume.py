"""Finish the standalone MV1 D'/E'/T' corpora, preserving evidence for each ID.
Legacy records are aggregate solved prefixes in the unfiltered original corpus order,
not fresh per-ID runs. Use --fresh to independently exercise those records too.
"""
import argparse
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from run_prime_corpus import ROOT, load, run_one

CORPUS = ROOT / 'game_data/mv1/puzzle/all_puzzles_dedup.txt'
SHA = '2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5'

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--fresh', action='store_true')
    ap.add_argument('--journal', type=Path, required=True)
    ap.add_argument('--export-dir', type=Path, help='with --fresh: write validated final per-variant JSONL')
    ap.add_argument('--budget', type=float, default=6.0)
    args = ap.parse_args()
    if args.export_dir and not args.fresh:
        ap.error('--export-dir requires --fresh (measured records only)')
    digest = hashlib.sha256(CORPUS.read_bytes()).hexdigest()
    if digest != SHA and not args.fresh:
        raise ValueError('Changed corpus: legacy prefix unsafe to inherit')
    solved = set()
    if args.journal.exists():
        for line in args.journal.read_text(encoding='utf8').splitlines():
            entry = json.loads(line)
            if entry['corpus_sha256'] != digest:
                raise ValueError('journal uses different corpus')
            if entry['result'] == 'solved' and entry['source'] == 'run':
                solved.add(entry['id'])
    failed = 0
    with args.journal.open('a', encoding='utf8', buffering=1) as log:
        for v in ("D'", "E'", "T'"):
            rows = load(CORPUS, v)
            if len(rows) != 800 or len({r[0] for r in rows}) != len(rows):
                raise ValueError('unexpected records')
            legacy = ROOT / 'logs' / (v[0].lower() + '_2026-12-18_z3.log')
            prefix = 0
            if not args.fresh:
                lines = legacy.read_text(encoding='utf8').splitlines()
                assert lines[0] == f'records=800 variant={v} budget=6.0'
                for idx, line in enumerate(lines[1:], 1):
                    n = idx * 100
                    if line != f"progress {n}/800 {{'solved': {n}}}":
                        raise ValueError('unrecognized legacy checkpoint')
                    prefix = n
            counts = Counter()
            print(f'{v}: inherited prefix {prefix}, {len(rows)-prefix} remaining before resume',flush=True)
            for idx, row in enumerate(rows, 1):
                name = row[0]
                size = re.search(r'(\d+x\d+)-', name).group(1)
                if idx <= prefix and name not in solved:
                    counts[size, 'legacy-prefix', 'solved'] += 1
                    continue
                if name in solved:
                    counts[size, 'journal', 'solved'] += 1
                    continue
                start = time.perf_counter()
                try:
                    result, calls, timed, detail = run_one(row, v, args.budget, 64)
                except Exception as exc:
                    result, calls, timed, detail = 'error', None, None, repr(exc)
                entry = dict(corpus_sha256=digest, id=name, ordinal=idx, size=size, variant=v, source='run', result=result, calls=calls, timed=timed, detail=detail, budget=args.budget, sec=round(time.perf_counter()-start,4))
                print(json.dumps(entry), file=log)
                counts[size, 'run', result] += 1
                failed += result != 'solved'
                if result != 'solved' or idx % 25 == 0:
                    print(f'{idx}/{len(rows)} {name} {result} {entry["sec"]}s', flush=True)
            for key, count in sorted(counts.items()):
                print(v, *key, count, flush=True)
    if args.export_dir:
        export_results(args.journal, args.export_dir, digest)
    return int(bool(failed))


def export_results(journal, directory, digest):
    directory.mkdir(exist_ok=True, parents=True)
    latest = {}
    for line in journal.read_text(encoding='utf8').splitlines():
        row = json.loads(line)
        if row['corpus_sha256'] != digest or row['source'] != 'run':
            raise ValueError('unsupported journal row')
        latest[row['id']] = row
    expected = set()
    for v in ("D'", "E'", "T'"):
        records = load(CORPUS, v)
        ids = [r[0] for r in records]
        expected.update(ids)
        if set(ids) - latest.keys():
            raise ValueError(f'incomplete measurements for {v}')
        target = directory / f'{v[0].lower()}prime_final.jsonl'
        with target.open('w', encoding='utf8') as stream:
            for idx, name in enumerate(ids, 1):
                row = latest[name]
                if row['ordinal'] != idx or row['variant'] != v:
                    raise ValueError(f'invalid measurement for {name}')
                print(json.dumps(dict(row, outcome=row['result'])), file=stream)
    if latest.keys() != expected:
        raise ValueError('unexpected IDs')

if __name__ == '__main__':
    raise SystemExit(main())
