"""Truth-checked full corpus runner for [D'], [E'] and [T']."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import prime_solvers

def clue(v, x, y, mines, w, h):
    if v == "E'":
        horizontal = vertical = 1
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = x, y
            while 0 <= nx + dx < w and 0 <= ny + dy < h:
                nx, ny = nx + dx, ny + dy
                if (nx, ny) in mines:
                    break
                if dx:
                    horizontal += 1
                else:
                    vertical += 1
        return horizontal - vertical
    return sum((nx, ny) in mines for ny in range(max(0, y-1), min(h, y+2))
               for nx in range(max(0, x-1), min(w, x+2)) if (nx, ny) != (x, y))

def valid_dprime(mines):
    if any((x+dx, y+dy) in mines for x, y in mines for dx, dy in ((1,1),(-1,1))):
        return False
    unseen = set(mines)
    while unseen:
        todo = [unseen.pop()]
        component = set(todo)
        while todo:
            x, y = todo.pop()
            for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
                p = (x+dx, y+dy)
                if p in unseen:
                    unseen.remove(p); component.add(p); todo.append(p)
        xs, ys = {x for x,_ in component}, {y for _,y in component}
        if len(component) > 4 or (len(xs) > 1 and len(ys) > 1): return False
        if len(xs) == 1 and len(ys) != len(component): return False
        if len(ys) == 1 and len(xs) != len(component): return False
    return True

def valid_tprime(mines):
    for x, y in mines:
        if not any(all((x+(start+i)*dx, y+(start+i)*dy) in mines for i in range(3))
                   for dx,dy in ((1,0),(0,1),(1,1),(1,-1)) for start in (-2,-1,0)):
            return False
    return True

def load(path, variant):
    pattern = re.compile(re.escape("[{}]".format(variant)) + r"(\d+)x(\d+)-(\d+)-\d+$")
    out=[]
    for line in path.read_text(encoding="utf-8").splitlines():
        fields=tuple(line.split("\t"))
        if fields and pattern.fullmatch(fields[0]):
            if len(fields)!=3: raise ValueError("bad record " + fields[0])
            out.append(fields)
    return out

def prepare(record, v):
    name, raw, _ = record
    m=re.fullmatch(re.escape("[{}]".format(v))+r"(\d+)x(\d+)-(\d+)-\d+",name)
    w,h,total=map(int,m.groups())
    if len(raw)!=w*h: raise ValueError("bad payload " + name)
    truth={(x,y) for x in range(w) for y in range(h) if raw[x*h+y].upper()=="F"}
    if len(truth)!=total: raise ValueError("mine total mismatch " + name)
    if v=="D'" and not valid_dprime(truth): raise ValueError("bad D' truth " + name)
    if v=="T'" and not valid_tprime(truth): raise ValueError("bad T' truth " + name)
    clue_char="H" if v=="E'" else "O"
    grid=[["#"]*w for _ in range(h)]; raw_at={}
    for x in range(w):
        for y in range(h):
            c=raw[x*h+y]; raw_at[(x,y)]=c
            if c.islower(): continue
            if c==clue_char: grid[y][x]=str(clue(v,x,y,truth,w,h))
            elif c in "QF": grid[y][x]=c
            else: raise ValueError("unexpected {} in {}".format(c,name))
    return name,w,h,total,truth,raw_at,grid

def run_one(record,v,budget,cap):
    name,w,h,total,truth,raw_at,grid=prepare(record,v); calls=0; timeout=False
    while True:
        if all(c!="#" for row in grid for c in row): return "solved",calls,timeout,None
        mines,safes,status=prime_solvers.solve_detailed(grid,w,h,total,v,budget,cap); calls+=1
        timeout |= status in ("timeout","partial-timeout")
        unknown={(x,y) for y in range(h) for x in range(w) if grid[y][x]=="#"}
        if (mines|safes)-unknown: return "invalid-actions",calls,timeout,name
        if mines-truth or safes&truth:
            return "unsafe",calls,timeout,(name,status,sorted(mines-truth),sorted(safes&truth))
        if not mines and not safes: return status,calls,timeout,None
        for x,y in mines: grid[y][x]="F"
        for x,y in safes:
            raw=raw_at[(x,y)]
            grid[y][x]=str(clue(v,x,y,truth,w,h)) if raw.upper()==("H" if v=="E'" else "O") else raw.upper()

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument("variant",choices=("D'","E'","T'"))
    ap.add_argument("--limit",type=int,default=0); ap.add_argument("--budget",type=float,default=6)
    ap.add_argument("--assume-cap",type=int,default=64); ap.add_argument("--ids",default="")
    args=ap.parse_args(); path=ROOT/"game_data"/"mv1"/"puzzle"/"all_puzzles_dedup.txt"
    records=load(path,args.variant)
    if args.ids:
        wanted=set(args.ids.split(",")); records=[r for r in records if r[0] in wanted]
        missing=wanted-{r[0] for r in records}
        if missing: raise ValueError("missing IDs " + repr(sorted(missing)))
    elif args.limit: records=records[:args.limit]
    print("records={} variant={} budget={}".format(len(records),args.variant,args.budget),flush=True)
    outcomes=Counter(); timeouts=[]; stalled=[]; started=time.monotonic(); calls=0
    for i,record in enumerate(records,1):
        result,n,timed,detail=run_one(record,args.variant,args.budget,args.assume_cap)
        outcomes[result]+=1; calls+=n
        if timed: timeouts.append(record[0])
        if result!="solved": stalled.append(record[0])
        if detail: print("COUNTEREXAMPLE",detail,flush=True); break
        if i%100==0 or i==len(records): print("progress {}/{} {}".format(i,len(records),dict(outcomes)),flush=True)
    print("RESULT",dict(outcomes)); print("TIMEOUT_IDS",timeouts); print("STALLED_IDS",stalled)
    print("SOLVER_CALLS {} elapsed {:.2f}s".format(calls,time.monotonic()-started))
    if outcomes["unsafe"] or outcomes["invalid-actions"] or outcomes["inconsistent"]: raise SystemExit(2)
    if records and outcomes["solved"]!=len(records): raise SystemExit(1)

if __name__=="__main__": main()
