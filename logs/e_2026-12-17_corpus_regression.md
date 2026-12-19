# [E] 全量题库回归（2026-12-17）

- 来源：`game_data/mv1/puzzle/all_puzzles_dedup.txt` 中有 1,100 个唯一的独立 `[E]` ID。
- 尺寸：5×5 231 题，6×6 300 题，7×7 269 题，8×8 300 题。
- 规则：洞穴格自身计 1；向上、下、左、右分别累计连续安全格，遇到首个雷或边界停止。
- 结果：1,100/1,100 推到底；0 停滞、0 超时、0 错误动作、0 矛盾。
- 配置：每次求解预算 6 秒，假设上限 64；累计 8,314 次求解，墙钟 128.53 秒。
- 自动测试：`python -B -m unittest discover -s tests -p 'test_*.py'`，220 项通过。
- 重跑：`python -B tests/run_esolve_corpus.py`。按用户要求未启动游戏做实机检验。

## SHA-256

- `solvers/esolve.py`: `ddfd2f708d27b7aeaac61bdd9b6c23d8e3576eb1d805e10c11921c7e360a6213`
- `solvers/play_variant.py`: `933c462d0e0d0daa6d3c4a8da84608faae2fa203d5144eda4fe68abd64eeeaaf`
- `tests/run_esolve_corpus.py`: `fe126d2d9d457235e14715d0b0094c74873d7f45939c9418e435dbded843f3df`
- `tests/test_esolve.py`: `69b548616fa9eb6d6b49b2cb8a77511af6360a03ffd07172d002f7aacb47e484`
- `tests/test_esolve_corpus.py`: `5702e02e3c700f4e58147eb2d8254fb142f2bfa2f1a0f34a1cc112676264ed0b`
- `tests/test_play_variant_e_dispatch.py`: `23ccb67dd5b4de0b7afcf2c731d972564d5c356aa8c2d95a0f7e359f66c7628c`
- `game_data/mv1/puzzle/all_puzzles_dedup.txt`: `2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5`
