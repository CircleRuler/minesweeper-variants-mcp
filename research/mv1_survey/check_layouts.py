"""Check complete-layout records, not solvability, against independently coded predicates."""
import argparse
import csv
from survey import CORPUS, HERE, LAYOUTS, catalog
import layout_local, layout_global


def scan(corpus, out):
    data = catalog(corpus)
    with out.open("x", encoding="utf8", newline="") as fp:
        writer = csv.writer(fp, lineterminator=chr(10))
        writer.writerow(("pair", "size", "records", "layout_checked", "mismatches"))
        for pair,sizes in sorted(data.items()):
            tags = [tag for tag in pair if tag in LAYOUTS]
            for w, records in sorted(sizes.items()):
                checked = mismatch = 0
                for pid, raw, total in records:
                    if not tags:
                        continue
                    truth = {(i//w,i%w) for i,c in enumerate(raw) if c in "Ff"}
                    ok = len(raw) == w*w and len(truth) == total
                    for tag in tags:
                        mod = layout_global if tag in ("C","O","S") else layout_local
                        ok = ok and mod.valid(tag,truth,w,w,total)
                    checked += 1
                    mismatch += not ok
                writer.writerow(("".join("["+t+"]" for t in pair),w,len(records),checked,mismatch))


if __name__ == "__main__":
    from pathlib import Path
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--corpus",type=Path,default=CORPUS)
    a = p.parse_args()
    scan(a.corpus,a.output)
