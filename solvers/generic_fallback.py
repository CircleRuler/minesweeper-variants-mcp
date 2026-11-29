"""通用残局枚举：只依赖「数字线索 + 全局雷数」，不假设任何变体特殊规则。

适用于所有变体（[Q]/[T]/[O]/[D]/... 都能用）。
残局时未知格少，C(n,R) 完全可枚举。
"""
from itertools import combinations


def neighbors8(x, y, w, h):
    out = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                out.append((nx, ny))
    return out


def numeric_clues(grid, w, h):
    """(位置, 未知邻格, 还差几颗雷)。只认网格里显示为数字的线索格。"""
    out = []
    for y in range(h):
        for x in range(w):
            ch = grid[y][x]
            if not (len(ch) == 1 and ch.isdigit()):
                continue
            need = int(ch)
            unk = []
            for (nx, ny) in neighbors8(x, y, w, h):
                v = grid[ny][nx]
                if v == "F":
                    need -= 1
                elif v == "#":
                    unk.append((nx, ny))
            if unk:
                out.append(((x, y), unk, need))
    return out


def generic_enum(grid, w, h, total, cap_unknown=18, cap_combos=3000000):
    """枚举所有满足「数字线索 + 总数」的放雷组合，返回 (必雷, 必安全)。

    不含任何变体特殊规则 —— 通用、保守。
    """
    all_unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    n = len(all_unk)
    if n == 0 or n > cap_unknown:
        return set(), set()
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    R = total - flags
    if R < 0 or R > n:
        return set(), set()

    clues = numeric_clues(grid, w, h)

    valid = []
    combos = 0
    for combo in combinations(all_unk, R):
        combos += 1
        if combos > cap_combos:
            return set(), set()
        added = set(combo)
        ok = True
        for (_, u, need) in clues:
            cnt = 0
            for c in u:
                if c in added:
                    cnt += 1
            if cnt != need:
                ok = False
                break
        if ok:
            valid.append(added)
    if not valid:
        return set(), set()

    always = set(valid[0])
    for v in valid[1:]:
        always &= v
    appeared = set()
    for v in valid:
        appeared |= v
    return always, set(all_unk) - appeared
