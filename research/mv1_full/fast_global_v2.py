"""Offline native C/O/S engine. No puzzle IDs, raw tiles, or hidden metadata."""
import ctypes as C
import os
from pathlib import Path
import sys
import time
SURVEY = Path(__file__).resolve().parent.parent / "mv1_survey"
if str(SURVEY) not in sys.path: sys.path.insert(0,str(SURVEY))
import fast_local as local
from fast_local import Board, I, P, U, points
lib = C.CDLL(str(Path(__file__).with_name("fast_global_native.dll" if os.name=="nt" else "fast_global_native.so")))
lib.search_global.argtypes = [P(Board),U,U,I,I,I]
lib.close_global.argtypes = [P(Board),P(U),P(U),I,I,I]
lib.search_global.restype = lib.close_global.restype = I


class Engine(local.Engine):
    def __init__(self,pair,w,total,budget):
        if pair[0] not in ("C","O","S"): raise NotImplementedError(pair)
        super().__init__(pair,w,total,budget)
        self.args = w,ord(pair[0]),total

    def find(self,mine=0,safe=0,deadline=None):
        self.deadline = deadline if deadline is not None else time.monotonic()+self.budget
        if time.monotonic() >= self.deadline: return "timeout",0
        self.sync()
        r = lib.search_global(C.byref(self.b),self.m|mine,self.s|safe,*self.args)
        return ("sat",self.b.model) if r==1 else ("unsat",0) if r==0 else ("timeout",0)

    def close(self,m,s):
        m,s = U(m),U(s)
        ok = lib.close_global(C.byref(self.b),C.byref(m),C.byref(s),*self.args)
        return (m.value,s.value) if ok else None

    def step(self,board_deadline):
        end = min(board_deadline,time.monotonic()+self.budget)
        def result(m,s): return "move",set(points(m,self.w)),set(points(s,self.w))
        if time.monotonic()>=end: return "timeout",set(),set()
        self.sync()
        row = self.close(self.m,self.s)
        if row is None: return "inconsistent",set(),set()
        m,s = row
        if (m^self.m)|(s^self.s): return result(m^self.m,s^self.s)
        pending = self.b.all & ~(m|s)
        fm = fs = 0
        while pending:
            if time.monotonic()>=end: return "timeout",set(),set()
            b = pending & -pending; pending ^= b
            if self.close(m,s|b) is None: fm |= b
            elif self.close(m|b,s) is None: fs |= b
        if fm|fs: return result(fm,fs)
        return super().step(end)
