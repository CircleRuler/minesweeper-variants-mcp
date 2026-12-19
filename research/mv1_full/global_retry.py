"""Public-only retry for ordinary C/O/S pairs. Builds exclusively on frozen engines.
A relaxation may prove an UNSAT opposite but never a stall. Both child closures
are necessary under their respective literal; their intersection is unconditional.
C with only revealed sight clues also has an exact first-blocker/cover search.
"""
from functools import lru_cache
from itertools import product
import time
from fast_global_v2 import Engine as Native, local, points
import clues


class Exhausted(Exception): pass


def bits(mask):
    while mask:
        b = mask & -mask
        yield b
        mask ^= b


@lru_cache(8192)
def options(w,p,kind,value):
    rays = []
    for dx,dy in clues.CARD:
        arr,clear = [],0
        ray = list(clues._ray(*p,dx,dy,w,w))
        for k in range(len(ray)+1):
            b = 1 << (ray[k][0]*w+ray[k][1]) if k<len(ray) else 0
            arr.append((-k if kind=="E'" and dy else k,b,clear)); clear |= b
        rays.append(arr)
    last = {score:(m,s) for score,m,s in rays.pop()}
    cubes = []
    for a,b,c in product(*rays):
        d = last.get(value-int(kind=="E")-a[0]-b[0]-c[0])
        if d is not None: cubes.append((a[1]|b[1]|c[1]|d[0],a[2]|b[2]|c[2]|d[1]))
    return tuple(cubes)


class Engine(Native):
    def __init__(self,pair,w,total,budget):
        super().__init__(pair,w,total,budget)
        self.cubes=[] if pair[0]=="C" else None
        self.left=sum(1 << (k*w) for k in range(w))
        self.right=self.left << (w-1)
        self.total=total

    def expose(self,p,kind,token=None):
        super().expose(p,kind,token)
        if kind=="clue" and self.cubes is not None:
            if token[0] in ("E","E'"): self.cubes.append(options(self.w,p,*token))
            else: self.cubes=None

    def adj(self,u):
        row=u|((u&~self.left)>>1)|((u&~self.right)<<1)
        return (row|(row>>self.w)|(row<<self.w))&self.b.all

    def flood(self,u,may):
        while True:
            more=self.adj(u)&may
            if more==u:return u
            u=more

    def sight_search(self,m,s,cubes,end):
        if time.monotonic()>=end: raise Exhausted
        all_,total=self.b.all,self.total
        while True:
            if m&s or m.bit_count()>total or s.bit_count()>self.w**2-total:return None
            if m.bit_count()==total:s=all_^m
            if s.bit_count()==self.w**2-total:m=all_^s
            old=m,s
            if m:
                group=self.flood(m & -m,all_^s)
                if m & ~group or group.bit_count()<total:return None
                s |= all_^group
            live=[]
            for opts in cubes:
                filtered=[(a,b) for a,b in opts if not(a&s or b&m)]
                if not filtered:return None
                a,b=filtered[0]
                for aa,bb in filtered[1:]:a &= aa;b &= bb
                m |= a;s |= b
                if len(filtered)>1: live.append(filtered)
            cubes=live
            if old==(m,s):break
        if cubes:
            i=min(range(len(cubes)),key=lambda j:len(cubes[j]))
            rest=cubes[:i]+cubes[i+1:]
            for a,b in cubes[i]:
                res=self.sight_search(m|a,s|b,rest,end)
                if res is not None:return res
            return None
        # No unresolved sight clues. A connected cover of mandatory mines
        # may be padded to total within its potential component. Greedy failure
        # alone is NOT a contradiction; split on a free cover bit in that case.
        if not m:
            if not total:return 0
            free=all_^s
            while free:
                seed=free & -free;group=self.flood(seed,free)
                if group.bit_count()>=total:return self.sight_search(seed,s,(),end)
                free ^= group
            return None
        cover=m & -m
        while m & ~cover:
            layers=[cover]
            while not layers[-1] & (m^ (m&cover)):
                nxt=self.adj(layers[-1]) & ~s
                if nxt==layers[-1]:return None
                layers.append(nxt)
            targets=layers[-1]&m&~cover;cur=targets&-targets
            for layer in reversed(layers[:-1]):
                cover |= cur;near=self.adj(cur)&layer;cur=near & -near
        if cover.bit_count()<=total:
            while cover.bit_count()<total:
                near=self.adj(cover)&~(cover|s);cover |= near & -near
            return cover
        free=cover & ~m;b=free & -free
        assert b
        r=self.sight_search(m|b,s,(),end)
        return r if r is not None else self.sight_search(m,s|b,(),end)

    def sight_find(self,mine=0,safe=0,deadline=None):
        try: v=self.sight_search(self.m|mine,self.s|safe,self.cubes,deadline)
        except Exhausted:return "timeout",0
        return ("unsat",0) if v is None else ("sat",v)

    def step(self,board_deadline):
        start=time.monotonic();end=min(board_deadline,start+self.budget)
        def result(m,s):return "move",set(points(m,self.w)),set(points(s,self.w))
        def stop(st):return st,set(),set()
        if end<=start:return stop("timeout")
        self.sync();row=self.close(self.m,self.s)
        if row is None:return stop("inconsistent")
        m,s=row;u=self.b.all & ~(m|s)
        if (m^self.m)|(s^self.s):return result(m^self.m,s^self.s)
        if not u:return stop("stalled")
        fm=fs=0
        for b in bits(u):
            if time.monotonic()>=end:return stop("timeout")
            left,right=self.close(m|b,s),self.close(m,s|b)
            if left is None and right is None:return stop("inconsistent")
            if left is None:fs |= b
            elif right is None:fm |= b
            else:fm |= left[0]&right[0]&u;fs |= left[1]&right[1]&u
        if fm|fs:return result(fm,fs)
        # Each bounded search can be preempted; do not spend the board on one
        # poor assumption or a hard feasible base. Only exact disagreement
        # witnesses remove candidates from the final stall proof.
        def relaxed(mine=0,safe=0,deadline=None):return local.Engine.find(self,mine,safe,deadline)
        methods=[]
        if self.cubes:methods.append((self.sight_find,True))
        methods.extend(((relaxed,False),(self.find,True)))
        phase=0
        while time.monotonic()<end:
            quantum=min(0.012*(4**min(phase,7)),max(0.001,end-time.monotonic()))
            for fn,exact in methods:
                if time.monotonic()>=end:break
                deadline=lambda: min(end,time.monotonic()+quantum)
                self.b.phase = self.b.all if phase%2==0 else 0
                st,base=fn(deadline=deadline())
                if st=="unsat":return stop("inconsistent")
                if st=="timeout":continue
                pending=u;todo=u;self.b.phase=(~base)&self.b.all
                # Expensive ambiguous literals yield to another candidate.
                for b in bits(todo):
                    if time.monotonic()>=end:break
                    if not b&pending:continue
                    mine=bool(b&base)
                    st,alt=fn(0 if mine else b,b if mine else 0,deadline())
                    if st=="unsat":return result(b if mine else 0,0 if mine else b)
                    if st=="sat":pending &= ~(base^alt)
                if not pending and exact:return stop("stalled")
            phase+=1
        return stop("timeout")
