"""Offline public bit-board engine for ordinary C/O/S pairs. No corpus access.

True/false deductions are necessary conditions. In the final search both polarities
of a free bit are exhaustive; deadlines never turn an unfinished branch into UNSAT.
"""
from functools import lru_cache
from itertools import product
from pathlib import Path
import sys
import time

SURVEY = Path(__file__).resolve().parent.parent / "mv1_survey"
if str(SURVEY) not in sys.path:
    sys.path.insert(0, str(SURVEY))
import clues


def bits(mask):
    while mask:
        v = mask & -mask
        yield v
        mask ^= v


class Budget(Exception):
    pass


@lru_cache(32768)
def clue_table(w, p, token):
    """Compile one displayed token into cubes of required mines/safes.
    The masks in columns below index cubes, not board cells.
    """
    kind, target = token
    x, y = p
    def bit(x, y): return 1 << (y*w+x)
    cubes = []
    if kind in ("E", "E'"):
        options = []
        for dx, dy in clues.CARD:
            ray = list(clues._ray(x,y,dx,dy,w,w))
            pref = 0
            arr = []
            for k in range(len(ray)+1):
                b = bit(*ray[k]) if k < len(ray) else 0
                arr.append((-k if kind == "E'" and dy else k, b, pref))
                pref |= b
            options.append(arr)
        for a,b,c in product(*options[:3]):
            k = target - (kind == "E") - a[0] - b[0] - c[0]
            for d in options[3]:
                if d[0] == k:
                    cubes.append((a[1]|b[1]|c[1]|d[1],a[2]|b[2]|c[2]|d[2]))
    else:
        coords = clues._cells(kind,x,y,w,w)
        vals = [bit(*q) for q in coords]
        weights = [clues._weight(kind,q) for q in coords]
        area = sum(vals)
        if kind in clues.RING_KINDS:
            ringbits = [1 << clues.RING.index((a-x,b-y)) for a,b in coords]
        for m in range(1 << len(vals)):
            if kind in clues.RING_KINDS:
                mask = sum(b for i,b in enumerate(ringbits) if m >> i & 1)
                ok = clues._ring_value(kind,mask) == target
            else:
                value = sum(v for i,v in enumerate(weights) if m >> i & 1)
                if kind in ("L", "L+M"):
                    ok = target in (value+1, abs(value-1))
                elif kind in ("N", "M+N", "N+X"):
                    ok = abs(value) == target
                else:
                    ok = value == target
            if ok:
                mines = sum(b for i,b in enumerate(vals) if m >> i & 1)
                cubes.append((mines,area ^ mines))
    return pack(cubes)


def pack(cubes):
    cols = {}
    for i,(m,s) in enumerate(cubes):
        for j,mask in enumerate((m,s)):
            for b in bits(mask):
                cols.setdefault(b,[0,0])[j] |= 1 << i
    return (1 << len(cubes))-1, tuple((b,a,c) for b,(a,c) in cols.items())


class Engine:
    def __init__(self,pair,w,total,budget):
        self.layout, self.tag = pair
        if self.layout not in ("C","S","O"):
            raise NotImplementedError(pair)
        self.w,self.total,self.budget = w,total,budget
        self.all = (1 << (w*w))-1
        self.left = sum(1 << (y*w) for y in range(w))
        self.right = self.left << (w-1)
        top = (1<<w)-1
        self.edge = top | (top << (w*(w-1))) | self.left | self.right
        self.unknown = {(x,y) for y in range(w) for x in range(w)}
        self.m = self.s = 0
        self.tables = []

    def expose(self,p,kind,token=None):
        self.unknown.remove(p)
        b = 1 << (p[1]*self.w+p[0])
        if kind == "flag": self.m |= b
        else: self.s |= b
        if kind == "clue":
            if not clues._allowed(self.tag,token[0]): raise ValueError("unexpected clue kind")
            self.tables.append(clue_table(self.w,p,token))

    def adjacent(self,u,eight=False):
        h = ((u & ~self.left)>>1) | ((u & ~self.right)<<1)
        v = (u|h) if eight else u
        return (h | (v>>self.w) | (v<<self.w)) & self.all

    def flood(self,seed,allow,eight):
        while True:
            more = seed | (self.adjacent(seed,eight)&allow)
            if more == seed: return seed
            seed = more

    def possible_group(self,need,may,n,eight):
        if not n: return 0
        if need:
            group = self.flood(need & -need,may,eight)
            return group if not need & ~group and group.bit_count()>=n else 0
        valid = 0
        while may:
            group = self.flood(may & -may,may,eight)
            if group.bit_count() >= n: valid |= group
            may ^= group
        return valid

    def degree(self,mask):
        """Bit-sliced masks of cells with >=1, >=2, >=3 neighbors."""
        a,b = (mask & ~self.left)>>1, (mask & ~self.right)<<1
        c,d = mask>>self.w,mask<<self.w
        ab,cd = a&b,c&d
        either,other = a|b,c|d
        return either|other,ab|cd|(either&other),(ab&other)|(cd&either)

    def layout_prop(self,m,s):
        all_ = self.all
        if self.layout == "O":
            # Every mine must be reachable from an edge in the potential mine graph.
            may = all_^s
            outside = self.flood(may & self.edge,may,False)
            if m & ~outside: return None
            s |= all_^outside
            group = self.possible_group(s,all_^m,self.w**2-self.total,False)
            if s & ~group or group.bit_count()<self.w**2-self.total: return None
            m |= all_^group
            # Four symmetric rotations: two diagonal mines forbid two diagonal safes.
            r,w = ~self.right,self.w
            def complete(a,b):
                # All expressions aligned at the top-left of each square.
                b1,b2,b3 = b>>1,b>>w,b>>(w+1)
                a1,a2,a3 = a>>1,a>>w,a>>(w+1)
                return ((a & a3 & b1 & r)<<w) | ((a & a3 & b2 & r)<<1) | (a1 & a2 & b3 & r) | ((a1 & a2 & b & r)<<(w+1))
            m,s = m|complete(m,s),s|complete(s,m)
        else:
            group = self.possible_group(m,all_^s,self.total,self.layout=="C")
            if m & ~group or group.bit_count()<self.total: return None
            s |= all_^group
            if self.layout == "S":
                if self.total < 2: return None
                one,two,three = self.degree(m)
                can1,can2,_ = self.degree(all_^s)
                s |= all_ & (three | ~can1)
                definite_ends = m & ~can2
                possibles = (all_^s) & ~two
                if definite_ends.bit_count()>2 or possibles.bit_count()<2: return None
                if possibles.bit_count()==2: m |= possibles
                # A saturated vertex may no longer acquire a new mine neighbor.
                s |= self.adjacent(two&m) & ~m
                m |= self.adjacent(definite_ends) & ~s
                if definite_ends.bit_count()==2:
                    # All other mines need two neighbors.
                    m |= self.adjacent((m & ~definite_ends) & ~self.degree(all_^s)[2]) & ~s
        return (m,s) if not m&s else None

    def prop(self,m,s,full):
        all_,total = self.all,self.total
        while True:
            old = m,s
            if m&s or m.bit_count()>total or s.bit_count()>self.w**2-total: return None
            if m.bit_count()==total: s = all_^m
            if s.bit_count()==self.w**2-total: m = all_^s
            if full:
                res = self.layout_prop(m,s)
                if res is None: return None
                m,s = res
            best,branch = float("inf"),0
            for allowed,cols in self.tables:
                live = allowed
                for b,ones,zeros in cols:
                    if m&b: live &= ~zeros
                    elif s&b: live &= ~ones
                if not live: return None
                branch0 = 0
                count = live.bit_count()
                for b,ones,zeros in cols:
                    if (m|s)&b: continue
                    if not live & ~ones: m |= b
                    elif not live & ~zeros: s |= b
                    elif (live&ones) and (live&zeros): branch0 |= b
                if branch0 and count<best: best,branch = count,branch0
            if (m,s)==old: return m,s,branch

    def search(self,m,s,full,pref,deadline):
        if time.monotonic() >= deadline: raise Budget
        row = self.prop(m,s,full)
        if row is None: return None
        m,s,branch = row
        if (m|s)==self.all: return m
        free = self.all ^ (m|s)
        if branch: free &= branch
        elif full and self.layout in ("S","C") and m and free & self.adjacent(m,self.layout=="C"):
            free &= self.adjacent(m,self.layout=="C")
        b = free & -free
        mine = bool(pref & b)
        for v in (mine,not mine):
            res = self.search(m | (b if v else 0),s | (0 if v else b),full,pref,deadline)
            if res is not None: return res
        return None

    def moves(self,m,s):
        def cells(mask):
            return {((b.bit_length()-1)%self.w,(b.bit_length()-1)//self.w) for b in bits(mask)}
        return "move",cells(m),cells(s)

    def step(self,board_deadline):
        end = min(time.monotonic()+self.budget,board_deadline)
        try:
            for full in (True,):
                if time.monotonic()>=end: raise Budget
                row = self.prop(self.m,self.s,full)
                if row is None: return "inconsistent",set(),set()
                m,s,_ = row
                if (m^self.m)|(s^self.s): return self.moves(m^self.m,s^self.s)
                # Failed-literal probing: a contradiction even in propagation suffices.
                free = self.all ^ (m|s)
                fm = fs = 0
                for b in bits(free):
                    if time.monotonic()>=end: raise Budget
                    if self.prop(m,s|b,full) is None: fm |= b
                    elif self.prop(m|b,s,full) is None: fs |= b
                if fm|fs: return self.moves(fm,fs)
                base = self.search(m,s,full,free,end)
                if base is None: return "inconsistent",set(),set()
                pending = free
                while pending:
                    b = pending & -pending
                    mine = bool(base & b)
                    witness = self.search(m|(0 if mine else b),s|(b if mine else 0),full,base^pending,end)
                    if witness is None: return self.moves(b if mine else 0,0 if mine else b)
                    pending &= ~(base^witness)
            return "stalled",set(),set()
        except Budget:
            return "timeout",set(),set()
