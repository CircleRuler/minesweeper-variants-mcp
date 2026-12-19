"""Second pass on the same IDs that reached the first-pass time limit; never replace original logs."""
import argparse
import json
from pathlib import Path
from survey import catalog, replay, select


def retry(source,out,budget,board_budget):
    data = catalog()
    with out.open("x",encoding="utf8",newline=chr(10)) as fp:
        for line in source.read_text(encoding="utf8").splitlines():
            first=json.loads(line)
            if first["status"]!="timeout":
                continue
            pair,w = tuple(first["pair"]),first["size"]
            rec=select(data[pair][w])
            if rec[0]!=first["id"]: raise ValueError("sample changed")
            row=replay(pair,w,rec,budget,board_budget)
            row.update(budget=budget,board_budget=board_budget)
            print(json.dumps(row,sort_keys=True),file=fp,flush=True)
            print(pair,w,row["status"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--budget",type=float,default=5)
    p.add_argument("--board-budget",type=float,default=15)
    a=p.parse_args()
    retry(a.source,a.out,a.budget,a.board_budget)
