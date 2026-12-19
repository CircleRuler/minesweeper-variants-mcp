"""Third pass for remaining C/O timeouts: use valid connectivity cuts, same sample and clues."""
import argparse
import json
from pathlib import Path
import z3
import clues
from special import CutSolver
from survey import PublicSolver, catalog, replay, select


class CutEngine(PublicSolver):
    def __init__(self,pair,w,total,budget):
        layout,self.tag = pair
        if layout not in ("C","O"):
            raise NotImplementedError(layout)
        self.z,self.clues,self.w,self.budget = z3,clues,w,budget
        self.v = {(x,y):z3.Bool(f"c{x}_{y}") for x in range(w) for y in range(w)}
        self.unknown = set(self.v)
        self.s = CutSolver(z3.SolverFor("QF_FD"),self.v,layout,w,total)
        self.s.add(z3.PbEq([(b,1) for b in self.v.values()],total))
        if layout=="O":
            for x in range(w-1):
                for y in range(w-1):
                    a,b,c,d=(self.v[x,y],self.v[x+1,y],self.v[x,y+1],self.v[x+1,y+1])
                    self.s.add(z3.Or(a!=d,b!=c,a==b))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path,nargs="+")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    data=catalog()
    seen=set()
    with a.output.open("x",encoding="utf8",newline=chr(10)) as fp:
        for source in a.input:
            for line in source.read_text(encoding="utf8").splitlines():
                old=json.loads(line)
                pair,w=tuple(old["pair"]),old["size"]
                if old["status"]!="timeout" or pair[0] not in ("C","O"):
                    continue
                rec=select(data[pair][w])
                if rec[0]!=old["id"] or rec[0] in seen: raise ValueError("unplanned sample")
                seen.add(rec[0])
                row=replay(pair,w,rec,10,60,engine_class=CutEngine)
                row.update(budget=10,board_budget=60,encoding="public-component-cuts")
                print(json.dumps(row,sort_keys=True),file=fp,flush=True)
                print(pair,w,row["status"],flush=True)
