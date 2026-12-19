"""Offline single-record timing; no coordinates, models or tokens are logged."""
from itertools import product
import json
import time
from collections import Counter
import z3
from survey import CORPUS, PublicSolver, replay
from retry_cuts import CutEngine

PAIR = ("C", "E")
ID = "[C][E]8x8-26-8596"
clock = time.monotonic


def record():
    with CORPUS.open(encoding="utf8") as fp:
        rows = [line.rstrip("\r\n").split("\t") for line in fp if line.startswith(ID + "\t")]
    if len(rows) != 1:
        raise ValueError("expected unique fixed record")
    pid, raw, _ = rows[0]
    return pid, raw, 26


class Meter:
    def __init__(self, solver, log):
        self.base, self.log = solver, log

    def __getattr__(self, key):
        return getattr(self.base, key)

    def check(self, *args):
        t = clock()
        r = self.base.check(*args)
        self.log.append((bool(args), str(r), clock()-t))
        return r


def baseline(rec, cls, seconds):
    metrics, checks = {}, []
    class First(cls):
        def __init__(self, *args):
            t = clock()
            super().__init__(*args)
            metrics["constructor_s"] = clock()-t
            self.s = Meter(self.s, checks)
            self.ready = clock()

        def step(self, deadline):
            metrics["public_input_s"] = clock()-self.ready
            state, _, _ = super().step(deadline)
            metrics["first_result"] = state
            return "end-of-probe", set(), set()
    replay(PAIR, 8, rec, seconds, seconds+3, First)
    metrics.update(first_check=checks[0][1], first_sat_s=checks[0][2],
                   proof_checks=len(checks)-1, proof_s=sum(x[2] for x in checks[1:]),
                   last_check=checks[-1][1], step_budget_s=seconds)
    return metrics


def bit(i):
    return 1 << i


class Budget(Exception):
    pass


class PatternBoard:
    """Public E patterns and optional C; bit i is one cell, never an answer anchor."""
    def __init__(self, pair, w, total, budget):
        assert pair == PAIR
        self.w, self.n, self.total, self.budget = w, w*w, total, budget
        self.all = bit(self.n)-1
        self.unknown = {(x,y) for x in range(w) for y in range(w)}
        self.m = self.s = 0
        self.tables = []
        self.left = sum(bit(y*w) for y in range(w))
        self.right = self.left << (w-1)
        self.stats = Counter()
        self.batches = []
        self.created = clock()

    def expose(self, p, kind, token=None):
        x,y = p
        self.unknown.remove(p)
        b = bit(y*self.w+x)
        if kind == "flag":
            self.m |= b
        else:
            self.s |= b
        if kind != "clue":
            return
        name, value = token
        assert name == "E"
        rays = []
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            a,c = x+dx,y+dy
            cells = []
            while 0 <= a < self.w and 0 <= c < self.w:
                cells.append(bit(c*self.w+a))
                a,c = a+dx,c+dy
            rays.append([(sum(cells[:k]),cells[k] if k<len(cells) else 0)
                         for k in range(min(value,len(cells)+1))])
        options = []
        for a,b,c in product(*(range(len(r)) for r in rays[:3])):
            d = value-1-a-b-c
            if 0 <= d < len(rays[3]):
                picked = [r[k] for r,k in zip(rays,(a,b,c,d))]
                options.append((sum(m for _,m in picked), sum(s for s,_ in picked)))
        self.tables.append(options)

    def adj(self, u):
        # Eight-neighbor dilation, including u.
        row = u | ((u & ~self.left)>>1) | ((u & ~self.right)<<1)
        return (row | row>>self.w | row<<self.w) & self.all

    def flood(self, seed, allowed):
        while True:
            more = self.adj(seed) & allowed
            if more == seed:
                return seed
            seed = more

    def find(self, m, s, connected, tables, end):
        """Return a witness mask, None exactly when exhaustive branches fail."""
        self.stats["nodes"] += 1
        if clock() >= end:
            raise Budget
        while True:
            old = m,s
            if m&s or m.bit_count()>self.total or s.bit_count()>self.n-self.total:
                return None
            if m.bit_count()==self.total:
                s = self.all ^ m
            if s.bit_count()==self.n-self.total:
                m = self.all ^ s
            if connected and m:
                group = self.flood(m & -m, self.all ^ s)
                if m & ~group or group.bit_count() < self.total:
                    return None
                s |= self.all ^ group
            reduced = []
            for opts in tables:
                live = [(a,b) for a,b in opts if not (a&s or b&m)]
                if not live:
                    return None
                a,b = live[0]
                for v,u in live[1:]:
                    a &= v
                    b &= u
                m |= a
                s |= b
                if len(live)>1:
                    reduced.append(live)
            tables = reduced
            if old == (m,s):
                break
        if tables:
            # Each first-blocker tuple describes one possible display.
            idx = min(range(len(tables)),key=lambda k:len(tables[k]))
            rest = tables[:idx]+tables[idx+1:]
            for a,b in tables[idx]:
                sol = self.find(m|a,s|b,connected,rest,end)
                if sol is not None:
                    return sol
            return None
        free = self.all ^ (m|s)
        if not connected:
            while m.bit_count()<self.total:
                b = free & -free
                free ^= b
                m |= b
            return m
        # Grow a connected cover for the mandatory mines using shortest paths.
        # A cover <= total can be padded inside its allowed component. A long
        # greedy cover is NOT infeasibility: branch exactly below.
        if not m:
            pending = free
            while pending:
                b = pending & -pending
                group = self.flood(b,free)
                if group.bit_count()>=self.total:
                    return self.find(b,s,True,[],end)
                pending ^= group
            return None
        cover = m & -m
        while m & ~cover:
            layers = [cover]
            while not layers[-1] & (m & ~cover):
                layers.append(self.adj(layers[-1]) & ~s)
            target = layers[-1] & (m & ~cover)
            cur = target & -target
            for layer in reversed(layers[:-1]):
                cover |= cur
                choices = self.adj(cur)&layer
                cur = choices & -choices
        if cover.bit_count()<=self.total:
            while cover.bit_count()<self.total:
                choices = self.adj(cover) & ~(cover|s)
                cover |= choices & -choices
            return cover
        choices = cover & free
        b = choices & -choices
        if not b:
            raise AssertionError("invalid branch")
        res = self.find(m|b,s,True,[],end)
        return res if res is not None else self.find(m,s|b,True,[],end)

    def step(self, board_end):
        start = clock()
        first = not self.batches
        if first:
            self.stats["initial_exposure_s"] = start-self.created
        end = min(start+self.budget,board_end)
        try:
            for connected in (False, True):
                level = "full" if connected else "relaxed"
                t = clock()
                base = self.find(self.m,self.s,connected,self.tables,end)
                duration = clock()-t
                self.stats[level+"_feasible_s"] += duration
                if first:
                    self.stats["first_"+level+"_feasible_s"] = duration
                if base is None:
                    return "inconsistent",set(),set()
                fixed = self.all ^ (self.m|self.s)
                t = clock()
                while fixed:
                    b = fixed & -fixed
                    mine = bool(base & b)
                    res = self.find(self.m | (0 if mine else b), self.s | (b if mine else 0),
                                    connected,self.tables,end)
                    self.stats[level+"_queries"] += 1
                    if res is None:
                        i = b.bit_length()-1
                        p = (i%self.w,i//self.w)
                        self.stats[level+"_moves"] += 1
                        duration = clock()-t
                        self.stats[level+"_proof_s"] += duration
                        if first:
                            self.stats["first_"+level+"_proof_s"] = duration
                        self.batches.append((level,clock()-start))
                        return "move", {p} if mine else set(), set() if mine else {p}
                    fixed &= ~(res ^ base)
                self.stats[level+"_proof_s"] += clock()-t
            return "stalled",set(),set()
        except Budget:
            return "timeout",set(),set()


def audit_impossible(w,total,givens,observed,limit):
    """Independent row-domain verifier, no sharing of DFS ray tables or connectivity code."""
    # A row and a column pattern agree at their intersection; at a clue
    # their clear spans sum to the displayed number plus one.
    n = 1<<w
    domain = [(1<<n)-1 for _ in range(2*w)]
    mines_at = [sum(1<<p for p in range(n) if (p>>j)&1) for j in range(w)]
    def span(p,j):
        left = max((k for k in range(j) if p>>k&1),default=-1)
        right = min((k for k in range(j+1,w) if p>>k&1),default=w)
        return right-left-1
    for (x,y),mine in givens.items():
        for a,j in ((y,x),(w+x,y)):
            domain[a] &= mines_at[j] if mine else ~mines_at[j]
    spans = {}
    for (x,y),target in observed.items():
        for j in (x,y):
            if j not in spans:
                spans[j] = [sum(1<<p for p in range(n) if not (p>>j&1) and span(p,j)==k)
                            for k in range(w+1)]
    def feasible(ds):
        if clock()>=limit:
            raise Budget
        while True:
            old = ds[:]
            for y in range(w):
                for x in range(w):
                    r,c = y,w+x
                    if (x,y) in observed:
                        target = observed[x,y]+1
                        rd = cd = 0
                        for k in range(max(1,target-w),min(w,target-1)+1):
                            a,b = spans[x][k],spans[y][target-k]
                            if ds[r]&a and ds[c]&b:
                                rd |= a
                                cd |= b
                        ds[r] &= rd
                        ds[c] &= cd
                    else:
                        for a,b,i,j in ((r,c,x,y),(c,r,y,x)):
                            if not ds[a]&mines_at[i]:
                                ds[b] &= ~mines_at[j]
                            if not ds[a]&~mines_at[i]:
                                ds[b] &= mines_at[j]
                    if not ds[r] or not ds[c]:
                        return False
            if old == ds:
                break
        can = {(x,y) for y in range(w) for x in range(w) if ds[y]&mines_at[x]}
        must = {(x,y) for x,y in can if not ds[y]&~mines_at[x]}
        if len(can)<total or len(must)>total:
            return False
        groups = can.copy()
        while groups:
            pending = [groups.pop()]
            component = set(pending)
            while pending:
                x,y = pending.pop()
                for dx,dy in product((-1,0,1),repeat=2):
                    q = x+dx,y+dy
                    if q in groups:
                        groups.remove(q)
                        component.add(q)
                        pending.append(q)
            if len(component)>=total and must<=component:
                break
        else:
            return False
        if len(can)==len(must):
            return True
        idx = min((i for i,d in enumerate(ds) if d.bit_count()>1),key=lambda i:ds[i].bit_count())
        choices = ds[idx]
        while choices:
            b = choices & -choices
            choices ^= b
            child = ds[:]
            child[idx] = b
            if feasible(child):
                return True
        return False
    return not feasible(domain)


class Audit(PatternBoard):
    """Second replay: independently refute every opposite action before releasing it."""
    def __init__(self, *args):
        super().__init__(*args)
        self.givens, self.observed = {}, {}
        self.verified = 0

    def expose(self, p, kind, token=None):
        super().expose(p,kind,token)
        self.givens[p] = kind=="flag"
        if kind=="clue":
            self.observed[p] = token[1]

    def step(self, deadline):
        state, mines, safes = super().step(deadline)
        if state != "move":
            return state, mines, safes
        p, = mines | safes
        given = self.givens.copy()
        given[p] = not bool(mines)
        try:
            ok = audit_impossible(self.w,self.total,given,self.observed,min(deadline,clock()+10))
        except Budget:
            return "audit-timeout",set(),set()
        if not ok:
            return "audit-counterexample",set(),set()
        self.verified += 1
        return state,mines,safes


def experiment():
    rec = record()
    report = {"rank": baseline(rec, PublicSolver, 1.5), "cuts":baseline(rec, CutEngine, 10)}
    made = []
    def build(*args):
        t = clock()
        model = PatternBoard(*args)
        made.append((model,t))
        return model
    run = replay(PAIR,8,rec,15,90,build)
    model, t = made[0]
    report["patterns"] = dict(status=run["status"], calls=run["calls"],
                              moves=run["flags"]+run["reveals"], elapsed_s=run["seconds"],
                              constructor_s=model.created-t, step_budget_s=15, board_budget_s=90,
                              first_move_s=model.batches[0][1] if model.batches else None,
                              **model.stats)
    audited = []
    def build_audit(*args):
        audited.append(Audit(*args))
        return audited[-1]
    audit = replay(PAIR,8,rec,15,120,build_audit)
    report["independent_audit"] = dict(status=audit["status"], verified=audited[0].verified,
                                       elapsed_s=audit["seconds"])
    return report


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2, sort_keys=True))
