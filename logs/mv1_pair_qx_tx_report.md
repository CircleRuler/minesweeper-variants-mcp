# 一代复合规则：无方＋十字、无三连＋十字

第二批由四尺寸抽查改为全库验收：**1,600/1,600 道首次回放解完，63,998 次标雷或翻格逐一核对无误。** 两组均为零错步、零停滞、零超时。旧两组的账本重新审计通过且指纹未变。四组累计 3,200 道、128,556 个核准动作。

|组合|含义|解完|新标雷|新翻安全格|推理轮数|各题耗时之和|
|---|---|---:|---:|---:|---:|---:|
|`[Q][X]`|每个 2×2 至少一雷；线索只数十字臂|800/800|14,000|17,523|6,226|71.128 秒|
|`[T][X]`|横、竖、斜不许三雷连续；线索只数十字臂|800/800|14,000|18,475|5,702|77.846 秒|

两组均为 5×5、6×6、7×7、8×8 各 200 道。十字臂指上下左右各看一格和两格；不含中心和对角。每次推理限 6 秒，可多轮；两组并行，不换题、不加时重试。每轮都要先证明相反判断不成立才能出手，独立裁判核准整批动作后才更新盘面。累计耗时不是单次响应或实机点击耗时。

## 如何判断是真的解完

1. 给解题器的只有公开格子、尺寸、总雷数和规则标签，不给题号或标准答案。裁判另从题库核对每题的真实布局，按 X 规则显示已揭开的线索。
2. 每次标雷或翻格只能作用在未知格上，不能重复、冲突或出错。每题最后必须零未知格。
3. 独立核账再从题库重算每个题号、题目指纹、预期标雷数和翻格数，核对每尺寸题数、预算和每批推理的完成状态。在小棋盘上另外用直接枚举比对模型，模拟游戏输入检查近似标签不会误进正式分支。316 项项目测试通过。

## 启用范围

本地新增精准匹配 `[Q][X]`、`[T][X]` 的 5–8 阶一代方盘。缺少组件、显示异常或推理无结论时不猜。未打开游戏或访问桥接，不等于做了实机通关测试。另对 `[C][E]` 8×8 做了[慢题诊断](../research/mv1_survey/ce_diagnosis.md)：改为先证明一个可走的格子，60 步解完，全部通过另一个验证器的反证。仅为单题研究结果，未启用，也未改动[上一轮抽查账本](../research/mv1_survey/matrix.csv)。

## 证据与复现

[QX 逐题计数](pair_qx_full.jsonl) · [TX 逐题计数](pair_tx_full.jsonl) · [离线裁判](../tests/run_pair_corpus.py) · [独立核账](../tests/audit_pair_journals.py)。不分发盘面或答案。从项目根目录执行；重新回放需自备同版去重题库、可导入 Z3 的 Python 环境，使用尚不存在的输出文件名。

```powershell
python -B tests/audit_pair_journals.py --pair '[Q][X]' --pair '[T][X]' logs/pair_qx_full.jsonl logs/pair_tx_full.jsonl
python -B tests/run_pair_corpus.py --pair '[Q][X]' --budget 6 --jsonl logs/qx_new.jsonl
python -B tests/run_pair_corpus.py --pair '[T][X]' --budget 6 --jsonl logs/tx_new.jsonl
python -B tests/audit_pair_journals.py --pair '[Q][X]' --pair '[T][X]' logs/qx_new.jsonl logs/tx_new.jsonl
python -B -m unittest discover -s tests
```

|文件|本次 SHA-256|
|---|---|
|原始去重题库|`2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5`|
|pair_qx_full.jsonl|`be5609f617b669cb22f08ed8ae5a0f2ba01d51f96d90bbcf13824927bb579604`|
|pair_tx_full.jsonl|`0af045cead5728cb28560c01271e3e0607503f1033ebad9de4197fb36c97c7e6`|

重新回放的墙钟耗时会改变成绩文件的指纹；同一份账本则应保持不变。
