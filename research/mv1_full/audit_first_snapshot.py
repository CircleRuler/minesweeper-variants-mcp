"""Read-only mid-run audit of a fixed committed prefix of every first-pass shard."""
import argparse
from itertools import islice
from pathlib import Path
import shutil
import tempfile
import audit_full

def audit_prefix(root, n):
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/"first"; dest.mkdir(); source=root/"first"
        shutil.copyfile(source/"config.json",dest/"config.json")
        for file in source.glob("*.jsonl"):
            with file.open("rb") as f, (dest/file.name).open("xb") as g:
                for row in islice(f,n):
                    if not row.endswith(b"\n"): break
                    g.write(row)
        return audit_full.main(["--ledgers",tmp,"--output",str(Path(tmp)/"output"),"--partial"])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledgers",type=Path);p.add_argument("--rows",type=int,default=8)
    a=p.parse_args();raise SystemExit(audit_prefix(a.ledgers,a.rows))
