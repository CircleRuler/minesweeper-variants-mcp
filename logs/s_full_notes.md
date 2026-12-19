# 一代独立 [S] 实测（2026-12-20）

逐 ID 对账 1176/1176 solved；5×5：300、6×6：300、7×7：276、8×8：300。仅匹配独立 `[S]` ID，没有二代及复合规则。

每题独立验证编码长度、雷数、端点及单一路径连通性。求解器仅接收揭示后的格子、尺寸和总雷数；回放端逐步核验每个标记或翻开动作，无未知格后才记 solved。成功记录合计 8055 次 solver 调用。

## 证据与来源

- `s_full_attempts.jsonl`：每个完成的尝试实时落盘（包括超时）。1196 条成功尝试含 20 条重复成功，83 条超时；无不安全动作。
- `s_full_final.jsonl`：每个题库 ID 恰一条，含 `puzzle_id`、`outcome`、原题记录哈希、求解器与运行器拼接指纹、原始 journal 行号。
- `s_full_summary.json`：各尺寸、成功 ID 数、所用源版本与语料校验和。
- 旧 8 分片首败记录没有逐个成功 ID，不作为通过依据。新批次单进程串行。第一轮预算 0.8/2 秒，1144/1176 成功；8/20 秒续跑恢复两道后主动停下，对其余 30 题加入短孤立路径边界割，全部通过。原始 journal 中的已完成尝试耗时合计 538.452 秒，不含中断的未完成尝试。
- 第一版 solver SHA256：`b2de2210b402062c4f0294facbc073baab7a56e268a409780e7b261e001f728d`。终版只增加「保持一个短路径分量内所有雷时，边界上至少须增一雷」的必要条件。两个版本的成功行均检查同一题库哈希与相同独立回放/核验逻辑。

## 复核命令（项目根目录）

```powershell
python -B -m unittest discover -s tests -p "test_ssolve*.py" -v
python -B tests/summarize_ssolve_corpus.py --include-source 3a12589c129eb2c0c48d4a35ad6d9c77a5563d6e8b5673cc9eaf221cd48a5c58
```

从头仅验证当前版本可指定不同 journal，例如 `python -B tests/run_ssolve_corpus.py --journal logs/s_fresh_attempts.jsonl`。同路径重跑会跳过同版/同题且已成功的行；异常或超时不会终止余题。
