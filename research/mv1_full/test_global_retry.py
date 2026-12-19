"""Tiny independent model enumeration, plus optional replay of *at most* 3 committed misses."""
from itertools import product
import json
from pathlib import Path
import random
import sys
import time
import unittest
from global_retry import Engine
from fast_local import points
import clues,layout_global


class Public(unittest.TestCase):
    def test_sight_models(self):
        rng=random.Random(150)
        w=3;all_=511;coords=list(points(all_,w))
        legal={i:[m for m in range(512) if m.bit_count()==i and layout_global.valid("C",set(points(m,w)),w,w,i)] for i in range(1,8)}
        for _ in range(90):
            n=rng.randrange(1,8);models=legal[n];truth=rng.choice(models);snapshot=[]
            e=Engine(("C","#'"),w,n,1)
            for p in rng.sample(list(points(all_^truth,w)),2):
                code=rng.choice("IH");token=clues.render("#'",code,*p,set(points(truth,w)),w,w)
                e.expose(p,"clue",token);snapshot.append((p,code,token))
            legal_now=[m for m in models if all(p not in set(points(m,w)) and clues.render("#'",c,*p,set(points(m,w)),w,w)==t for p,c,t in snapshot)]
            for b in [0]+[1<<i for i in range(9)]:
                for mine,safe in ((b,0),(0,b)):
                    st,v=e.sight_find(mine,safe,time.monotonic()+1)
                    models_now=[m for m in legal_now if not (mine&~m or safe&m)]
                    self.assertEqual(st,"sat" if models_now else "unsat")
                    if models_now:self.assertIn(v,models_now)


def bench():
    from survey import catalog,replay
    here=Path(__file__).resolve().parent
    rows=[]
    for f in sorted((here/"evidence"/"first").glob("*.jsonl")):
        with f.open("rb") as fp:
            for line in fp:
                if not line.endswith(b"\n"):break
                r=json.loads(line);pair=tuple(r["pair"])
                if r["status"]=="timeout" and r["engine"]=="fast_global_v2.Engine" and not any(v["pair"]==r["pair"] for v in rows):rows.append(r)
                if len(rows)>=3:break
        if len(rows)>=3:break
    if not rows:raise ValueError("no committed ordinary global sample")
    data=catalog()
    for old in rows:
        pair=tuple(old["pair"]);w=old["size"]
        rec=next(r for r in data[pair][w] if r[0]==old["id"])
        row=replay(pair,w,rec,2,12,Engine)
        print(pair,"old",old["status"],old["calls"],old["seconds"],"new",row["status"],row["calls"],row["seconds"],flush=True)


if __name__=="__main__":
    if sys.argv[1:]==["--sample"]:bench()
    else:unittest.main()
