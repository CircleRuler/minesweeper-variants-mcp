"""Offline special-pair sample replay. No runtime dispatch or private outputs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

import z3
import clues
import layout_global
import layout_local
import survey

LAY = {("C","D"), ("C","Q"), ("C","T"), ("O","Q"), ("O","T")}
DUAL = {("L","M"): "LG", ("M","X"): "M", ("N","X"): "N", ("M","N"): "N"}
UW = ("U","W")
PAIRS = LAY | DUAL.keys() | {UW}


def layout_mod(tag):
    return layout_global if tag in ("C", "O") else layout_local


def u_valid(mines):
    return all((x+1,y) not in mines and (x,y+1) not in mines for x,y in mines)


def add_u(s, v):
    for (x,y), m in v.items():
        for q in ((x+1,y), (x,y+1)):
            if q in v:
                s.add(z3.Or(z3.Not(m), z3.Not(v[q])))


def render(pair, code, p, truth):
    """Private renderer. Output has only the uniform public kind and display."""
    x,y = p
    if pair == UW:
        if code != "T":
            raise ValueError("incorrect ring clue type")
        ring = [(x+dx,y+dy) in truth for dx,dy in ((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))]
        if all(ring):
            return ("W", (8,))
        i = ring.index(False)
        s = "".join("1" if b else "0" for b in ring[i:] + ring[:i])
        return ("W", tuple(sorted(map(len,filter(None,s.split("0"))))) or (0,))
    if pair not in PAIRS or code not in DUAL.get(pair, "O"):
        raise ValueError("incorrect numeric clue type")
    score = 0
    for a,b in truth:
        dx,dy = abs(x-a), abs(y-b)
        if not ((0 < dx+dy <= 2 and dx*dy == 0) if "X" in pair else max(dx,dy) == 1):
            continue
        odd = (a+b)%2
        weighted = 1+odd if "M" in pair else 1
        score += -weighted if odd and "N" in pair else weighted
    if "L" in pair:
        score = abs(score-1) if code == "L" else score+1
    return ("V" if pair in LAY else "+".join(pair), abs(score))


class CutSolver:
    """Exact C/O via separation of disconnected components of PUBLIC SAT models.

    A proper component K has fewer cells than the specified active total.
    Retaining even one cell of K therefore requires activating a neighbor
    outside K. Likewise an interior-only O mine component needs an exit.
    These cuts are valid beyond the model and independent of assumptions.
    """
    def __init__(self,s,v,tag,w,total):
        self.s,self.v,self.tag,self.w,self.total=s,v,tag,w,total
        self.ctx=s.ctx
    def add(self,*args):
        self.s.add(*args)
    def set(self,timeout):
        self.end=time.monotonic()+timeout/1000
    def check(self,*args):
        while True:
            left=self.end-time.monotonic()
            if left<=0:
                return z3.unknown
            self.s.set(timeout=max(1,int(left*1000)))
            res=self.s.check(*args)
            if res!=z3.sat:
                return res
            model=self.s.model()
            mines={p for p,b in self.v.items() if z3.is_true(model.eval(b,model_completion=True))}
            if not self.separate(mines):
                return res
    def model(self):
        return self.s.model()
    def separate(self,mines):
        board=set(self.v); cut=False
        axes=((1,0),(-1,0),(0,1),(0,-1))
        dirs=axes if self.tag=="O" else axes+((1,1),(-1,1),(-1,-1),(1,-1))
        groups=[(mines,True)]+([(board-mines,False)] if self.tag=="O" else [])
        for group,mine in groups:
            pending=set(group)
            while pending:
                queue=[pending.pop()]; component=set(queue); border=set()
                while queue:
                    x,y=queue.pop()
                    for dx,dy in dirs:
                        q=(x+dx,y+dy)
                        if q not in board:
                            continue
                        if q in pending:
                            component.add(q); pending.remove(q); queue.append(q)
                        elif q not in group:
                            border.add(q)
                outside=self.tag=="O" and mine
                if (outside and any(0 in p or self.w-1 in p for p in component)
                        or not outside and len(component)==len(group)):
                    continue
                # One representative remaining active suffices for this cut.
                b=self.v[min(component)]
                self.s.add(z3.Or([z3.Not(b) if mine else b]+[self.v[q] if mine else z3.Not(self.v[q]) for q in sorted(border)]))
                cut=True
        return cut


class Engine(survey.PublicSolver):
    """Only public parameters and exposed tokens; common UNSAT backbone step."""
    def __init__(self, pair, w, total, budget, cuts=False):
        if pair not in PAIRS:
            raise NotImplementedError(pair)
        self.w, self.budget = w, budget
        self.z, self.clues = z3, clues
        self.tag = "V" if pair in LAY else ("W" if pair == UW else "+".join(pair))
        self.s = z3.SolverFor("QF_FD")
        self.v = {(x,y): z3.Bool(f"sp{x}_{y}") for x in range(w) for y in range(w)}
        self.unknown = set(self.v)
        self.s.add(z3.PbEq([(m,1) for m in self.v.values()], total))
        if pair == UW:
            add_u(self.s, self.v)
        elif pair in LAY:
            for tag in pair:
                if cuts and tag in ("C","O"):
                    self.s = CutSolver(self.s,self.v,tag,w,total)
                    if tag=="O":
                        for x in range(w-1):
                            for y in range(w-1):
                                a,b,c,d=(self.v[x,y],self.v[x+1,y],self.v[x,y+1],self.v[x+1,y+1])
                                self.s.add(z3.Or(a!=d,b!=c,a==b))
                else:
                    layout_mod(tag).add(tag, self.s, z3, self.v, w, w, total)


def replay(pair,w,rec,budget=5,board_budget=30,cuts=False):
    name,raw,total = rec
    row = dict(id=name,pair=list(pair),size=w,status="invalid-record",flags=0,reveals=0,calls=0)
    if pair not in PAIRS:
        return dict(row,status="unsupported")
    alphabet = set("FQ" + DUAL.get(pair,"T" if pair==UW else "O"))
    if not raw.isascii() or len(raw)!=w*w or set(raw.upper())-alphabet:
        return row
    coords = [(x,y) for x in range(w) for y in range(w)]
    truth = {p for p,c in zip(coords,raw) if c.upper()=="F"}
    if len(truth)!=total:
        return row
    if (pair==UW and not u_valid(truth) or pair in LAY and not all(
            layout_mod(t).valid(t,truth,w,w,total) for t in pair)):
        return dict(row,status="layout-mismatch")
    start=time.monotonic()
    engine=Engine(pair,w,total,budget,cuts=cuts)
    def expose(p):
        x,y=p
        c=raw[x*w+y].upper()
        if c in "QF":
            engine.expose(p,"flag" if c=="F" else "safe")
        else:
            engine.expose(p,"clue", render(pair,c,p,truth))
    for p,c in zip(coords,raw):
        if c.isupper():
            expose(p)
    while engine.unknown:
        row["calls"]+=1
        status,mines,safes=engine.step(start+board_budget)
        if status!="move":
            row["status"]=status
            break
        if not (mines or safes) or mines & safes or not (mines|safes)<=engine.unknown:
            row["status"]="invalid-actions"
            break
        if mines-truth or safes&truth:
            row["status"]="unsafe"
            break
        for p in sorted(mines|safes):
            expose(p)
        row["flags"]+=len(mines)
        row["reveals"]+=len(safes)
    else:
        row["status"]="solved" if (row["flags"]==raw.count("f") and
            row["reveals"]==sum(c.islower() and c!="f" for c in raw)) else "accounting-error"
    return dict(row,remaining=len(engine.unknown),seconds=round(time.monotonic()-start,4))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output",required=True,type=Path)
    ap.add_argument("--retry-timeouts",type=Path,help="retry only initially timed-out layout samples using component cuts")
    args=ap.parse_args()
    retry_ids=None
    if args.retry_timeouts:
        with args.retry_timeouts.open(encoding="utf8") as f:
            retry_ids={row["id"] for row in map(json.loads,f) if row["status"]=="timeout" and tuple(row["pair"]) in LAY}
    data=survey.catalog()
    with args.output.open("x",encoding="utf8",newline="\n") as dest:
        for pair in sorted(PAIRS):
            rows=data[pair]
            outcomes=Counter()
            for w,group in sorted(rows.items()):
                rec=survey.select(group)
                if retry_ids is None:
                    row=replay(pair,w,rec)
                elif rec[0] in retry_ids:
                    row=replay(pair,w,rec,10,60,cuts=True)
                    row["retry"]="public-component-cuts"
                else:
                    continue
                row.update(size_inventory=len(group),family_inventory=sum(map(len,rows.values())))
                print(json.dumps(row,sort_keys=True),file=dest,flush=True)
                outcomes[row["status"]]+=1
            print(pair,dict(outcomes),flush=True)


if __name__=="__main__":
    main()
