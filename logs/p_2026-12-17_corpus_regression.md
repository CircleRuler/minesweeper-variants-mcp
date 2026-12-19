# [P] 全量题库回归（2026-12-17）

- 来源：`game_data/mv1/puzzle/all_puzzles_dedup.txt` 中有 1,101 个独立且唯一的 `[P]` ID。
- 尺寸：5×5 257 题，6×6 300 题，7×7 260 题，8×8 284 题。
- 规则：线索统计周围八格沿环排列后的连续雷组数，首尾相接；全雷环计一组，盘外格视为安全并打断雷段。
- 结果：1,101/1,101 推到底；0 停滞、0 超时、0 错误动作、0 矛盾。
- 配置：每次求解预算 6 秒，假设上限 64；累计 5,024 次求解，墙钟 26.94 秒。
- 自动测试：`python -B -m unittest discover -s tests -p "test_*.py"`，201 项通过。
- 重跑：`python -B tests/run_psolve_corpus.py`。

## SHA-256

- `solvers/psolve.py`: `f43f06c969ee95a327434650ca6c90fb94a74c12511d08696f275e030da666bd`
- `solvers/play_variant.py`: `2a835f1d40c020fab2fa75713c8772d7ab90e0aca0bbd83da23fd390b332e203`
- `tests/run_psolve_corpus.py`: `69d50c1e4b7ac8b33d2eab07e497328278e15adcbdde80081b9a6c479bec0dfa`
- `game_data/mv1/puzzle/all_puzzles_dedup.txt`: `2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5`
