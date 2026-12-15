"""极简 CDCL SAT 求解器（含基数约束编码）。

为什么需要它：
  `[T]` 的主要约束是「三格至多两雷」这种弱三元子句，实例是**欠约束**的
  （47 变量只有 95 条约束，远低于 3-SAT 阈值）。这带来一个反直觉的后果：

      找解极容易   —— min-conflicts 几十毫秒就能命中
      证明无解极难 —— 反证「某格必取某值」要靠 UNSAT，朴素 DPLL 会爆炸

  实测：单格反证在 400 万节点上限、400 秒预算下仍不收敛。

  CDCL 用「冲突子句学习 + 非时序回跳」把这类证明从「做不到」压到毫秒级。

字面量编码（和 MiniSat 一致）：
    变量 v 为正整数；「v 为真」= (v << 1)，「v 为假」= (v << 1) | 1
    取反就是 lit ^ 1

接口：
    s = SAT()
    v = s.new_var()
    s.add_clause([v << 1, ((w << 1) | 1)])
    ok = s.solve([assumps])        # True / False / None(超时)
    s.model[v]                     # 1 / -1 / 0

  基数约束：at_most / at_least / exactly（Sinz 顺序计数器编码）
"""

import heapq
import time


class SAT:
    def __init__(self):
        self.n = 0
        self.clauses = []          # list[list[int]]
        self.watches = [[], []]    # 按字面量索引
        self.val = [0]             # 每变量：1 真 / -1 假 / 0 未定
        self.lv = [0]              # 决策层
        self.reason = [-1]         # 导致赋值的子句下标，-1 表示决策
        self.phase = [1]           # 相位保存
        self.trail = []
        self.lim = []
        self.qhead = 0
        self.act = [0.0]           # VSIDS 活动度
        self.inc = 1.0
        self.heap = []
        self.seen = [0]
        self.toclear = []
        self.units = []
        self._ready = False
        self.ok = True
        self.model = None
        self.nconf = 0

    # ---------------------------------------------------------------- 基础
    def new_var(self):
        self.n += 1
        self.val.append(0)
        self.lv.append(0)
        self.reason.append(-1)
        self.phase.append(1)
        self.act.append(0.0)
        self.seen.append(0)
        self.watches.append([])
        self.watches.append([])
        heapq.heappush(self.heap, (0.0, self.n))
        return self.n

    def set_phase(self, var, val):
        """预设分支相位（只影响搜索顺序，不构成约束）。

        用途：先用便宜的近似法（如 CEGAR）拿到一个接近正确的解，
        再把它的取值设成相位，让 CDCL 首次分支就朝这个方向走。
        这不会影响正确性 —— 相位只是「优先试哪个值」的提示。
        """
        self.phase[var] = 1 if val else -1

    def lit_val(self, lit):
        v = self.val[lit >> 1]
        if v == 0:
            return 0
        return v if (lit & 1) == 0 else -v

    def decision_level(self):
        return len(self.lim)

    def enqueue(self, lit, from_):
        v = lit >> 1
        self.val[v] = 1 if (lit & 1) == 0 else -1
        self.phase[v] = self.val[v]
        self.lv[v] = len(self.lim)
        self.reason[v] = from_
        self.trail.append(lit)

    def add_clause(self, lits):
        """添加永久子句；允许在多次 solve() 之间增量调用。"""
        if not self.ok:
            return False
        # 假设查询的赋值不是永久事实，简化新子句前必须先回到根层。
        self.cancel_until(0)
        raw = []
        seen = set()
        for lit in lits:
            if (lit ^ 1) in seen:
                return True                      # XOR 1 才是此编码的取反
            if lit not in seen:
                seen.add(lit)
                raw.append(lit)

        # 根层赋值已经是原公式的推论，可安全用于化简。尤其要移除已为假
        # 的 watched literal：旧赋值已经传播过，不会为新 watch 再触发一次。
        out = []
        for lit in raw:
            value = self.lit_val(lit)
            if value == 1:
                return True
            if value == 0:
                out.append(lit)
        self.model = None
        if not out:
            self.ok = False
            return False
        # 下一次 solve() 必须处理新单元；保留已有根层赋值和学习子句。
        self._ready = False
        if len(out) == 1:
            self.units.append(out[0])
            return True
        ci = len(self.clauses)
        self.clauses.append(out)
        self.watches[out[0]].append(ci)
        self.watches[out[1]].append(ci)
        return True

    def _setup(self):
        """在 solve 开头统一处理单元子句。

        为什么不在 add_clause 里就地传播：建库阶段后续子句还没加进来，
        就地传播会错过它们的 watch，导致已经矛盾的实例被判成可满足。
        统一延后到这里，此时子句集合已固定。
        """
        if self._ready:
            return True
        self._ready = True
        for lit in self.units:
            v = self.lit_val(lit)
            if v == -1:
                self.ok = False
                return False
            if v == 0:
                self.enqueue(lit, -1)
        if self.propagate() != -1:
            self.ok = False
            return False
        return True

    # ---------------------------------------------------------------- 传播
    def propagate(self):
        while self.qhead < len(self.trail):
            p = self.trail[self.qhead]
            self.qhead += 1
            fl = p ^ 1
            ws = self.watches[fl]
            i = j = 0
            nw = len(ws)
            while i < nw:
                ci = ws[i]
                i += 1
                c = self.clauses[ci]
                if c[0] == fl:
                    c[0] = c[1]
                    c[1] = fl
                first = c[0]
                if self.lit_val(first) == 1:
                    ws[j] = ci
                    j += 1
                    continue
                swapped = False
                for k in range(2, len(c)):
                    lk = c[k]
                    if self.lit_val(lk) != -1:
                        c[1] = lk
                        c[k] = fl
                        self.watches[lk].append(ci)
                        swapped = True
                        break
                if swapped:
                    continue
                ws[j] = ci
                j += 1
                if self.lit_val(first) == -1:
                    while i < nw:
                        ws[j] = ws[i]
                        j += 1
                        i += 1
                    del ws[j:]
                    self.qhead = len(self.trail)
                    return ci
                self.enqueue(first, ci)
            del ws[j:]
        return -1

    # ---------------------------------------------------------------- 学习
    def bump(self, v):
        self.act[v] += self.inc
        if self.act[v] > 1e100:
            for i in range(1, self.n + 1):
                self.act[i] *= 1e-100
            self.inc *= 1e-100
        heapq.heappush(self.heap, (-self.act[v], v))

    def analyze(self, confl):
        """1UIP 冲突分析，返回 (学习子句, 回跳层)。"""
        learnt = [0]
        counter = 0
        p = 0
        idx = len(self.trail) - 1
        dl = self.decision_level()
        while True:
            c = self.clauses[confl]
            start = 0 if p == 0 else 1
            for k in range(start, len(c)):
                q = c[k]
                v = q >> 1
                if not self.seen[v] and self.lv[v] > 0:
                    self.seen[v] = 1
                    self.toclear.append(v)
                    self.bump(v)
                    if self.lv[v] >= dl:
                        counter += 1
                    else:
                        learnt.append(q)
            while not self.seen[self.trail[idx] >> 1]:
                idx -= 1
            p = self.trail[idx]
            idx -= 1
            v = p >> 1
            confl = self.reason[v]
            self.seen[v] = 0
            counter -= 1
            if counter == 0:
                break

        learnt[0] = p ^ 1
        for v in self.toclear:
            self.seen[v] = 0
        self.toclear.clear()

        if len(learnt) == 1:
            return learnt, 0
        mi = 1
        for k in range(2, len(learnt)):
            if self.lv[learnt[k] >> 1] > self.lv[learnt[mi] >> 1]:
                mi = k
        learnt[1], learnt[mi] = learnt[mi], learnt[1]
        return learnt, self.lv[learnt[1] >> 1]

    def add_learnt(self, learnt):
        if len(learnt) == 1:
            self.enqueue(learnt[0], -1)
            return
        ci = len(self.clauses)
        self.clauses.append(learnt)
        self.watches[learnt[0]].append(ci)
        self.watches[learnt[1]].append(ci)
        self.enqueue(learnt[0], ci)

    def cancel_until(self, lvl):
        if self.decision_level() <= lvl:
            return
        cut = self.lim[lvl]
        for i in range(len(self.trail) - 1, cut - 1, -1):
            v = self.trail[i] >> 1
            self.val[v] = 0
            self.reason[v] = -1
            self.lv[v] = 0
            heapq.heappush(self.heap, (-self.act[v], v))
        del self.trail[cut:]
        del self.lim[lvl:]
        self.qhead = len(self.trail)

    def pick_lit(self):
        while self.heap:
            _a, v = heapq.heappop(self.heap)
            if self.val[v] == 0:
                return (v << 1) | (0 if self.phase[v] >= 0 else 1)
        for v in range(1, self.n + 1):
            if self.val[v] == 0:
                return (v << 1) | (0 if self.phase[v] >= 0 else 1)
        return 0

    # ---------------------------------------------------------------- 求解
    def solve(self, assumps=(), deadline=None):
        """返回 True / False / None（超时）。"""
        if not self.ok:
            return False
        if not self._setup():
            return False
        self.cancel_until(0)
        confl_since_restart = 0
        restart = 100
        while True:
            confl = self.propagate()
            if confl != -1:
                if self.decision_level() == 0:
                    self.ok = False
                    return False
                learnt, bt = self.analyze(confl)
                self.cancel_until(bt)
                self.add_learnt(learnt)
                self.nconf += 1
                confl_since_restart += 1
                if deadline is not None and (self.nconf & 255) == 0 \
                        and time.time() > deadline:
                    self.cancel_until(0)
                    return None
                if confl_since_restart >= restart:
                    restart = int(restart * 1.5) + 1
                    confl_since_restart = 0
                    self.cancel_until(0)
            else:
                if self.decision_level() < len(assumps):
                    p = assumps[self.decision_level()]
                    lv = self.lit_val(p)
                    if lv == 1:
                        self.lim.append(len(self.trail))
                    elif lv == -1:
                        self.cancel_until(0)
                        return False
                    else:
                        self.lim.append(len(self.trail))
                        self.enqueue(p, -1)
                else:
                    pl = self.pick_lit()
                    if pl == 0:
                        self.model = list(self.val)
                        self.cancel_until(0)
                        return True
                    self.lim.append(len(self.trail))
                    self.enqueue(pl, -1)


# ---------------------------------------------------------------- 基数编码

def at_most(sat, lits, k):
    """至多 k 个为真（Sinz 顺序计数器）。"""
    lits = list(lits)
    n = len(lits)
    if k >= n:
        return
    if k < 0:
        sat.ok = False
        return
    if k == 0:
        for l in lits:
            sat.add_clause([l ^ 1])
        return
    if k == n - 1:
        sat.add_clause([l ^ 1 for l in lits])
        return
    s = [[sat.new_var() for _ in range(k)] for _ in range(n - 1)]
    sat.add_clause([lits[0] ^ 1, s[0][0] << 1])
    for j in range(1, k):
        sat.add_clause([(s[0][j] << 1) ^ 1])
    for i in range(1, n - 1):
        sat.add_clause([lits[i] ^ 1, s[i][0] << 1])
        sat.add_clause([(s[i - 1][0] << 1) ^ 1, s[i][0] << 1])
        for j in range(1, k):
            sat.add_clause([lits[i] ^ 1,
                            (s[i - 1][j - 1] << 1) ^ 1,
                            s[i][j] << 1])
            sat.add_clause([(s[i - 1][j] << 1) ^ 1, s[i][j] << 1])
        sat.add_clause([lits[i] ^ 1, (s[i - 1][k - 1] << 1) ^ 1])
    sat.add_clause([lits[n - 1] ^ 1, (s[n - 2][k - 1] << 1) ^ 1])


def at_least(sat, lits, k):
    """至少 k 个为真。"""
    lits = list(lits)
    at_most(sat, [l ^ 1 for l in lits], len(lits) - k)


def exactly(sat, lits, k):
    """恰好 k 个为真。"""
    lits = list(lits)
    at_most(sat, lits, k)
    at_least(sat, lits, k)


# ---------------------------------------------------------------- 自测

if __name__ == "__main__":
    import itertools
    import random

    random.seed(2024)
    bad = 0
    for trial in range(400):
        nv = random.randint(1, 7)
        s = SAT()
        vs = [s.new_var() for _ in range(nv)]
        raw = []
        for _ in range(random.randint(1, 8)):
            idxs = [i for i in range(nv) if random.random() < 0.5]
            if not idxs:
                continue
            signs = [random.random() < 0.5 for _ in idxs]
            cl = [((vs[i] << 1) if sg else ((vs[i] << 1) | 1))
                  for i, sg in zip(idxs, signs)]
            raw.append(cl)
            s.add_clause(cl)
        assump = []
        if random.random() < 0.6:
            i = random.randrange(nv)
            assump = [(vs[i] << 1) if random.random() < 0.5 else ((vs[i] << 1) | 1)]

        def brute():
            for bits in itertools.product([0, 1], repeat=nv):
                okc = True
                for cl in raw:
                    if not any(((lit & 1) == 0) == (bits[(lit >> 1) - 1] == 1)
                               for lit in cl):
                        okc = False
                        break
                if not okc:
                    continue
                if assump:
                    lit = assump[0]
                    if ((lit & 1) == 0) != (bits[(lit >> 1) - 1] == 1):
                        continue
                return True
            return False

        got = s.solve(assump)
        exp = brute()
        if got is not True and got is not False:
            continue
        if got != exp:
            bad += 1
            if bad <= 3:
                print("MISMATCH", nv, raw, assump, "got", got, "exp", exp)
            continue
        if got is True:
            # 模型必须合法
            for cl in raw:
                if not any(((lit & 1) == 0) == (s.model[lit >> 1] == 1)
                           for lit in cl):
                    bad += 1
                    print("INVALID MODEL", nv, raw, cl)
                    break

    # 基数编码对拍：exactly(k) 的可满足赋值必须恰好是 popcount==k 的那些
    for trial in range(120):
        n = random.randint(2, 6)
        k = random.randint(0, n)
        for bits in itertools.product([0, 1], repeat=n):
            sv = SAT()
            vs2 = [sv.new_var() for _ in range(n)]
            exactly(sv, [v << 1 for v in vs2], k)
            ass = [((vs2[i] << 1) if b else ((vs2[i] << 1) | 1))
                   for i, b in enumerate(bits)]
            got = sv.solve(ass)
            want = (sum(bits) == k)
            if got is not want:
                bad += 1
                if bad <= 5:
                    print("CARD MISMATCH", n, k, bits, "got", got, "want", want)

    print("bad =", bad)
