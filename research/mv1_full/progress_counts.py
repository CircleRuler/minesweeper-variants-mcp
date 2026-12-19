"""Live approximate telemetry only: count committed lines while shards may be writing."""
from collections import Counter
import json
from pathlib import Path
import sys
def progress(stage):
    files=sorted(stage.glob("*.jsonl")); counts=Counter(); bad=Counter();sizes=Counter()
    for f in files:
        with f.open("rb") as src:
            for line in src:
                if not line.endswith(b"\n"): break
                r=json.loads(line); counts[r["status"]]+=1; sizes[r["size"]]+=1
                if r["status"]!="solved": bad[("".join("["+t+"]" for t in r["pair"]),r["status"])]+=1
    return {"shards":len(files),"count":counts.total(),"statuses":dict(counts),"by_size":dict(sizes),"non_solved":[[*k,v] for k,v in bad.most_common()]}
if __name__=="__main__": print(json.dumps(progress(Path(sys.argv[1]))))
