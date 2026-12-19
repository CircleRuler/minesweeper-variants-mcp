"""Launch a finite batch of offline shards with bounded, low-priority workers.
Restart with the same arguments to continue; run_full owns locks and resume checks."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers",type=int,default=12)
    p.add_argument("--shards",type=int,default=12)
    p.add_argument("--ledgers",type=Path,required=True)
    p.add_argument("--budget",type=float,default=2)
    p.add_argument("--board-budget",type=float,default=12)
    p.add_argument("--retry",action="store_true")
    p.add_argument("--optimized",action="store_true")
    a=p.parse_args()
    if not 1<=a.workers<=a.shards: p.error("need 1 <= workers <= shards")
    cancel=threading.Event()
    lock=threading.Lock()
    active=set()
    def shard(i):
        argv=[sys.executable,"-B",str(HERE/"run_full.py"),"--shards",str(a.shards),"--shard",str(i),
              "--ledgers",str(a.ledgers.resolve()),"--budget",str(a.budget),"--board-budget",str(a.board_budget)]
        if a.retry: argv.append("--retry")
        if a.optimized: argv.append("--optimized")
        with lock:
            if cancel.is_set(): return None
            proc=subprocess.Popen(argv,creationflags=getattr(subprocess,"BELOW_NORMAL_PRIORITY_CLASS",0))
            active.add(proc)
        try: return proc.wait()
        finally:
            with lock: active.discard(proc)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures={pool.submit(shard,i):i for i in range(a.shards)}
        try:
            for f in as_completed(futures):
                rc=f.result()
                print("shard",futures[f],"exit",rc,flush=True)
                if rc: raise SystemExit(rc)
        finally:
            with lock:
                cancel.set()
                for proc in active:
                    if proc.poll() is None: proc.terminate()

if __name__=="__main__": main()
