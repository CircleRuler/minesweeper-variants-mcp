"""Public-only second attempt for ordinary local layouts, independent of native DFS.
Use the survey layout and clue semantics, with a finite-domain SAT portfolio and
signed line-span encoding for eye clues. A timeout is never used as a proof.
"""
import time
import z3
import clues
import layout_local
from survey import PublicSolver


def _spans(v, p, axis, w):
    """Map each possible visible count along an axis (excluding center) to a formula."""
    rays = []
    for sign in (-1, 1):
        dx, dy = (sign, 0) if axis == 0 else (0, sign)
        ray = [v[q] for q in clues._ray(*p, dx, dy, w, w)]
        # First k cells clear, next blocked or off the board. No later cell is fixed.
        rays.append([z3.And([z3.Not(u) for u in ray[:k]] + ray[k:k+1])
                     for k in range(len(ray)+1)])
    options = {}
    for a, left in enumerate(rays[0]):
        for b, right in enumerate(rays[1]):
            options.setdefault(a+b, []).append(z3.And(left, right))
    return {n: z3.Or(group) for n,group in options.items()}


def eye(v, p, kind, value, w):
    if kind not in ("E", "E'") or type(value) != int:
        raise ValueError("expected a public eye token")
    h, vert = (_spans(v,p,axis,w) for axis in (0,1))
    # E = center + H + V; E-prime = H - V, signed, without center.
    terms = []
    for a, formula in h.items():
        b = value-1-a if kind == "E" else a-value
        if b in vert:
            terms.append(z3.And(formula, vert[b]))
    return z3.And(z3.Not(v[p]), z3.Or(terms))


class _RecordedFD:
    """Preserve original input ASTs; tactic solvers may rewrite their assertions."""
    def __init__(self):
        self.primary = z3.SolverFor("QF_FD")
        self.original = []
        self.alternate = None

    def __getattr__(self, key):
        return getattr(self.primary, key)

    def add(self, *args):
        self.original.extend(args)
        self.primary.add(*args)
        if self.alternate is not None:
            self.alternate.add(*args)

    def fallback(self):
        if self.alternate is None:
            self.alternate = z3.Solver()
            self.alternate.add(self.original)
        return self.alternate


class Engine(PublicSolver):
    """Persistent exact constraints; the fallback solver shares assertions, not a native engine."""
    def __init__(self, pair, w, total, budget):
        layout, self.tag = pair
        if layout not in layout_local.SUPPORTED:
            raise NotImplementedError("not an ordinary local layout")
        self.w, self.budget = w, budget
        self.z, self.clues = z3, clues
        self.s = _RecordedFD()
        self.alt = None
        self.v = {(x,y):z3.Bool(f"lr{x}_{y}") for y in range(w) for x in range(w)}
        self.unknown = set(self.v)
        self.s.add(z3.PbEq([(u,1) for u in self.v.values()], total))
        layout_local.add(layout, self.s, z3, self.v, w, w, total)

    def expose(self, p, kind, token=None):
        if kind == "clue" and token[0] in ("E", "E'"):
            if not clues._allowed(self.tag,token[0]):
                raise ValueError("unexpected public token")
            self.unknown.remove(p)
            self.s.add(eye(self.v,p,*token,self.w))
        elif kind in ("flag", "safe", "clue"):
            super().expose(p, kind, token)
        else:
            raise ValueError("unexpected exposure kind")

    def step(self, board_deadline):
        end = min(board_deadline,time.monotonic()+self.budget)
        def check(s, quantum, assume=None):
            remaining = min(quantum,end-time.monotonic())
            if remaining <= 0:
                return z3.unknown
            s.set(timeout=max(1,int(1000*remaining)))
            return s.check() if assume is None else s.check(assume)
        def solver(i):
            if i%2 == 0:
                return self.s
            if self.alt is None:
                self.alt = self.s.fallback()
            return self.alt
        def outcome(tag):
            return tag,set(),set()
        # Do not give a single tactic the whole step on a difficult first model.
        for i, quantum in enumerate((.6,1.2,3,6,12,24,48)):
            if time.monotonic() >= end:
                return outcome("timeout")
            s = solver(i)
            st = check(s,quantum)
            if st == z3.unsat:
                return outcome("inconsistent")
            if st == z3.sat:
                break
        else:
            return outcome("timeout")
        model = s.model()
        mine = {p for p in self.unknown if z3.is_true(model.eval(self.v[p],model_completion=True))}
        flip = {p:(z3.Not(self.v[p]) if p in mine else self.v[p]) for p in self.unknown}
        left = set(self.unknown)
        for j, quantum in enumerate((.25,.5,1,2,4,8,16,32)):
            if not left:
                return outcome("stalled")
            s = solver(i+j)
            # SAT eliminates all disagreements; UNSAT certifies this subset in full.
            # On unknown split a group instead of waiting on the same large disjunction.
            pending = [sorted(left)]
            while pending and left:
                if time.monotonic() >= end:
                    return outcome("timeout")
                group = [p for p in pending.pop() if p in left]
                if not group:
                    continue
                assumption = flip[group[0]] if len(group)==1 else z3.Or([flip[p] for p in group])
                st = check(s,quantum,assumption)
                if st == z3.unsat:
                    fixed = set(group)
                    return "move",fixed & mine,fixed-mine
                if st == z3.sat:
                    model = s.model()
                    left.difference_update([p for p in left if z3.is_true(model.eval(flip[p],model_completion=True))])
                    if len(group)>1:
                        pending.append(group)
                elif len(group)>1:
                    mid = len(group)//2
                    pending.extend([group[mid:],group[:mid]])
        return outcome("timeout" if left else "stalled")
