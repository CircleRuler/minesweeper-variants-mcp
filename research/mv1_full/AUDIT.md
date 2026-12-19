# 离线全库账本审计

本工具只读原始题库及本次账本，不运行解题器，不加载执行器或旧抽查清单。先停写或制作一致的只读快照，再核账；跨文件遍历不是数据库事务。

```powershell
$env:PYTHONPATH="F:/WorkSpace/minesweeper-variants-mcp/tools/python_deps"
python -B research/mv1_full/audit_full.py --ledgers DIR --output OUT
```

输入根目录必须存在。只有 `first/shard-N-I.jsonl`、`retry/shard-N-I.jsonl` 及各阶段的 `config.json` 属于证据；不拼接历史结果。`N` 为总分片数，`I` 从零起。审计不写入或修复账本。输出选独立目录，勿覆盖旧研究成果。

|退出码|严格模式|加 `--partial`|
|---:|---|---|
|0|全库初考每题恰一次，最终每题通过|当前账本合法；**不等于通过**，请看 `passed`|
|1|账本合法，但仍有未跑或已跑未过|不使用该退出码|
|2|输入、证据链或文件操作出错，禁止以本次核账宣称通过|同严格模式，不放松任何已有行的检查|

合法输入发布 `matrix.csv`（中文、UTF-8 BOM，每组一行，各尺寸分开）和 `summary.json`。若返回 2，旧输出不代表本次核账，应以非零退出和报错为准。分别替换两个产物，不要在命令尚未结束时读取。

**读数。** `not_run` 为没有初考记录的题；`failed` 为有初考而最终未通过的题；`solved + failed + not_run = expected`。`coverage_complete` 只表示全都考过，`passed` 才表示全部通过。`statuses.first/retry/final` 保留初考、复考及按题取有效末次的结局；`actions` 三个阶段同义，不把初考与复考动作相加冒充一次回放。严重失败包括 unsafe、不一致、非法动作、账目错误等；禁止复考覆盖它们。超时和停滞不是证明题目无解。

**独立证据链。** 原始文件按字节 SHA-256 固定版本，分母由其目标行计算；每题核对记录 ID、标签顺序、尺寸、总雷数、去行末 CR/LF 的三栏指纹。从原始小写格分别计算新标雷和新翻格的上限；solved 两项必须分别完全相等。每次 step 至少给一个新动作，最后一次失败可以没有动作。棋面和坐标不进入输出。

有记录的阶段必须有规范编码的配置。按源顺序为目标题从零编号，用序号对 N 取模决定归属；每个初考片只能是对应计划的连续前缀，跨片重复、跳题换题均拒绝。复考要求该初考片完整，只可按源顺序重跑 timeout/stalled 的前缀，每题最多一次；复考配置绑定初考配置原始字节的 SHA-256。完整 JSON 后缺最后换行仍属未提交，必须先由对应执行器恢复。

逐行检查阶段的引擎标签、预算、时间和调用计数。`input_sha256` 列出本次读取到的清单和账本原始文件指纹，`stage_configs` 收录已有记录阶段的配置及其中声明的运行时版本、源文件指纹。保留这些值及外部保管的已知可信清单可供后续比对；哈希本身不是签名，核账也不能代替独立裁判对每一步的验证。空阶段不需要伪造配置或结果。

**专用复考（format=2）。** 只允许用于 `retry`，且必须从优化版首考继承全部 16 个冻结来源的指纹以及 Python/Z3 版本；配置引用首考清单本身的原始 SHA-256。新增专用入口及三个后端共四项，合计正好 20 项。审计还从当前仓库逐文件重算实际字节 SHA-256，与已验证的阶段清单比对；缺文件或哈希不符即退出 2。`verified_source_sha256` 记录独立重算值。复查归档需准备该次运行的冻结源与原生库。首考和原复考（format=1）不能插入新版来源或标签。

|复考范围|format=2 认可的引擎标签|
|---|---|
|CD、CQ、CT、OQ、OT 五组双布局|`special_retry_native.replay_special`|
|LM、MN、MX、NX、UW 五个其余特例|`full_special.replay_special`|
|非特例、第一规则为 C/O/S|`global_retry.Engine`|
|非特例、第一规则为 A/B/D/D′/H/Q/T/T′|`local_retry_z3.Engine`|

复考仍只登记一次。格式升级不会给已通过题、unsafe 或其他严重失败开额外的尝试机会，也不把超时或停滞的初考历史改写成通过。

```powershell
python -B -m unittest discover -s research/mv1_full -p test_audit_full.py -v
```
