# MV1 standalone Q / C / V — 2026-12-20

Final serial offline replay, corpus `game_data/mv1/puzzle/all_puzzles_dedup.txt` (SHA-256 `2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5`). The solver only receives visible cells, dimensions and the mine count. Replay checks every returned action against encoded truth, then reveals the new clues. This is not a live-game or hint-assisted run.

| Rule | 5×5 | 6×6 | 7×7 | 8×8 | Solved | Solver calls | Sum of per-puzzle seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| Q | 255 | 300 | 300 | 300 | 1155 | 7667 | 18.316 |
| C | 300 | 300 | 300 | 300 | 1200 | 9064 | 37.172 |
| V | 234 | 300 | 300 | 300 | 1134 | 7863 | 2.961 |

All 3,489 IDs match the deduplicated corpus exactly without omissions or duplicate result rows. No unsafe, invalid, failed or stalled final puzzle. The final `*.portfolio.attempts.jsonl` journals were run from scratch using the same code build; no cached earlier successes were included. `q_2026-12-20.jsonl`, `c_2026-12-20.jsonl`, and `v_2026-12-20.jsonl` are the canonical, one-row-per-ID results. Untagged and `.final.attempts.jsonl` journals are earlier debugging runs.

The bit-mask solver probes the opposite value of each candidate, propagating clue counts, the Q square constraints or C connectivity. Expensive Q/C boards use bounded incremental cardinality proofs; C first checks graph components and adds necessary boundary clauses, then falls back on rooted strictly descending ranks if no move is proved before the first deadline. In particular, `[C]8x8-26-9763` now solves in 5.936 seconds in the final run rather than exhausting a 20-second attempt with the single-backend version.

```powershell
python -B tests/run_qcv_logged.py --tag portfolio C Q V
python -B tests/verify_qcv_logged.py
python -B -m unittest discover -s tests -p test_qcv_proof.py
python -B -m unittest discover -s tests -p test_csolve_corpus.py
python -B -m unittest discover -s tests -p test_play_variant_q_dispatch.py
```

Use a new --tag for an independent replay; rerunning with the same tag reuses verified successes. A new tag writes its own journal but replaces each canonical result file upon completion. The final audit checks canonical records against the portfolio journals. The three targeted test modules passed 3 + 3 + 4 tests.
