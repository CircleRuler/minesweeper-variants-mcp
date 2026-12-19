"""Publish only reconciled full coverage, and verify prior evidence was not changed."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

def historical():
    pins = (HERE / "prior_evidence.sha256").read_text(encoding="utf8").splitlines()
    if len(pins) != 20: raise ValueError("incomplete baseline")
    for pin in pins:
        h, path = pin.split("  ",1)
        if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=h: raise ValueError("previous evidence changed: "+path)

def render(s):
    if s["partial_mode"] or not s["coverage_complete"] or (s["expected_pairs"],s["attempted"])!=(150,118098):
        raise ValueError("final report requires a complete independent audit")
    stages=s["statuses"]; n=s["solved"]; passed=s["passed_pairs"]
    if s["retested"] != sum(stages["first"].get(k,0) for k in ("stalled","timeout")):
        raise ValueError("not all eligible second attempts have completed")
    first=json.loads((HERE/"first_results"/"summary.json").read_bytes())
    if any(s["input_sha256"].get(k)!=v for k,v in first["input_sha256"].items()):
        raise ValueError("first-run ledger changed after independent reconciliation")
    for cfg in s["stage_configs"].values():
        for rel, pin in cfg["provenance"]["sources"].items():
            if hashlib.sha256((ROOT/rel).read_bytes()).hexdigest()!=pin:
                raise ValueError("runtime source bytes changed: "+rel)
    def tally(d): return "，".join(f"`{k}` {v:,}" for k,v in sorted(d.items()) if v) or "—"
    a=s["actions"]["final"]; moves=a["reveals"]+a["flags"]
    lines=["# 一代复合规则：全库离线验收结果", "",
           f"**剩余 150 组的 118,098 道全部跑完；{passed} 组全库通过，{n:,} 道解完，{s['failed']:,} 道未通过。** 全程由程序建议动作，独立裁判先校验再落子；不能证明就停。未开游戏，不更改游戏入口白名单。", "",
           "|阶段|实际题数|结果|", "|---|---:|---|",
           f"|首考|118,098|{tally(stages['first'])}|",
           f"|只复考首轮超时或卡住的原题|{s['retested']:,}|{tally(stages['retry'])}|",
           f"|按唯一题号取最终成绩|118,098|{tally(stages['final'])}|", "",
           f"最终记录含 {a['flags']:,} 次新标雷、{a['reveals']:,} 次新翻格，共 **{moves:,} 个核对通过的动作**。首考和复考累计有 {s['unsafe_attempts']} 次回放触发不安全动作拦截；这类尝试不判通过。", "",
           f"加上此前已验收的 4 组、3,200 道，全体一代复合规则为 **{passed+4}/154 组全库通过、{n+3200:,}/121,298 道解完**。在这些复合规则中，本地游戏入口仍仅启用此前的 4 组。本轮离线结果不验证屏幕识别、公开线索格式或真实点击。", "",
           "## 逐组与未过项", "",
           "[全部 150 组、分尺寸矩阵](results/matrix.csv) · [独立核账明细](results/summary.json) · [复现实验的规程](RUNBOOK.md)", ""]
    if passed<150:
        lines += ["|未全过的组合|解完 / 实际库存|末次仍未过|","|---|---:|---|"]
        for p in s["pairs"]:
            if not p["passed"]: lines.append("|"+"".join(f"[{t}]" for t in p["pair"])+f"|{p['solved']} / {p['expected']}|"+tally({k:v for k,v in p["statuses"]["final"].items() if k!="solved"})+"|")
    else: lines.append("没有仍未过的题。")
    return "\n".join(lines)+"\n"

if __name__ == "__main__":
    historical()
    summary=json.loads((HERE/"results"/"summary.json").read_bytes())
    (HERE/"REPORT.md").write_text(render(summary),encoding="utf8")
