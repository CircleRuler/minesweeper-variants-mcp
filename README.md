# minesweeper-variants-mcp

让 AI **不靠截图识别、不靠模拟鼠标点击**，直接通过结构化工具玩《14种扫雷变体》（14 Minesweeper Variants）。

支持 **1 代和 2 代**，同一套代码自动适配。

配套的求解器覆盖了标准规则和多种变体（`[Q]` 无方 / `[W]` 数墙 / `[C]` 八连通），
实测可以零猜测、零失误地完美通关。

---

## 原理

游戏是 **Godot 3.4.5 Mono（C#）** 导出，逻辑在未加密、未混淆的托管程序集里。
桥接以 C# 程序集形式注入游戏进程，用反射直接读写游戏对象 —— 不碰内存、不 hook 渲染。

```
AI (MCP client)
   │ stdio (JSON-RPC)
   ▼
mcp/mcp_server.py  ── TCP 127.0.0.1:18765 ──▶  AIBridge.dll（游戏进程内）
                                                  │ 反射调用
                                                  ▼
                                          PuzzleGrid / MinesweeperSolver
```

AI 拿到的棋盘和人类在屏幕上看到的一致：未翻开格、线索数字、旗子、问号格。
没有任何“答案泄漏” —— 答案盘面所在的 `Solver.RawProblem` 刻意**没有**暴露成 MCP 工具。

## 工具（12 个）

| 工具 | 说明 |
| --- | --- |
| `game_status` | 桥接状态、当前场景、代数（1/2） |
| `list_level_sets` | 列出可玩关卡集 |
| `start_level` | 开始关卡（优先选没通关过的），如 `[V]5x5`、`[Q]7x7`、`[2H]6x6` |
| `get_board` | 读棋盘（玩家视角，含线索）。`finished=true` 表示已通关 |
| `reveal_cell` | 翻开格子 |
| `flag_cell` | 插旗 |
| `reset_level` | 重来 |
| `autofinish` | 自动翻开剩余格（**游戏内建功能**，等同按空格键，不是作弊） |
| `imperfect_status` | 查完美通关状态 |
| `list_rules` | 当前关卡规则 |
| `get_hint` | ⚠️ 提示功能（全部）：一次给出所有可推格，正常游玩请勿使用 |
| `get_hint1` | ⚠️ 提示功能（单步）：只给一步，相当于按一次提示按钮 |

### 坐标约定

对外统一 **`x` = 列，`y` = 行**，`(0,0)` 是左上角，与 `grid[y][x]` 一一对应。

> 游戏内部的 `State` 是 `[行, 列]`（`Solver.Click` 的第一个下标是行）。
> 桥接在读盘面和点格子时都做了转换，调用方不需要关心。

### 棋盘字符

| 字符 | 含义 |
| --- | --- |
| `#` | 未翻开 |
| `_` | 已翻开无线索 |
| `F` | 已插旗 |
| `Q` | 问号（预先翻开的固定格，不可点击） |
| `数字` | 线索 |
| `?` | 带规则前缀的线索，完整内容见 `clues` 字段（如 `{"1,0": "V2"}`） |
| `T`/`S`/`R` | 数墙类变体的线索格，真值在 `clues` 字段 |

## 安装

需要 **Python 3.8+**（纯标准库）和 **.NET SDK**（编译桥接用）。

```bash
# 1) 把游戏 pck 解包到 mv1/（1 代）和 mv2/（2 代）
#    只需要其中的 .mono/assemblies/Release/*.dll
python tools/pck_tool.py

# 2) 编译桥接（必须用游戏自带的 .NET 4.x 程序集）
python tools/build_bridge.py

# 3) 生成注入版程序集
python mcp/build_both.py

# 4) 装到游戏目录（自动识别 1 代 / 2 代）
python mcp/patch_game.py "C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants"
python mcp/patch_game.py "C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2"
```

> 会替换游戏目录里的 `MineVar.pck` 并新增 `AIBridge.dll`。
> 原版 pck 会自动备份到 `_backup/steam_orig_1/` 和 `_backup/steam_orig_2/`。
> **改过文件后请关闭该游戏的 Steam 云同步**，否则可能被覆盖回去。

## 运行

```bash
python mcp/launcher.py                              # 自动找 deploy/ 或环境变量 AIBRIDGE_GAME_DIR
python mcp/launcher.py "路径/到/游戏目录"            # 指定目录
```

启动器会启动游戏并自动点掉启动时可能出现的原生告警框（它会阻塞主循环）。

## 接入 MCP

```json
{
  "mcpServers": {
    "minesweeper-variants": {
      "command": "python",
      "args": ["路径/minesweeper-variants-mcp/mcp/mcp_server.py"],
      "env": {
        "AIBRIDGE_GAME_DIR": "C:\\Program Files (x86)\\Steam\\steamapps\\common\\14 Minesweeper Variants"
      }
    }
  }
}
```

`AIBRIDGE_GAME_DIR` 用于游戏崩溃后自动重启（长跑多局时偶发）。

## 求解器

`solvers/` 下是纯逻辑求解器，只吃 `get_board` 的输出，不使用任何提示功能。

| 文件 | 适用 | 思路 |
| --- | --- | --- |
| `qsolve.py` | 标准规则 + `[Q]` 无方 | 数字线索聚簇枚举 + 2×2 约束 + 全盘联合枚举 + 全局雷数 |
| `wsolve.py` | `[W]` 数墙 | 数墙线索还原 + 多条线索联合枚举 + 自由格全局分配 |
| `csolve9.py` | `[C]` 八连通 | 线索聚簇分解 + 全局雷数 + 连通性（下界/块合并）+ 全盘枚举 |
| `tsolve.py` | `[T]` 无三连 | 转成 SAT + CDCL 精确反证（见下） |
| `sat.py` | — | 极简 CDCL SAT 求解器 + 基数约束编码，供 `tsolve` 使用 |

求解器共享的核心思路：**把多条约束放在一起解，而不是逐条贪心**。
很多“看起来需要猜”的局面，其实是局部推理看不见全局约束。

### `[T]` 为什么需要 SAT

`[T]` 反向验证了上面那条经验——聚簇分解在这里**不起作用**：

| | `[C]` | `[T]` |
| --- | --- | --- |
| 8×8 开局线索簇 | 3 个（最大 21 格） | **37 个**（碎） |
| 跨簇约束 | 连通性，一条可组合筛选的谓词 | **80% 的三连都跨簇**（130/163） |

`[C]` 的簇少而大、簇间只有一条连通性谓词，所以“簇内枚举 + 簇间筛选”能做。
`[T]` 的簇碎成 37 片、绝大多数三连横跨多个簇，没有分解余地。

更麻烦的是 `[T]` 的约束大多形如「三格至多两雷」，实例是**欠约束**的
（47 变量只有 95 条约束）。这种实例有两个反常性质：

- 找解极快 —— 随机局部搜索几十毫秒就命中
- 证无解极难 —— 而反证“某格必取某值”恰恰要证无解

朴素 DPLL 在这种 UNSAT 证明上指数爆炸：实测单格反证在 400 万节点 / 400 秒预算下
仍不收敛。改用 CDCL（冲突子句学习 + 非时序回跳）后，同一个盘面 **0.17 秒**出结论。

做法是把线索编码成基数约束，再逐格反证：先求一个模型 M，
然后假设 M[i] 取反求解，UNSAT 即说明该格唯一确定。全部是精确结论，不含启发式。

实测 8×8 开局单轮 0.12–0.24 秒。

具体踩过的坑写在 [NOTES.md](NOTES.md)。

## 一代独立规则：离线全库验收

当前去重题库的 **25 类、24,993/24,993 题**均有通过记录：本轮逐题验证 12 类 11,465 题，另 13 类 13,528 题沿用历史全量结果。仅统计一代独立规则（含独立撇号和颜色标记），不代表实机通关或二代、复合规则覆盖。见[分规则报告和证据索引](logs/mv1_standalone_final.md)。

后续[多米诺与蛇形同预算复验](logs/mv1_ds_perf.md)：新版 `[D]` 全部 1,200 题无超时；当前 `[S]` 单版本独立重跑 1,176 题，全部在首档通过。

## 一代复合规则：154 组全库离线通过，实机入口启用 4 组

去重题库 **121,298/121,298 道**均已离线解完。除下述先行验证的 4 组外，其余 150 组共 118,098 道：首考通过 117,974 道，124 道超时题从原开局复考后全部通过。见[最终验收报告](research/mv1_full/REPORT.md)及[逐组、逐尺寸矩阵](research/mv1_full/results/matrix.csv)。离线验收不等于实机通关。

`[D][X]`、`[Q][T]`、`[Q][X]`、`[T][X]` 各 800 道：共 3,200 道全部解完，128,556 次新标雷或翻格与答案相符。这里的「离线」指不打开游戏：解题器只看玩家可见信息，独立裁判核对每一步。只启用这四组标准题号，缺少 Z3 或不能证明下一步时就停。见[首批成绩](logs/mv1_pair_report.md)、[第二批成绩与复跑方法](logs/mv1_pair_qx_tx_report.md)及[其余组合的分层抽查](research/mv1_survey/README.md)。

本仓库不分发游戏题库或本机依赖。要复核总账，请自备与报告 SHA-256 一致的去重题库，放在 `game_data/mv1/puzzle/all_puzzles_dedup.txt`，从项目根目录运行：

```sh
python -B tests/audit_mv1_standalone.py --manifest logs/mv1_standalone_manifest.json
```

只核对总账不需要 Z3。重新跑题建议使用 Python 3.11+ 并安装 `z3-solver`（`python -m pip install z3-solver`）；不同版本和超时预算会影响耗时与完成率。

## 实测记录

### 纯推理（不用 `get_hint`）

| 关卡 | 结果 |
| --- | --- |
| 1 代 `[V]8x8-26-11355` | 0 猜测通关 |
| 1 代 `[Q]` 四个尺寸 | 各 3 局，**12/12 通关 + 12/12 完美** |
| 1 代 `[W]6x6-14-7034` | 0 猜测通关，完美 |
| 1 代 `[W]7x7-20-12033` / `10637` / `8577` | 0 猜测通关，完美 |
| 1 代 `[C]` / `[C]!` / `[C]!!` × 四尺寸 | **60 局全部通关，零误判** |
| 1 代 `[T]` × 四尺寸（各 30 局，离线跑谜题库） | **120/120 通关，0 卡住，0 误判**，130 秒 |
| 1 代 `[T]` 实测扩大到各 60 局 | **240/240 通关，0 卡住，0 误判**，242 秒 |
| 1 代 `[T]7x7` / `[T]8x8` 真游戏 | 均完美通关（`Imperfect=False`） |
| 2 代 `[2H]6x6-14-439` | 完美通关，解锁 `[2H]7x7` |

### 用 hint 批量解锁（目标：主菜单 UI）

| 范围 | 结果 |
| --- | --- |
| 14 变体（Q/C/T/O/D/S/B/M/L/W/N/X/P/E）× 4 尺寸 × 3 关 | **168 关全部完美通关**，56/56 组合达标 |

## 两个游戏机制（实测确认）

**1. 踩雷或插错旗 → 本局记为「非完美通关」。**

游戏在 `Player._GuiInput` 的 `catch` 分支里调 `SetImperfect(true)`，
写 `SaveState.Data.Board.Imperfect`，同时把星星换成空心。

正常游玩时游戏会弹窗让你「撤销」，所以人类点错不会被直接判死。
但直接调 `Solver.Click` 会绕过这层判定 —— 桥接现在复刻了游戏行为，
所以 `imperfect_status` 和 `reveal_cell`/`flag_cell` 的返回值能如实反映。

> 副作用：`flag_cell` 插到非雷格会得到 `result=not_a_mine`，**并且这局就废了**。
> 这等于游戏白送你一条「这格不是雷」的信息，代价是完美通关。正常游玩时别拿它试探。

**2. 雷全标出来之后可以一键自动翻开。**

游戏内建（默认空格键，`KeyAutoComplete`），实现是 `Player.TryAutoFinish`。
条件由 `Solver.CanAutoFinish` 判定，满足任一条即可：

- 已插旗数 == 总雷数
- 剩余雷数 == 未翻开格数

满足后游戏会把剩下所有格子直接翻开并结算，**不算作弊**。对应 `autofinish`。

## 存档里那个数字不是秒数

`SaveData.Data.Puzzles` 是 `Dictionary<string,int>`，看着像 `"[W]7x7-20-12033": 29`，
很容易误读成「29 秒」。实际 `RecordFinishLevel` 的 `time` 参数**根本没被使用**，
存的是位掩码：

| 位 | 含义 |
| --- | --- |
| bit0 (`&1`) | 完美通关 |
| bit2 (`&4`) | 通关过 |
| bit3-5 (`>>3 &7`) | 重玩次数（每次 +8，满 7 回绕） |
| bit6 (`&0x40`) | 极限完美 |

所以 `29 = 0b00011101` 读作：完美 ✓、已通关 ✓、重玩过 3 次。

## 已知限制

- **桥接跑在游戏主线程上**，所以桥接内部绝不能 `Thread.Sleep` 等状态 ——
  那会阻塞 Godot 帧循环，Solver 反而永远初始化不完（死锁）。
  等待一律交给 MCP 侧轮询。
- 2 代切场景后 `Solver` 要过几帧才就绪，`get_board` 会自动轮询等待。
- 通关结算需要棋盘全开后调 `Win()`（MCP 已自动处理）。
  游戏只在真实鼠标事件里调 `Win()`，直接调 `Solver.Click` 会绕过它。
- `[C]` 的残局已能处理（连通性下界、块合并、全盘枚举三层兜底）。
  若仍推不动，求解器会明确报「推不动」而不是乱猜，不会踩雷。
- 长跑多局时游戏偶尔会崩（Godot 场景反复重建导致信号重复连接）。
  MCP 侧有自愈：检测到连接失败会自动重启游戏。

## 目录

```
minesweeper-variants-mcp/
  mcp/            MCP 服务器 + 启动器 + 安装脚本
  solvers/        纯逻辑求解器（qsolve / wsolve / csolve9）
  tools/          桥接源码（C#）+ 注入工具 + pck 打包
  examples/       对局脚本与回归测试
  NOTES.md        开发笔记：踩过的坑
  Mod调查报告.md   最初的技术调查
```

## 许可

仅供学习和研究使用。修改游戏文件前请自行备份。
