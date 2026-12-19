# [X] 完整题库回归（2026-12-17）

- 题库：`game_data/mv1/puzzle/all_puzzles_dedup.txt` 中独立 `[X]` 题目，共 1,200 道。
- 规则：每个 `[X]` 线索统计自身和上下左右各最多两格的十字区域；边界外格不计。
- 结果：1,200/1,200 推到底；5×5、6×6、7×7、8×8 均为 300/300。
- 异常：0 停滞、0 超时、0 错误动作、0 矛盾。
- 配置：每轮求解预算 6 秒，假设上限 64；累计 8,677 次求解，墙钟 58.07 秒。
- 自动测试：`python -B -m unittest discover -s tests -p "test_*.py"`，187 项通过。
- 重跑：`python -B tests/run_xsolve_corpus.py`。
- 实机状态：三次实机尝试均在 MCP 桥接 `sets` 查询时返回 `ERR timeout: main thread pump not running`，包括复用此前 N 实测成功的 `gen1` 配置；失败发生在 X 求解器调用之前，故实机验证未完成。这不影响离线题库与单元测试结果。

## SHA-256

- `solvers/xsolve.py`: `517d7d8df6bac388c53dddf06c479f7d6c4844f4ba862255ef0a97f002fabe15`
- `solvers/play_variant.py`: `0d27b779f040d7e7bad93132bfff85afa3061787448a5205b0659a97bf6ba769`
- `tests/run_xsolve_corpus.py`: `66e351a22a701f71566e6a91da42b386cc6c02225f3b85a4490198645203b042`
- `game_data/mv1/puzzle/all_puzzles_dedup.txt`: `2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5`
