# [S] 同预算独立复核（2026-12-20）

**结论：无需改求解器。** 原 runner 从空 journal 分别回放难例和全库，两个批次独立；不借用任何历史成功记录。全 1176 题均在首档通过，没有触发重试。

|批次|0.8 s：成功 / 超时|0.8 s 尝试时间和|2 s：成功 / 超时|2 s 尝试时间和|最终通过|
|---|---:|---:|---:|---:|---:|
|原始旧指纹全库|1133 / 43|320.299 s|11 / 32|80.094 s|1144 / 1176|
|其中重试仍未解的 32 题|0 / 32|26.606 s|0 / 32|65.014 s|0 / 32|
|当前指纹，独立重跑这 32 题|32 / 0|20.998 s|0 / 0（未触发）|0 s|32 / 32|
|当前指纹，另开全库|1176 / 0|273.559 s|0 / 0（未触发）|0 s|1176 / 1176|

0.8 / 2 s 都是每次求解调用的预算，不是整题时限。首档超时才从起盘重放整题，重试使用 2 s 调用预算。尝试时间为逐次回放的 journal 秒数字段求和；按 runner 的 elapsed（含 journal 写盘，不含载入题库）两次分别为 21.6 s、293.0 s。均为本机观测，非独占系统资源，不解释为跨机器速度倍率。

旧 32 题均为 8×8；`historical_32.json` 列出原始行号和题文指纹，按旧版拼接指纹及最后 2 s timeout 选取，不纳入后续更高预算续跑。难例独立跑 326 次 solver 调用、832 次标雷 / 1159 次翻开；全库 8055 次调用、20520 次标雷 / 28333 次翻开。动作数按每张成功盘最初隐藏的真雷/非雷格数计算：原 runner 只接受指向未知格且与真值一致的动作，全部未知格消除才算成功。两份 journal 无 timeout、unsafe、invalid-actions 或 error；无需第二档。所有测试仅离线，不驱动游戏。

## 复核与复跑

从项目根目录执行；审计不改写文件。
```powershell
python -B tests/audit_ssolve_perf.py baseline32
python -B tests/audit_ssolve_perf.py full1176
python -B -m unittest discover -s tests -p "test_ssolve*.py" -v
```
两个独立重跑例子（先确认要写入的文件不存在，原 runner 会跳过同版已成功的行）：
```powershell
$ids = ((Get-Content -Raw logs/perf_s/historical_32.json | ConvertFrom-Json).puzzle_id) -join ","
python -B tests/run_ssolve_corpus.py --ids $ids --budget 0.8 --retry-budget 2 --journal logs/perf_s/replay32_NEW.jsonl
python -B tests/run_ssolve_corpus.py --budget 0.8 --retry-budget 2 --journal logs/perf_s/replay1176_NEW.jsonl
```

Python 3.15.0 / Z3 5.5.0；11 项 S 模型与回放测试通过，含故意注错用例（见 `unit.log`）。旧 runner、solver 和历史 journal 都未变动。两次新跑的源指纹均为 `c0fa7e3d9b9f8011be58bed2cbd9dd43ef9ff6614c16414ec458106fc46b928f`；逐档统计和文件 SHA-256 见 `baseline32.summary.json` / `full1176.summary.json`。
