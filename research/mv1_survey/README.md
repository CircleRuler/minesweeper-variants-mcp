# 一代剩余 152 种复合规则：离线抽查报告

**119,698 道题全部清点；抽了 608 道实际从头做，解完 607 道。** 原先已通过全库验收的 `[D][X]`、`[Q][T]` 不在这个分母里。每种恰好抽 4 道（5×5、6×6、7×7、8×8 各 1 道），不是每种只抽容易的小盘。结果只供选下一批全量验收对象，不更改游戏支持名单。

## 哪些规则能拼起来？

|结构|组合数|本地题数|说明|
|---|---:|---:|---|
|常规布局＋线索|142|111,730|把“雷怎样摆”和“每个数字怎样读”放到同一块棋盘判断。|
|两条布局规则|5|4,000|例如 `[C][D]` 要求雷既须连通、又要符合多米诺形状。|
|两条线索规则|4|3,200|两条规则合成一个显示数，不是每条规则都各有一个数字。|
|特殊组合 `[U][W]`|1|768|雷不能上下左右相接，但允许对角相接；线索描述周围连续雷段的长度。|

独立的布局检查，不等于解题：前两类合计 **115,730** 道，核对其答案是否符合布局规则，0 不符。另查 768 道 `[U][W]`，0 道出现上下左右相接的雷，768 道全部出现对角相接的雷。这能排除“连对角也不能接触”的错误解释。四个复合线索组没有独立布局条件。

## 解题才是真正的抽查

固定抽题：对每组每尺寸的题号取 SHA-256 字典序最小的一题；不看盘面，不按难易或成败换题。模拟玩家只知道规则、尺寸、总雷数、已经露出的格子和线索。举例：遇到“报数比实际多一或少一”的格子，不向解题器透露到底多报了还是少报了。题库与隐藏符号只供裁判渲染公开信息和核对动作。若不能证明某格一定有雷或一定安全，就不动它。

|阶段|本次做题数|本次解完|本次超时|
|---|---:|---:|---:|
|首次，所有固定样本|608|567|41|
|复试原超时题，不换题号|41|15|26|
|对仍超时的连通题换等价判定方法|26|25|1|

最后按同一题号只统计一次：**151 种四种尺寸都解完，1 种解完 3/4；共 607/608**。9,621 次新标雷、14,552 次新翻格，合计 **24,173 个动作**与答案相符。所有尝试未发现错误动作。超时的 `[C][E]` 8×8 在最后一次尝试中第一步用完 10 秒，没有猜格，也没有把它算作解完。不能据此断定这题无解或整组不可用。

首次常规组每步/每题上限 1.5/8 秒，特殊组 5/30 秒；第二次常规组 5/15 秒，特殊组改连通判定、10/60 秒。第三次改用对公开候选棋盘逐个排除不连通区域的判定，10/60 秒。普通版与换判定版都必须证明相反判断不可能才落子。时限是实际机器上的墙钟时间，换机器或并行负载不同，超时数可能变。

## 下一步

建议先验 `[Q][X]` 和 `[T][X]`。两组各 800 道，小样首轮均为 4/4；X 的十字读数、Q 与 T 的布局都已在上一轮的两组全库验收中用过，变量最少。每组都应完整逐步核验并独立核账后再考虑开放。`[C][E]` 的大盘另作性能样例，不靠放宽正确性标准来增加通过数。未打开游戏、未验证屏幕或实际点击行为、未动二代。

## 证据和复核

- [逐组最终清单](matrix.csv)（CSV，可用表格软件打开）及[首次清单](first_pass.csv)；`solved` 是所有未知格均正确处理，`timeout` 是达到本次上限。复试尺寸列指出哪些成绩不是首次通过。
- [布局核对](layout_checks.csv) 的计数只含常规布局与布局对；U 的独立核对见[特殊组说明与证据](special_notes.md)。
- `sample_1…4` 的逐题记录覆盖 142 种常规组；`special_results` 覆盖其余 10 种。首考不覆盖写回。`retry_1…4`、`special_retry` 和 `cuts_2/3` 只记录有必要复试的题号。不分发游戏题库、盘面或逐格答案。
- 输入题库 SHA-256：`2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5`；Python 3.15.0，Z3 5.5.0。研究测试 20 项、既有项目测试 311 项均通过。

项目根目录下，在已配置本地题库且 Python 能导入 Z3 的环境中：

```powershell
python -B -m unittest discover -s research/mv1_survey
python -B -m unittest discover -s tests
# 例：独占创建新的成绩文件；完全重跑需分四批，布局依次为 A/H/S、B/O、C/D'/Q、D/T/T'。
python -B research/mv1_survey/survey.py --layouts A H S --output fresh_1.jsonl
python -B research/mv1_survey/retry.py fresh_1.jsonl fresh_retry_1.jsonl
# 不重新解题，只核对这次 608 道的固定 ID、标雷和翻格数，并生成清单：
python -B research/mv1_survey/summarize.py research/mv1_survey/sample_1.jsonl research/mv1_survey/sample_2.jsonl research/mv1_survey/sample_3.jsonl research/mv1_survey/sample_4.jsonl research/mv1_survey/special_results.jsonl --retries research/mv1_survey/retry_1.jsonl research/mv1_survey/retry_2.jsonl research/mv1_survey/retry_3.jsonl research/mv1_survey/retry_4.jsonl research/mv1_survey/special_retry.jsonl --cuts research/mv1_survey/cuts_2.jsonl research/mv1_survey/cuts_3.jsonl --output fresh_matrix.csv
```
