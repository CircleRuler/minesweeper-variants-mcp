# 14种扫雷变体 MCP 服务器（1 代 + 2 代通用）

让 AI **不靠截图识别、不靠模拟鼠标点击**，直接通过结构化工具玩《14种扫雷变体》。
**1 代和 2 代都支持**，同一套代码自动适配。

---

## 原理

游戏是 **Godot 3.4.5 Mono（C#）** 导出，逻辑在未加密、未混淆的托管程序集里。
桥接以 C# 程序集形式注入游戏进程，用反射直接读写游戏对象。

```
AI (MCP client)
   │ stdio
   ▼
mcp_server.py  ── TCP 127.0.0.1:18765 ──▶  AIBridge.dll（游戏进程内）
                                              │ 反射调用
                                              ▼
                                        PuzzleGrid / MinesweeperSolver
```

## 两代的差异（已自动适配）

| | 1 代 | 2 代 |
| --- | --- | --- |
| 主程序集 | `Minesweeper Variants.dll` | `Minesweeper Variants 2.dll` |
| `PuzzleGrid.State` 类型 | `char[,]` | `string[,]` |
| 线索编码 | `'O'` + `GetClueNumber()` 算出 | 直接存 `"V2"`、`"2X13"` 等 |
| `Solver.Click` 签名 | `(state, x, y, flag, question)` | `(rawProblem, state, x, y, flag, question)` |
| `GetInitialState` | 无参 | `(problem, bool)` |
| 集合键名 | `[V]5x5` | `[V]5x5`（相同） |

桥接通过**参数名匹配**和**类型探测**自动处理这些差异，不需要分开维护两套。


### 二代基础变体清单

二代变体名和一代完全不同，是「2 + 单字母」形式，外加 `[V]`，共 **18 个**：

```
[V] [2A] [2B] [2C] [2D] [2E] [2F] [2G] [2H] [2I]
[2L] [2M] [2P] [2S] [2T] [2U] [2X] [2Z]
```

**不算**基础变体的（别混进去）：

| 类型 | 例子 |
| --- | --- |
| 特殊符号变体 | `[2#]` `[&]` `[+]` `[2E^]` |
| 带撇号变体 | `[2B']` `[2D']` `[2E']` `[2G']` `[2L']` `[2S']` `[2X']` |
| 组合变体 | `[2E][2#]` `[2L][2A]` 等（集合名多个方括号） |

**部分变体是非正方形盘面**（集合键仍叫 `NxN`，但 puzzle id 是 `Nx2N`）：

| 变体 | 5x5 组 | 6x6 组 | 7x7 组 | 8x8 组 |
| --- | --- | --- | --- | --- |
| `[2E]` `[2L]` `[2U]` | 5×10 | 6×12 | 7×14 | 8×16 |
| `[2I]` | 5×8 | 6×9 | 7×10 | 8×11 |

统计存档时正则别写死 `NxN`，要写成 `Nx\d+`，否则会误判「一关没记」。

**`[2E]` 加密变体**的盘面 = 左半主棋盘 + 右半猜测副棋盘（GuessBoard）。
主棋盘上的 `f`/`F` 才是雷（数量=总雷数）；副棋盘上的 `f` 是线索标记，不是雷。

## 安装与构建

工具会把 AIBridge 注入游戏主程序集；此项目针对每一代各构建一个程序集。请先从各代原版 PCK 解包出 `game_data/mv1/`、`game_data/mv2/`，其中要有 `.mono/assemblies/Release/` 下的原版游戏 DLL 和 Mono 参考程序集。无需恢复 NuGet 包：Cecil 使用工作区本地的 `game_data/tools/Mono.Cecil.dll`。

```bash
# 编译 C# 桥接（默认引用一代 Mono 程序集；也可显式选 2）
python tools/build_bridge.py
python tools/build_bridge.py --generation 2

# 自动构建 Release 注入器，再生成两代注入产物和来源 SHA256 清单
python mcp/build_both.py
```

独立副本是测试和日常使用的推荐方式。它会复制整个游戏目录，包括 `data_Minesweeper Variants/Mono` 运行时；预检成功后安装 PCK 和桥接 DLL，不会改源游戏文件。输出目录必须为空：

```bash
python mcp/install.py --game-dir "C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants" --out-dir "game_data\test_deploy\gen1"
python mcp/install.py --game-dir "C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2" --out-dir "game_data\test_deploy\gen2"
```

`install.py` 的默认参数是读取一代 Steam 目录、输出 `game_data/deploy/`。该路径与启动器默认搜索路径一致。安装暂存目录用普通 `mkdir` 创建并继承目标父目录权限，避免 Python 3.15 在 Windows 上的 owner-only 临时目录权限妨碍不同账户运行副本。

如需更新已经存在的游戏目录，可以对游戏副本运行 `patch_game.py`。安装工具会自动判断游戏代数，并使用匹配的 `injected_gen1.dll` 或 `injected_gen2.dll`：

```bash
python mcp/patch_game.py "game_data\test_deploy\gen1"
python mcp/patch_game.py "game_data\test_deploy\gen2"
```

`patch_game.py` 会先检查 PCK 头、目录边界、PCK 文件的 MD5、目标程序集、注入产物清单和 DLL 内容，再生成并重新读取校验新的 PCK。所有预检在目标 PCK 和桥接 DLL 替换前完成；它在目标目录先暂存新文件，替换 PCK 失败时会恢复原桥接 DLL。

每个注入产物旁有 `.json` 来源清单，包含代数、目标文件、原始主程序集 SHA256、产物 SHA256。构建时必须从解包出的原版程序集开始；如果输入 DLL 已有 `AIBridgePump` 注入标记，构建会停止，防止重复注入。注入 IL 会在运行时以 exe 所在目录为基准查找 `AIBridge.dll`，不依赖工作区绝对路径。

为 PCK 创建的备份需与当前注入器的原版来源哈希一致。已有正确备份会保留；已有但不匹配的旧文件不会被覆盖，也不会被当作原版。若目标已经是旧注入包且没有可验证的原版备份，安装会停止并保留目标文件原样。若现有备份目录里已有一个错误的 `MineVar.pck`，从原版 PCK 安装时会在 `MineVar.original.pck` 另存已验证的原版内容。

单元测试不启动游戏；实机回归会启动工作区的两代独立副本：

```bash
# 单元测试
python -B -m unittest discover -s tests -v

# 实机回归：先安装 game_data/test_deploy/gen1、gen2 副本
python -B tests/run_live_regressions.py
```

2026-12-15，两代副本均通过实机 MCP 回归。实机脚本把 `APPDATA` 重定向到 `game_data/test_profile/gen1`、`gen2`，隔离测试存档。无需修改游戏项目名；保留 `project.binary` 的 `application/config/name`，改名可能造成程序集加载失败。

## 求解器范围和验证记录

MCP 能读写一代和二代游戏；独立逻辑求解器仍以一代纯单规则关卡为主，未建模的复合规则会保守停推，二代批量演示主要调用游戏内 hint。注意规则 ID 与线索字符不同：`[S]` 是蛇形雷路径；棋盘字符 `S` 是 `[P]` 环形分组线索，`R` 是 `[W']` 最长环段线索，`T` 是 `[W]` 数墙线索。`play_variant.py` 将这几类入口分别派发。

2026-12-20：一代独立规则的去重题库已全量覆盖，25 类共 24,993/24,993 题通过。此次补跑 12 类 11,465 题，另 13 类 13,528 题沿用已完成的历史回归；这是离线纯推理结果，不是实机或提示通关。各规则、尺寸、重试与可复核命令见[一代独立规则验收报告](logs/mv1_standalone_final.md)。二代和一代复合规则未纳入。

`bsolve.py` 实现纯 `[B]` 行列均衡：每行恰有“总雷数 / 行数”颗雷，每列恰有“总雷数 / 列数”颗雷，数字仍计普通八邻域。使用 SAT 反证每个确定动作，超时不作推断；`play_variant.py` 仅对纯 `[B]` 自动启用，含其他规则的 B 复合题会保守停止。离线完整题库回归命令为 `python -B tests/run_bsolve_corpus.py`。2026-12-16 完整离线回归覆盖全部 1,200 道纯 `[B]`：1,200/1,200 推到底，四种尺寸均为 300/300，0 停滞、0 超时、0 误判；每轮预算 6 秒，累计 7,393 次求解，墙钟 129.76 秒。83 项自动测试通过。结果与源码哈希见 `logs/b_2026-12-16_corpus_regression.md` 和对应清单。

`msolve.py` 实现纯 `[M][@c]`：每个邻雷按所在格的棋盘颜色贡献 1 或 2，权重为 `1+(x+y)%2`；全局雷数仍按实际颗数计。SAT 同时施加加权八邻线索、已知旗子和总雷数约束，对每个动作作反证。`play_variant.py` 仅对明确带 `[@c]` 的纯 M 自动启用，其余 M 组合保守停止。桥接对大于 9 的可见数字使用 `?` 与 `clue x,y=10` 详情保留完整值，纯 M 入口会读取此详情。复跑命令为 `python -B tests/run_msolve_corpus.py`。2026-12-16 最终版对现有题库全部 1,130 道纯 `[M][@c]` 做离线逐步核验：1,130/1,130 推到底，5×5 为 242/242、6×6 为 300/300、7×7 为 288/288、8×8 为 300/300；0 停滞、0 超时、0 误判。每轮预算 6 秒，累计 9,764 次求解，用时 61.21 秒。采用局部加权 CNF 和全局平衡 totalizer，118 项自动测试通过。四种尺寸各一局实机纯推理均完美通关，实测保留了 10、11 的可见线索；两代隔离 MCP 实机回归也通过。完整记录见 `logs/m_2026-12-16_corpus_regression.md`。

`xsolve.py` 实现纯 `[X]`：线索统计中心格以及上下左右各最多两格的十字区域中的雷数。`play_variant.py` 仅对独立 `[X]` 自动启用，`[X']` 与含其他规则的组合题会保守停止。完整题库逐步回归命令为 `python -B tests/run_xsolve_corpus.py`。2026-12-17 覆盖全部 1,200 题，四种尺寸均为 300/300；0 停滞、0 超时、0 错误动作。6 秒单次预算下共 8,677 次求解，用时 58.07 秒。完整记录见 `logs/x_2026-12-17_corpus_regression.md`。

`psolve.py` 实现纯 `[P]`：每条线索统计其周围八格按环排列后的连续雷段数，首尾相接；全雷环按一组计算，盘外格视为安全并打断雷段。求解器把每条线索的合法局部环模式与实际总雷数、旗子一起交给 SAT，并通过反设证明确定格。`play_variant.py` 仅对独立 `[P]` 自动启用，含其他规则的组合题会保守停止。当前源库有 1,101 道纯 `[P]`（5×5 为 257、6×6 为 300、7×7 为 260、8×8 为 284）；2026-12-17 全量逐步回归 1,101/1,101 推到底，0 停滞、0 超时、0 错误动作，6 秒单次预算下共 5,024 次求解，用时 26.94 秒。重跑命令为 `python -B tests/run_psolve_corpus.py`，完整记录见 `logs/p_2026-12-17_corpus_regression.md`。

`esolve.py` 实现纯 `[E]` 山洞线索：数字把自身计 1，再沿四个正交方向累计直到首个雷或边界的连续安全格。SAT 对每条射线的安全前缀做合取编码，再约束前缀总数与线索值；全局雷数和已知旗子同时纳入。`play_variant.py` 仅对独立 `[E]` 自动启用，`[E']` 和含其他规则的复合题会保守停止。当前源库有 1,100 道纯 `[E]`（5×5 为 231、6×6 为 300、7×7 为 269、8×8 为 300）；2026-12-17 全量逐步回归 1,100/1,100 推到底，0 停滞、0 超时、0 错误动作，6 秒单次预算下共 8,314 次求解，用时 128.53 秒。重跑命令为 `python -B tests/run_esolve_corpus.py`，完整记录见 `logs/e_2026-12-17_corpus_regression.md`。

`nsolve.py` 实现纯 `[N][@c]` 显式负雷线索：八邻域白格雷贡献 +1、黑格雷贡献 −1，数字显示这两类雷数差的绝对值。SAT 同时约束两种符号方向、旗子及实际总雷数，并通过反设不可满足证明每个动作。入口只接受纯 `[N][@c]`，N 复合题会保守停止。复跑完整题库可用 `python -B tests/run_nsolve_corpus.py`。2026-12-17 完整逐步回归覆盖 1,189 道：1,189/1,189 推到底，5×5 为 289/289，其余三种尺寸各 300/300，0 停滞、0 超时、0 误判；7,680 次求解，用时 45.75 秒。四种尺寸各一局实机均完美通关，记录见 `logs/n_2026-12-17_corpus_regression.md`。

`lsolve.py` 实现纯 `[L]`：每个可见数字与八邻域实际雷数相差 1，数字 1 允许实际邻雷数为 0 或 2；数字 0 对应 1 颗邻雷。求解器根据可见数字统一约束实际邻雷数为 `显示值+1` 或 `显示值-1`，同时计入旗子和实际总雷数，并用 SAT 反证每个动作。`play_variant.py` 只对纯 `[L]` 自动启用，含 L 的复合题保守停止。2026-12-16 完整离线逐步回归覆盖现有题库全部 1,179 道纯 `[L]`：1,179/1,179 推到底，5×5 为 279/279，6×6、7×7、8×8 各 300/300；0 停滞、0 超时、0 错误动作、0 矛盾。每轮预算 6 秒，累计 7,328 次求解，用时 35.70 秒。当前源库确有 1,179 个唯一 ID，没有去重前文件，不能推断比 1,200 少的 21 题的原因。离线复跑命令为 `python -B tests/run_lsolve_corpus.py`，完整记录见 `logs/l_2026-12-16_corpus_regression.md`。152 项自动测试全部通过。四种尺寸各一局 L 实机纯推理均完美通关，均为 `IsFinished=True`、`Imperfect=False`，只读取玩家可见棋盘且未调用 hint；实机记录见 `logs/l_2026-12-16_live_smoke.json`。

普通 `[T]` 的历史记录为 `scratch/_t_240.log` 抽样 240/240 完成，以及 1,200 题批次日志推进到 650；尚无完整题库结果。`[O]` 后续已优化为增量 SAT 连通割和分阶段备用编码。2026-12-18 全量回归覆盖 1,200 题并全部通关，0 停滞、0 超时、0 误判；见 `logs/o_2026-12-18_120_current.log` 与 `logs/o_2026-12-18_remaining1080_current.summary.json`。停滞只代表预算内未推出可证明动作，不代表已证明没有逻辑步。

2026-12-15 已修复 SAT 增量追加约束、O 无已知安全根和固定旗校验问题；逐成员连通割减少了无效模型枚举，并为 6×6、7×7 加入有界距离编码备用路径。3×2 的 3,349 个部分盘面推断与完整枚举一致；SAT 增量随机对拍 2,160 次无差异。当前版本基线 120/120 全部通关，用时 159.3 秒；全量 1,200 盘中 1,174 通关、25 停滞、1 超时、0 误判。剩余 1,080 盘的明细、汇总和哈希清单见 `logs/o_2026-12-15_remaining1080_hybrid.jsonl`、`logs/o_2026-12-15_remaining1080_hybrid.summary.json`、`logs/o_2026-12-15_remaining1080_hybrid.manifest.json`。46 项自动测试通过；两代实机 MCP 回归仍通过，详见 `logs/2026-12-15-fixes.md`。早期求解器批测和隔离复测日志仅作历史记录。

2026-12-16 加入仅用于 8×8 的模型引导动态分隔割后，重新验证当前代码覆盖全部 1,200 盘：基线 120/120 通关（151.2 秒），剩余 1,080 盘为 1,077 通关、3 停滞、0 超时、0 误判或运行错误；合计 1,197/1,200 通关。分尺寸合计为 5×5 300/300、6×6 299/300、7×7 298/300、8×8 300/300。剩余批次墙钟 668.8 秒，单盘总预算 200 秒。三盘停滞为 `[O]6x6-14-8228`、`[O]7x7-20-7979`、`[O]7x7-20-8784`。逐盘记录、汇总和源文件哈希见 `logs/o_2026-12-16_remaining1080_dynamic.jsonl`、`logs/o_2026-12-16_remaining1080_dynamic.summary.json`、`logs/o_2026-12-16_remaining1080_dynamic.manifest.json`；基线记录为 `logs/o_2026-12-16_120_dynamic_regression.log`。两批 ID 无重叠并覆盖题库全部 1,200 个唯一 ID，清单中的五个源文件哈希均匹配。相较上一轮 25 盘停滞，本轮解决了 22 盘，剩余 3 盘均为 6×6/7×7；49 项自动测试通过。停滞表示本次预算内没有推出确定动作，不证明盘面没有逻辑步。

随后将 6×6/7×7 的模型引导分隔割改为分阶段启用：先运行旧 CEGAR；没有动作时以独立 SAT 状态运行动态割；仍无动作才使用剩余预算跑距离编码。该调整修复了 `[O]7x7-20-12859` 在动态割直接启用时的回退，并保留此前 3 个难例的通关。最终复测覆盖全部 1,200 盘：120 盘基线 120/120（143.8 秒），剩余 1,080 盘 1,080/1,080（609.3 秒），合计 1,200/1,200 通关、0 停滞、0 超时、0 误判；四种尺寸均为 300/300。50 项自动测试通过。明细、汇总和哈希清单见 `logs/o_2026-12-16_remaining1080_staged_6_7_8.jsonl`、`logs/o_2026-12-16_remaining1080_staged_6_7_8.summary.json`、`logs/o_2026-12-16_remaining1080_staged_6_7_8.manifest.json`，基线见 `logs/o_2026-12-16_120_staged_6_7_8.log`。

`examples/play_q12.py`、`examples/play_c12.py` 是不使用提示工具的 MCP 对局脚本。Q 的 12/12 完美通关记录来自整理笔记；脚本检查棋盘通关和本局 `imperfect`，但 `perfect_in_save` 当前只报告、未断言。全变体 unlock 脚本使用游戏内 hint 与 autofinish，主要用于验证工具/游戏控制链，不用于评估专用 solver 覆盖率。

## 运行

```bash
python mcp/launcher.py                        # 自动找 deploy/ 或环境变量 AIBRIDGE_GAME_DIR
python mcp/launcher.py "路径/到/游戏目录"      # 指定目录
```

启动器会启动游戏并自动点掉启动时可能出现的原生告警框（它会阻塞主循环）。

## 接入 MCP

```json
{
  "mcpServers": {
    "minesweeper-variants": {
      "command": "python",
      "args": ["<workspace>\\mcp\\mcp_server.py"]
    }
  }
}
```

## 工具

| 工具 | 说明 |
| --- | --- |
| `game_status` | 桥接状态、当前场景、代数（1/2） |
| `list_level_sets` | 列出可玩关卡集 |
| `start_level` | 开始关卡，如 `[V]5x5`、`[Q]7x7`、`[2X]5x5` |
| `get_board` | 读棋盘（玩家视角，含线索）。`finished=true` 表示已通关 |
| `reveal_cell` | 翻开格子。`result`：`ok` / `boom` 踩雷 / `invalid` 不能翻 / `error` |
| `flag_cell` | 插旗。`result`：`ok` / `not_a_mine` 一代明确非雷错误 / `invalid` 游戏拒绝 / `error` |
| `reset_level` | 隐藏消息框后调用游戏原生 `Player.Restart()` 重来 |
| `get_hint` | ⚠️ 提示功能（全部）：一次给出所有可推格，正常游玩请勿使用 |
| `get_hint1` | ⚠️ 提示功能（单步）：只给一步，相当于按一次提示按钮 |
| `autofinish` | 自动翻开剩余格（**游戏内建功能**，等同按空格键，不是作弊） |
| `imperfect_status` | 查完美通关状态：`imperfect`（本局有无失误）+ `perfect_in_save`（存档记录） |
| `list_rules` | 当前关卡规则 |

### 工具行为约定

- **坐标越界**会直接返回 `error`，不会被误报成翻格成功。
- **翻已翻开/已插旗的格**返回 `result=invalid`，盘面不变。
- **插旗校验**：一代明确报告 `You flagged a non-bomb!` 时返回
  `result=not_a_mine`，旗子不会插上，并记录本局非完美。二代的
  `You cannot click here` 是通用拒绝消息，返回 `result=invalid`，不能由此判断该格是否为雷。
- **结算**：棋盘包含 `round_id`；盘面完成后自动请求桥接结算，只有桥接确认才缓存成功。
  MCP 按 `round_id` 缓存，桥接按当前局状态保证 `Win()` 幂等，所以重启 MCP 也不会重复结算。
  结算失败会返回错误，不会被记作成功。
- **重开**：`reset_level` 先隐藏消息框，再调用原生 `Player.Restart()`，沿用游戏自身的
  重开、存档与 FragileStar 语义；重开后会得到新 `round_id`。

### 坐标约定

对外统一 **`x` = 列，`y` = 行**，`(0,0)` 是左上角，与 `grid[y][x]` 一一对应。

> 游戏内部的 `State` 是 `[行, 列]`（`Solver.Click` 的第一个下标是行）。
> 桥接在读盘面和点格子时都做了转换，所以调用方不需要关心这件事。
> 早期版本漏了这层转换，导致 `reveal_cell(x,y)` 实际点到镜像位置 —— 已修。

### 棋盘字符

| 字符 | 含义 |
| --- | --- |
| `#` | 未翻开 |
| `_` | 已翻开无线索 |
| `F` | 已插旗 |
| `Q` | 问号（预先翻开的固定格，不可点击） |
| `数字` | 线索 |
| `?` | 带规则前缀的线索，完整内容见 `clues` 字段（如 `{"1,0": "V2"}`） |
| `T`/`S`/`R` | 特殊环形线索格：分别对应 `[W]` / `[P]` / `[W']`，详细值在 `clues` 字段 |

`clues` 是 `{"x,y": 值}`，键与 `grid[y][x]` 对应。

**`[W]` 数墙（一格多数字）**：线索是「周围八格里每组连续雷的长度」列表，
所以一个格子里可能出现好几个数字：

| `clues` 值 | 屏幕上显示 | 含义 |
| --- | --- | --- |
| `"1"` | `1` | 一段长 1 |
| `"1 2"` | `1 2` | 一段长 1、一段长 2 |
| `"1 1|2"` | 两行：`1 1` / `2` | 三段：1、1、2（`|` 是换行位置） |

桥接按游戏 `TapaTemplate` 的静态表还原，与 `PuzzleGrid.PaintCell` 的渲染算法一致。

## 纯推理通关（不用 get_hint）

`play_csp.py` 演示完全不用提示功能的玩法：单格约束 + 连通簇回溯穷举 + 全局雷数。
`play_variant.py` 增加了 `[Q]`（无方：每个 2×2 至少一个雷）的变体支持。

实测 0 猜测通关 `[V]8x8`、`[Q]7x7`。

## 已知限制

- TCP 读到 EOF 才得到完整响应；连接或读取超时会报错，不会把半截响应当作结果。
- 游戏对象的读写通过主线程 Pump 队列执行；Startup、Menu 和 Player 都有 Pump 钩子。
  主线程内不能用 `Thread.Sleep` 等初始化，否则会阻塞 Godot 帧循环；等待由 MCP 侧轮询。
- 2 代切场景后 `Solver` 要过几帧才就绪，`get_board` 会自动轮询等待。
- 直接调 `Solver.Click` 不会触发游戏的鼠标事件结算链；MCP 在确认完成后请求 `finish`。
  桥接为当前局记录结算状态，重开或切换关卡后才重新允许结算；错误会透传给调用方。
- 2 代的带规则线索在网格里显示为 `?`，细节在 `clues` 段。
- `get_hint` / `get_hint1` 基于 `SolveIrrefutably`，只做「单步必推」判断。
  有些局面（例如 `[2H]` 收尾只剩几格时）它推不出，需要玩家自己用
  「已插旗数 == 总雷数 ⇒ 剩余格全安全」这类常识推理补完。

## 数墙变体（`[W]`）的推理要点

`wsolve.py` 是 `[W]` 的求解器。两个关键教训，都是实际踩坑得出的：

**1. 必须把多条线索联合求解。**
`[W]6x6-14-7034` 开局三条线索：

- `(列0,行0)="1"` → `{(0,1),(1,0),(1,1)}` 恰好 1 雷
- `(列0,行2)="1 2"` → 五格连线上段长 `{1,2}`

单独看任何一条都推不出格子。但两条一起看：`(1,0)` 和 `(1,1)` 同时为雷会让
第一条线索不成立，于是那颗雷必落在 `(1,0)` 或 `(1,1)`，即 `(列1,行0)` 必安全。
只按单条线索逐条枚举的求解器会误判成「开局需要猜测」。

**2. 残局要用全局雷数。**
收尾时剩下的空格可能完全不在任何线索的 8 邻域内，
此时唯一可用的是「剩余雷数 == 未翻开格数 ⇒ 全是雷」。
`[W]6x6-14-7034` 最后 3 格就是靠这条收掉的。

**3. 无约束的自由格也要纳入全局雷数分配。**
`[W]7x7-20-8577` 卡在 5 个空格时的情况：

- `(列0,行1) XOR (列0,行2)` = 1 雷
- `(列0,行4) XOR (列0,行6)` = 1 雷
- `(列0,行3)` 不被任何线索覆盖（自由格）
- 全局剩 2 雷

两组 XOR 已经各占 1 雷，加起来正好 2，所以 `(列0,行3)` 必须安全。
只做「每分量内枚举 + 总数校验」不够，必须把自由格当作
「雷数可 0..n」的分量一起参与分配，才能把结论定死。

## 两个游戏机制（实测确认）

**1. 踩雷或插错旗 → 本局记为「非完美通关」。**

游戏的真实逻辑在 `Player._GuiInput` 的 `catch` 分支里：

```csharp
catch (Exception ex) {
    if (ex.Message.Contains("non-bomb")) {      // 插旗插在非雷格
        Grid.HintCells.Add((x, y, "!{wrong}"));
        SetImperfect(true);                      // ← 记为非完美通关
        loseSoundPlayer.Play();
        messageBoxOverlay.Show(...);             // 弹窗：提示 / 重置 / 撤销
    } else if (ex.Message.Contains("bomb")) {    // 翻开到雷
        ... 同上 ...
    }
}
```

`SetImperfect(true)` 写 `SaveState.Data.Board.Imperfect`，同时把星星图标换成
空心 —— 这局就拿不到完美星了，即使最后打完。

**正常游玩时游戏会弹窗让你「撤销」，所以人类点错不会被直接判死。**
但桥接是直接调 `Solver.Click`，原本把这层判定整个绕过了：
异常只被转成一行 `EX ...` 文本，`SetImperfect` 从未被调用。

现在桥接复刻了游戏的行为（`Click` 的 `catch` 里也调 `SetImperfect(true)`
并写 `HintCells`），所以 `imperfect_status` 工具和 `reveal_cell`/`flag_cell`
的返回值能如实反映这个状态。

> 一代明确的非雷插旗错误返回 `not_a_mine`，本局失去完美通关资格；正常游玩不要靠它试探。
> 二代通用拒绝消息只返回 `invalid`，不能据此推出安全格。

**完美通关的判定链**（`Player.Win()`）：

```csharp
LevelManager.RecordFinishLevel(
    SaveState.Data.Puzzle,
    0,
    !SaveState.Data.Board.Imperfect,   // ← isPerfect
    SaveData.Data.Options.SuperNoGuessing && !SaveState.Data.Board.Imperfect);
```

即 `isPerfect = !Imperfect`。全程没踩雷、没插错旗 ⇒ `Imperfect=false` ⇒ 记为完美。
存档里可用 `LevelManager.IsLevelPerfect(puzzleId)` 复查。

### 存档里那个数字不是秒数，是位掩码

`SaveData.Data.Puzzles` 是 `Dictionary<string,int>`，看着像 `"[W]7x7-20-12033": 29`，
很容易误读成「29 秒」。实际 `RecordFinishLevel` 的 `time` 参数**根本没被使用**：

```csharp
public static void RecordFinishLevel(string puzzle, int time, bool isPerfect, bool isUltimate)
{
    int num = SaveData.Data.Puzzles.ContainsKey(puzzle) ? SaveData.Data.Puzzles[puzzle] : 0;
    num = ((num & 1) == 0 || (num & 0x38) >= 56) ? (num | 4) : (num + 8);
    num &= -3;                       // 清 bit1
    if (isPerfect)  num |= 1;        // bit0
    if (isUltimate) num |= 0x40;     // bit6
    UpdatePuzzleState(puzzle, num);
}
```

位定义：

| 位 | 含义 | 对应接口 |
| --- | --- | --- |
| bit0 (`&1`) | 完美通关 | `IsLevelPerfect` |
| bit1 | 未使用（每次都被清掉） | — |
| bit2 (`&4`) | 通关过 | `IsLevelFinished` |
| bit3-5 (`>>3 &7`) | 重玩次数（每次重玩 `+8`，满 7 后回绕） | — |
| bit6 (`&0x40`) | 极限完美 | `IsLevelUltimatePerfect` |

所以 `29 = 0b00011101` 读作：完美 ✓、已通关 ✓、重玩过 3 次。
每重玩一次加 8，于是数值沿 `5 → 13 → 21 → 29 → 37 → 45 → 53 → 61` 递增
（`61` 之后 `(num & 0x38) >= 56` 成立，回到 `num | 4` 重新开始）。

`imperfect_status` 工具会把这个解码直接给你。

实测结果：

| 关卡 | IsLevelPerfect |
| --- | --- |
| `[W]7x7-20-12033` | True |
| `[W]7x7-20-10637` | True |
| `[W]7x7-20-8577` | True |
| `[W]6x6-14-7034` | True |
| `[Q]7x7-20-12509` | True |
| `[V]8x8-26-11355` | **False**（回归测试时踩过雷） |

**2. 雷全标出来之后可以一键自动翻开。**
游戏内建（默认空格键，`KeyAutoComplete`），实现是 `Player.TryAutoFinish`。
触发条件由 `Solver.CanAutoFinish` 判定，满足任一条即可：

- 已插旗数 == 总雷数
- 剩余雷数 == 未翻开格数

满足后游戏会把剩下所有格子直接翻开并结算，**不算作弊**。
对应 MCP 工具 `autofinish`。

## `[Q]` 变体的推理要点

`qsolve.py` 是 `[Q]`（无方：每个 2×2 至少一个雷）的求解器。三层推理：

1. **数字线索聚簇枚举** —— 按共享未知格切分连通簇，逐簇精确枚举
2. **局部窗口联合枚举** —— 以每个线索格 / 未满足的 2×2 块为中心开窗口
3. **全盘联合枚举** —— 未知格不多时把所有约束一起解

第 3 层是关键。`[Q]6x6-14-7454` 曾卡在 3 个未知格：

```
F3F#Q1
Q4F4##
F33FQ2
23F4F3
F434FF
2FF2Q2
```

12 面旗、剩 2 颗雷、3 个空格。这 3 格分散在互不重叠的窗口里，
单独看每个窗口都推不出东西；但全盘枚举只有 2³=8 种可能，
配上「全局雷数 == 2」立刻唯一确定：`(3,0)` 雷、`(4,1)` 安全、`(5,1)` 雷。

> 局部窗口的盲区是「几个未知格分属不同窗口，但共同受全局雷数约束」。
> 收尾时未知格很少，直接全盘枚举最省事也最可靠。

## 实测记录

| 关卡 | 方式 | 结果 |
| --- | --- | --- |
| 1 代 `[V]8x8-26-11355` | 纯推理（不用 hint） | 0 猜测通关，翻 27 旗 26 |
| 1 代 `[Q]7x7-20-12509` | 纯推理（自写 CSP + 2×2 约束） | 0 猜测通关，翻 25 旗 20 |
| 1 代 `[Q]7x7-20-12509` | **全走 MCP 工具**（10 个工具逐个验证） | 0 猜测通关，翻 25 旗 20，53 次调用 0 错误 |
| 2 代 `[2H]6x6-14-439` | `get_hint1` 单步 + 剩余雷数收尾 | 完美通关，翻 20 旗 14 |
| 1 代 `[W]6x6-14-7034` | **全走 MCP 工具**，联合约束求解（不用 hint） | 0 猜测通关，9 轮翻 19 旗 14 |
| 1 代 `[W]7x7-20-10637` | 同上 | 0 猜测通关，翻 23 旗 20 |
| 1 代 `[W]7x7-20-8577` | 同上（含自由格全局分配） | 0 猜测通关，翻 26 旗 20 |
| 1 代 `[Q]5x5` / `6x6` / `7x7` / `8x8` | **各 3 局，全走 MCP 工具**（不用 hint） | 12/12 通关，12/12 完美，425 次调用 0 错误 |

`[2H]6x6-14-439` 通关后游戏弹出「完美通关！已解锁新关卡组 [2H]7x7！」，
存档记录 `[2H]6x6-14-439 -> 5`。


## 目录

```
mcp/
  mcp_server.py    MCP stdio 服务器（两代通用）
  launcher.py      启动游戏 + 关掉阻塞告警框
  patch_game.py    给 1/2 代安装桥接（自动识别）
  build_both.py    构建注入器和两代注入版程序集
  install.py       复制完整游戏目录并安装 1/2 代独立副本
  play.py          交互式 REPL
bridge_src/        AIBridge 的 C# 源码
inject_src/        Cecil 注入工具
```
