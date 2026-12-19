"""Audit ID coverage, original counts and completion totals; produce a per-family table."""
import argparse
import csv
from collections import Counter, defaultdict
import json
from pathlib import Path
from survey import HERE, CLUES, LAYOUTS, catalog, select


def summarize(logs, layout_file, output, retries=(), cuts=()):
    data = catalog()
    rows, outcomes = {}, Counter()
    with layout_file.open(encoding="utf8") as fp:
        layouts = {(r["pair"],int(r["size"])):r for r in csv.DictReader(fp)}
    for log in logs:
        for line in log.read_text(encoding="utf8").splitlines():
            r = json.loads(line)
            pair,w = tuple(r["pair"]), r["size"]
            key = pair,w
            if key in rows:
                raise ValueError("duplicate ledger key: " + str(key))
            pid,raw,total = select(data[pair][w])
            if pid != r["id"]:
                raise ValueError("unplanned ID: " + str(key))
            f,s = raw.count("f"), sum(c.islower() and c!="f" for c in raw)
            if not (0<=r["flags"]<=f and 0<=r["reveals"]<=s):
                raise ValueError("action totals out of range: " + pid)
            if r["status"]=="solved" and (r["flags"],r["reveals"])!=(f,s):
                raise ValueError("solved but wrong totals: " + pid)
            rows[key] = r
            outcomes[r["status"]]+=1
    if rows.keys() != {(p,w) for p in data for w in data[p]} or len(layouts) != len(rows):
        raise ValueError("coverage gap: expected 608 independent rows")
    initial_grades = Counter(sum(rows[p,w]["status"]=="solved" for w in data[p]) for p in data)
    def apply_followup(files, needed):
        updates = {}
        for log in files:
            for line in log.read_text(encoding="utf8").splitlines():
                row=json.loads(line)
                pair,w=tuple(row["pair"]),row["size"]
                key=pair,w
                pid,raw,_=select(data[pair][w])
                f,s=raw.count("f"),sum(c.islower() and c!="f" for c in raw)
                if (key not in needed or key in updates or row["id"]!=pid
                        or not (0<=row["flags"]<=f and 0<=row["reveals"]<=s)
                        or (row["status"]=="solved" and (row["flags"],row["reveals"])!=(f,s))):
                    raise ValueError("invalid follow-up: " + pid)
                updates[key]=row
        if files and updates.keys()!=needed:
            raise ValueError("follow-up coverage gap")
        rows.update(updates)
        return updates
    redone=apply_followup(retries,{k for k,r in rows.items() if r["status"]=="timeout"})
    last=apply_followup(cuts,{k for k,r in rows.items() if r["status"]=="timeout" and k[0][0] in ("C","O")})
    by_grade = Counter()
    with output.open("w", encoding="utf-8-sig",newline="") as fp:
        out = csv.writer(fp,lineterminator=chr(10))
        out.writerow(("规则组合","类别","题库题数","5×5结果","6×6结果","7×7结果","8×8结果","抽样解完","验证标雷","验证翻格","核对布局题数","布局不符题数","抽样分组","其中复试尺寸","其中第三轮尺寸"))
        for pair,sizes in sorted(data.items()):
            name = "".join("["+t+"]" for t in pair)
            rr = [rows[pair,w] for w in sorted(sizes)]
            ll = [layouts[name,w] for w in sorted(sizes)]
            if any(int(l["records"])!=len(sizes[w]) for w,l in zip(sorted(sizes),ll)):
                raise ValueError("layout count mismatch: " + name)
            stats = [r["status"] for r in rr]
            n = stats.count("solved")
            if n == 4: grade="四题全过"
            elif any(s not in ("timeout","stalled","solved","unsupported") for s in stats): grade="需核查"
            elif "unsupported" in stats: grade="语义待证"
            elif n: grade="部分解完"
            else: grade="未解完"
            by_grade[grade]+=1
            kind = "布局＋线索" if pair[0] in LAYOUTS and pair[1] in CLUES else ("布局＋布局" if all(p in LAYOUTS for p in pair) else "特殊或复合线索")
            out.writerow((name,kind,sum(map(len,sizes.values())),*stats,n,sum(r["flags"] for r in rr),sum(r["reveals"] for r in rr),
                          sum(int(l["layout_checked"]) for l in ll),sum(int(l["mismatches"]) for l in ll),grade,";".join(str(w) for w in sorted(sizes) if (pair,w) in redone),";".join(str(w) for w in sorted(sizes) if (pair,w) in last)))
    print(json.dumps(dict(first_pass=outcomes,first_pass_family_coverage=initial_grades,retries=Counter(r["status"] for r in redone.values()),cuts=Counter(r["status"] for r in last.values()),outcomes=Counter(r["status"] for r in rows.values()),grades=by_grade,
                          flags=sum(r["flags"] for r in rows.values()), reveals=sum(r["reveals"] for r in rows.values()),
                          layouts_checked=sum(int(l["layout_checked"]) for l in layouts.values()),
                          layout_mismatches=sum(int(l["mismatches"]) for l in layouts.values())),ensure_ascii=False))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("logs",type=Path,nargs="+")
    p.add_argument("--layouts",type=Path,default=HERE/"layout_checks.csv")
    p.add_argument("--output",type=Path,default=HERE/"matrix.csv")
    p.add_argument("--retries",type=Path,nargs="*",default=[])
    p.add_argument("--cuts",type=Path,nargs="*",default=[])
    a=p.parse_args()
    summarize(a.logs,a.layouts,a.output,a.retries,a.cuts)