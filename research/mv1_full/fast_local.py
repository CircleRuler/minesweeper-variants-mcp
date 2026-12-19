"""Offline public-only 1..8 square solver. Bits use x*w+y.
A native DFS explores both values after sound propagation. Base SAT is required;
a move is forced by propagation or by UNSAT of its opposite, never by a model.
For C/O/S the native engine is deliberately only a relaxation: the caller supplies
permanent layout clauses or uses an exact global engine to certify a stall.
"""
import ctypes as C
from functools import lru_cache
from pathlib import Path
import os
import time
import clues  # existing survey clue semantics; this module never receives the payload
U, I = C.c_uint64, C.c_int
P = C.POINTER
class Table(C.Structure):
    _fields_ = [("mask",U),("tab",P(I)),("expand",P(U))]
class Eye(C.Structure):
    _fields_ = [("ray",(U*9)*4),("len",I*4),("target",I),("signed_y",I)]
class Clause(C.Structure):
    _fields_ = [("pos",U),("neg",U)]
class Count(C.Structure):
    _fields_ = [("mask",U),("count",I)]
class Line(C.Structure):
    _fields_ = [("starts",U),("stride",I),("n",I),("mode",I)]
Stop = C.CFUNCTYPE(I)
class Board(C.Structure):
    _fields_ = [("all",U),("phase",U),("tables",P(Table)),("eyes",P(Eye)),
                ("clauses",P(Clause)),("counts",P(Count)),("lines",P(Line)),("order",P(U)),
                *((name,I) for name in "nt ne nc nk nl no cover bmi2".split()),
                ("stop",Stop),*((name,U) for name in "nodes model root_m root_s".split())]
def dll():
    path = Path(__file__).resolve().with_name("fastcore.dll" if os.name=="nt" else "fastcore.so")
    d = C.CDLL(str(path))
    d.make_table.argtypes = [P(I),P(C.c_ubyte),I]
    d.make_table.restype = None
    d.search.argtypes = [P(Board),U,U]
    d.search.restype = I
    return d
lib = dll()
BMI = lib.has_bmi2()
LOCAL = frozenset(("A","B","D","D'","H","Q","T","T'"))
@lru_cache(maxsize=8192)
def _support(allow):
    n = len(allow).bit_length()-1
    t = (I*(3**n))()
    lib.make_table(t,(C.c_ubyte*len(allow)).from_buffer_copy(allow),n)
    return t
@lru_cache(maxsize=8192)
def _exp(mask):
    out = [0]
    while mask:
        b = mask & -mask
        out += [v|b for v in out]
        mask ^= b
    return (U*len(out))(*out)
def table(mask,allow):
    return Table(mask,_support(allow),_exp(mask))
def _bit(w,x,y):
    return 1 << (x*w+y)
def _dirs(w,dirs,n,mode):
    for dx,dy in dirs:
        starts = 0
        for x in range(w):
            for y in range(w):
                if 0 <= x+(n-1)*dx < w and 0 <= y+(n-1)*dy < w:
                    a = x*w+y; z = (x+(n-1)*dx)*w+y+(n-1)*dy
                    starts |= 1<<min(a,z)
        if starts: yield Line(starts,abs(dx*w+dy),n,mode)
@lru_cache(maxsize=128)
def layout(tag,w,total):
    counts=[Count((1<<(w*w))-1,total)]; tables=[]; lines=[]; clauses=[]
    axis=((1,0),(0,1)); diag=((1,1),(1,-1)); all4=axis+diag
    if tag=="B":
        if total%w: clauses.append(Clause(0,0))
        for a in range(w):
            for row in (False,True):
                counts.append(Count(sum(_bit(w,*((i,a) if row else (a,i))) for i in range(w)),total//w))
    elif tag=="Q":
        for x in range(w-1):
            for y in range(w-1): clauses.append(Clause(sum(_bit(w,x+dx,y+dy) for dx in (0,1) for dy in (0,1)),0))
    elif tag=="D":
        for x in range(w):
            for y in range(w):
                cells=sorted([(x,y)]+[(x+a,y+b) for a,b in clues.CARD if 0<=x+a<w and 0<=y+b<w])
                center=1<<cells.index((x,y)); mask=sum(_bit(w,*p) for p in cells)
                tables.append(table(mask,bytes(not (k&center) or k.bit_count()==2 for k in range(1<<len(cells)))))
    elif tag in ("A","H","D'","T","T'"):
        groups={"A":[(((1,2),(1,-2),(2,1),(2,-1)),2,0)],"H":[(((0,1),),2,0)],
                "D'":[(diag,2,0),(axis,5,0)],"T":[(all4,3,0)],"T'":[(all4,3,2)]}
        for args in groups[tag]: lines.extend(_dirs(w,*args))
    elif tag not in ("C","O","S"): raise NotImplementedError(tag)
    return tables,counts,lines,clauses
@lru_cache(maxsize=32768)
def compile_clue(w,x,y,kind,value):
    if kind in ("E","E'"):
        e=Eye(); e.target=value-int(kind=="E"); e.signed_y=int(kind=="E'")
        for d,(dx,dy) in enumerate(clues.CARD):
            ray=list(clues._ray(x,y,dx,dy,w,w));e.len[d]=len(ray)
            for j,p in enumerate(ray,1): e.ray[d][j]=e.ray[d][j-1]|_bit(w,*p)
        return e
    cells=sorted(clues._cells(kind,x,y,w,w)); mask=sum(_bit(w,*p) for p in cells)
    if kind in clues.RING_KINDS:
        pos=[1<<clues.RING.index((a-x,b-y)) for a,b in cells]
        signals=[0]
        for b in pos: signals += [v|b for v in signals]
        patterns=set(clues._matching_masks(kind,value,sum(pos)))
        allow=bytes(s in patterns for s in signals)
    else:
        scores=[0]
        for p in cells:
            weight=clues._weight(kind,p); scores += [v+weight for v in scores]
        targets=((value-1,value+1) if kind in ("L","L+M") else (value,-value)) if kind in ("L","L+M","N","N+X","M+N") and value>=0 else (value,) if value>=0 else ()
        allow=bytes(s in targets for s in scores)
    return table(mask,allow)
def points(mask,w):
    while mask:
        b=mask&-mask; yield divmod(b.bit_length()-1,w); mask^=b
class Engine:
    def __init__(self,pair,w,total,budget):
        if not 1<=w<=8 or not 0<=total<=w*w: raise ValueError("invalid board dimensions or count")
        self.w=w; self.pair=pair; self.budget=budget; self.unknown=set(points((1<<(w*w))-1,w))
        t,k,l,c=layout(pair[0],w,total)
        self.t=list(t);self.k=k;self.l=l;self.c=list(c);self.e=[];self.m=self.s=0
        self.b=Board();self.b.all=(1<<(w*w))-1;self.b.cover=pair[0]=="T'";self.b.bmi2=BMI
        self.b.phase=0;self.order=[0]*(w*w);self.dirty=True
        self.b.stop=Stop(lambda: int(time.monotonic()>=self.deadline))
    def add_clause(self,positive_mask,negative_mask):
        if (positive_mask|negative_mask)&~self.b.all: raise ValueError("out-of-board clause")
        self.c.append(Clause(positive_mask,negative_mask));self.dirty=True
    def expose(self,p,kind,token=None):
        self.unknown.remove(p);bit=_bit(self.w,*p)
        if kind=="flag": self.m |= bit
        elif kind in ("safe","clue"): self.s |= bit
        else: raise ValueError("bad exposure")
        if kind=="clue":
            name,val=token
            if not clues._allowed(self.pair[1],name): raise NotImplementedError("unverified public clue kind")
            obj=compile_clue(self.w,*p,name,val)
            if isinstance(obj,Eye):
                self.e.append(obj);mask=0
                for ray,n in zip(obj.ray,obj.len): mask |= ray[n]
            else: self.t.append(obj); mask=obj.mask
            while mask:
                b=mask&-mask;self.order[b.bit_length()-1]+=1;mask^=b
            self.dirty=True
    def sync(self):
        if not self.dirty:return
        buckets={}
        for i,k in enumerate(self.order): buckets[k]=buckets.get(k,0)|(1<<i)
        order=[buckets[k] for k in sorted(buckets,reverse=True)]
        for typ,key,field,seq in ((Table,"nt","tables",self.t),(Count,"nk","counts",self.k),
                    (Line,"nl","lines",self.l),(Clause,"nc","clauses",self.c),(Eye,"ne","eyes",self.e),(U,"no","order",order)):
            setattr(self.b,key,len(seq));setattr(self.b,field,(typ*len(seq))(*seq))
        self.dirty=False
    def find(self,mine=0,safe=0,deadline=None):
        self.deadline=deadline if deadline is not None else time.monotonic()+self.budget
        if time.monotonic()>=self.deadline:return "timeout",0
        self.sync();r=lib.search(C.byref(self.b),self.m|mine,self.s|safe)
        return ("sat",self.b.model) if r==1 else ("unsat",0) if r==0 else ("timeout",0)
    def step(self,board_deadline):
        deadline=min(board_deadline,time.monotonic()+self.budget)
        def result(m,s): return "move",set(points(m,self.w)),set(points(s,self.w))
        st,base=self.find(deadline=deadline)
        if st!="sat":return ("inconsistent" if st=="unsat" else "timeout"),set(),set()
        u=self.b.all&~(self.m|self.s); fm=self.b.root_m&u; fs=self.b.root_s&u
        if fm|fs:return result(fm,fs)
        # Eliminate every disagreement of a second model at once. If a singleton
        # opposite is UNSAT we immediately return that proven move.
        while u:
            b=u&-u;self.b.phase=(~base)&self.b.all
            st,alt=self.find(0 if b&base else b,b if b&base else 0,deadline)
            if st=="unsat":return result(b&base,b&~base)
            if st!="sat":return "timeout",set(),set()
            u &= ~(alt^base)
        return "stalled",set(),set()
