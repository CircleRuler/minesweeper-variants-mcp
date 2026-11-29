# 开发笔记：踩过的坑

按时间顺序记录。每条都是实际调试出来的，不是推测。

---

## 一、注入方式

### 1. GDScript 读不到 C# 成员

第一版想用 GDScript 写桥接，但游戏是 C# 项目，`has_method()` 对 C# 方法全部返回 false。
GDScript 只能调用被标记为可导出的成员。**必须用 C# 写桥接。**

### 2. 不能用 lambda / 嵌套类 / switch(string)

桥接代码注入后曾报：

```
TypeLoadException: <>c__DisplayClass
TypeLoadException: <>c
```

C# 编译器会为 lambda 和闭包生成隐藏的嵌套类，这些类在 Cecil 合并时丢失了。
规避方式：桥接里**不写 lambda、不写嵌套类、不用 `switch(string)`**，全用 `if/else` 和显式循环。

### 3. 编译目标框架必须匹配游戏的 Mono

第一版用 .NET 10 的引用程序集编译，运行时报：

```
System.Console 10.0.0.0 not found
System.Private.CoreLib 10.0.0.0 not found
```

游戏跑在 **Mono 6.12（.NET 4.x）** 上。必须用游戏自带的 `mscorlib.dll` 等作为引用：

```bash
csc /nostdlib+ /langversion:7.3 \
    /r:mv1/.mono/assemblies/Release/mscorlib.dll \
    /r:mv1/.mono/assemblies/Release/System.dll \
    ...
```

见 `tools/build_bridge.py`。

### 4. 放弃 Cecil 类型合并，改用 Assembly.LoadFrom

最初想把桥接代码直接合并进游戏程序集（Cecil 改写）。遇到过：

```
InvalidProgramException: IL_00f3: ldloc.1
field ... should have RVA data, but hasn't
```

合并 `<>c__DisplayClass` 和 `<PrivateImplementationDetails>` 时 IL 失效。
**改为独立 DLL + `Assembly.LoadFrom`**，通过静态 `Action` 字段每帧 pump。

### 5. 原生告警框会阻塞主循环

游戏启动时若写存档失败，Godot 会弹 Windows 原生对话框（窗口类 `#32770`，标题 "Alert!"）。
modal 对话框会阻塞 Godot 主循环（`renderedFrames` 停在 0），游戏永远卡在 Startup 画面。

`mcp/launcher.py` 用 Win32 `EnumWindows` + `PostMessage(BM_CLICK)` 自动点掉。

---

## 二、桥接与游戏线程

### 6. 桥接里绝不能 Thread.Sleep —— 会死锁

桥接运行在**游戏主线程**上（每帧 pump 一次）。如果在桥接里 `Thread.Sleep` 等状态：

- 主线程被阻塞 → Godot 帧循环停转
- `Solver` 永远初始化不完
- 死锁

**所有等待都交给 MCP 侧轮询。**

### 7. 通关不会自动记录

游戏只在真实鼠标事件（`_GuiInput` / `_Input`）里调 `Win()`。
直接调 `Solver.Click` 绕过了它，所以棋盘翻完了也不写存档。

桥接加了 `finish` 命令：检测 `IsFinished` 为真时手动调 `Win()`。

### 8. 踩雷/插错旗被静默吞掉

`Solver.Click` 抛的异常如果只 catch 成一行文本，会绕过游戏的惩罚逻辑：

```csharp
catch (Exception ex) {
    if (ex.Message.Contains("non-bomb")) {
        Grid.HintCells.Add((x, y, "!{wrong}"));
        SetImperfect(true);          // ← 这行被跳过了
        messageBoxOverlay.Show(...);
    }
}
```

结果是我一度以为「游戏不判错」。桥接现在复刻了这段行为。

---

## 三、坐标 —— 最容易错的地方

### 9. 游戏内部是 `[行, 列]`

```csharp
// MinesweeperSolver 构造函数
SizeX = problem.GetLength(0);     // SizeX 实际是行数
// PuzzleGrid._Draw
for (int i = 0; i < Solver.SizeX; i++)     // i = 行
    for (int j = 0; j < Solver.SizeY; j++) // j = 列
        PaintCell(i, j, ...);              // 画在 (j, i)
```

`State[x, y]` 的 `x` 是**行**。而对外约定是 `(列, 行)`，所以桥接里必须转换。

### 10. 读盘面和点格子必须同时转换

早期只转了 `Click` 没转 `DumpView`（或反过来），结果**读到的棋盘和点的位置是镜像的**。
更隐蔽的是：两边错得一样，所以还能“自洽”地通关，只是 AI 看到的棋盘和屏幕是转置的。

只有需要「看线索值 + 点精确格子」时才暴露。

### 11. `leakcheck` 打印的是 `[列][行]`

诊断用的 `leakcheck` 输出和 `get_board` 的 `grid` 方向相反。
用它当验证基准 = 自己骗自己，一度让我误判 `flag_cell` 坐标有 bug。

**教训：验证基准必须独立于被测对象。** 用截图当基准才可靠。

### 12. `get_hint` 的坐标是 `(行, 列)`

游戏 `SolveIrrefutably` 返回的坐标是原生 `[行, 列]`，桥接最初原样输出，
和 MCP 其他地方的 `(列, 行)` 不一致。已修。

---

## 四、变体规则

### 13. `[W]` 数墙：一格多数字

`[W]` 的线索是「周围八格里每组连续雷的长度」列表，所以一格可能有多个数字：
`"1 2"`、`"1 1|2"`（`|` 是游戏换行显示的位置）。

这些文本不在 `State` 里，是 `PuzzleGrid.PaintCell` 用 `TapaTemplate` 的静态表
按周围雷的分布算出来的。桥接复刻了这段算法：

```
mask = 8 位环形掩码（CellX 加在【行】、CellY 加在【列】）
'T' -> TapaStrings[mask]
'S' -> TapaNumberCount[mask]
'R' -> TapaLargestNumber[mask]
```

关键：`CellsXYDict` 判断「格子在不在盘面上」，不能用矩形边界 ——
有些变体的盘面带空洞，空格不算格子，当成非雷会算错连续段。

### 14. `[C]` 八连通的线索是标准 8 邻域计数

验证过：`[C]` 的线索数字和标准扫雷完全一样，只是额外要求所有雷八连通。

### 15. `[Q]` 的 2×2 约束会把整块棋盘连成一体

`[Q]` 要求每个 2×2 至少一个雷。7×7 有 36 个块，它们共享格子，
所以**不能按「连通簇」切分** —— 所有未知格会连成一个巨大分量。

解决：数字线索单独聚簇（局部）+ 2×2 块单独推理 + 全盘联合枚举（未知格少时）。

---

## 五、求解器的核心教训

### 16. 局部推理看不见全局约束

这是最重要的教训，反复踩了三次。

**`[W]6x6-14-7034` 开局**：三条线索，逐条看都推不出任何格。
但两条一起看：(1,0) 和 (1,1) 同时为雷会让另一条线索不成立，
所以 (列1,行0) 必安全。

**`[Q]6x6-14-7454` 残局**：3 个未知格分散在互不重叠的窗口里，
每个窗口单独看都推不出；但全盘枚举只有 2³=8 种可能，配全局雷数立刻定死。

**`[C]8x8` 残局**：5 个空格，只有 1 条线索覆盖其中 2 格。
那 2 格恰好一雷，全局又只剩 1 雷，所以其余 3 格全安全。

### 17. 不要用启发式模拟全局约束 —— 会推错

`[C]` 上我试过三条启发式规则，全部推错：

| 错误规则 | 后果 |
| --- | --- |
| 「最小雷链长度 > 线索允许数 ⇒ 必安全」 | 一次误判 14 格，踩雷 |
| 「自由格 BFS 走不到已知雷区 ⇒ 不能是雷」 | 把真雷判成安全，踩雷 |
| 「去掉某格后已知雷块断开 ⇒ 该格必雷」 | 结论太弱，推不出东西 |

共同错误：**用「走不通」推断「不能是雷」，但连通路径可能经过受线索约束的格**。
只在自由格子图上做 BFS，漏掉了合法路径。

### 18. 有效的那条路：按线索聚簇分解

`[C]` 最终方案（`csolve9.py`）：

1. 线索天然把棋盘切成几个独立簇（8×8 最大 21 格）
2. 每簇枚举**全部**合法解（2²¹ 可行，约 200 万）
3. 簇之间用全局雷数 + 连通性做**组合筛选**（各簇解数之积，通常几千）
4. 取所有通过筛选的组合的交集 ⇒ 必然结论

效果：`[C]8x8` 从 **154 秒推不动** 变成 **0.07 秒推出结论**，且零误判。

**关键：这个方案是精确的（枚举所有解），不是启发式。**

### 19. 搜索规模不能硬撑

试过对 55 个未知格做逐格反证（每格跑两次完整搜索），开局要 154 秒。
`C(55,26) ≈ 10^15`，纯枚举不可能。

正确做法是**先分解再求解**，而不是优化暴力搜索。

---

## 六、验证方法

### 20. 验证基准必须独立

踩过两次：

- 用 `leakcheck` 当基准 —— 它方向相反，等于自己验自己
- 用「游戏 hint」当基准 —— 它坐标约定不同，且可能比我的求解器弱

**可靠基准只有两个**：
1. **截图** —— 人类看到什么
2. **游戏自己的反馈** —— 踩雷 / `not_a_mine` / `Win()`

### 21. 宁可推不动，不可推错

求解器的所有枚举都有「解数超限则返回空」的保护。
超限时不下结论，等下一轮或者报「推不动」。

这比推错好得多 —— 推错会踩雷，整局作废（`Imperfect=true`）。

---

## 七、性能

### 22. CPU 很强，可以大胆枚举

在 i7-13700KF 上：

- 2²¹ 枚举约 0.05 秒
- 2²⁴ 枚举约 0.5 秒
- 逐格反证 55 格 × 2 次 = 154 秒（**不要这么做**）

瓶颈从来不是单次枚举，而是**重复做无用的搜索**。
先分解问题，再枚举。

---

## 八、其他

### 23. 关卡集键名两代相同

1 代和 2 代的 `LevelManager.LevelSets` 键都是 `[V]5x5` 这种形式（不是 `[V]`）。
早期代码注释里写的「1 代是 `[V]`」是错的。

### 24. `Menu.Play("[Q]7x7")` 会 KeyNotFoundException

菜单只认它自己列出的键。要进未解锁的集合，得直接查 `LevelManager.LevelSets` 拿
`MenuItemLevelSet` —— 这就是 `forceset` 命令。

### 25. 二代 `Click` 参数顺序不同

```
1 代: Click(char[,] state, int x, int y, bool setFlag, bool revealQuestion)
2 代: Click(string[,] rawProblem, string[,] state, int x, int y, bool flag, bool question)
```

二代把 `rawProblem` 放第一位。**按参数名匹配，不要按位置。**

### 26. 二代 `State` 是 `string[,]` 且线索带规则前缀

`"V2"`、`"2X13"` 这种。网格里压成 `?` 保证对齐，完整内容放 `clues` 段。

---

## 九、两个让「看起来能推」变成「推不动」的隐蔽 bug

### 27. `SolveIrrefutably` 的 `useMineCount` 默认值是 `true`，我传了 `false`

签名：

```csharp
public int SolveIrrefutably(char[,] state, bool vanillaOnly = false, bool useMineCount = true)
```

桥接最初按「所有 bool 一律传 false」的偷懒写法填参数，把第三个参数
`useMineCount` 也传成了 `false` —— **关掉了「总雷数」约束**。

后果：残局时明明雷数够用、能唯一确定，但求解器推不出来。
实测 `[Q]5x5-8624` 卡在「旗 8 / 总雷 10 / 剩 5 格」，`hint` 返回 `deduced=0`。

修复：按参数名判断，`useMineCount` 传 `true`。

```csharp
args[i] = nm2.Contains("minecount") || nm2.Contains("usemine") || nm2.Contains("usetotal");
```

修完同一个残局第 3 轮一次推完 4 格直接通关。

> 教训：反射填参时，**带默认值的参数必须用默认值**，不能按类型一刀切。
> `pars[i].HasDefaultValue ? pars[i].DefaultValue : ...` 才是安全写法。

### 28. 翻完格子不调 `finish`，存档完全不写

游戏只在真实鼠标事件（`_GuiInput` / `_Input`）里调 `Win()`。
直接调 `Solver.Click` 把格子全翻开，**没有任何存档变化**。

对照实验（同一关，只差有没有调 `finish`）：

| 阶段 | 操作 | 存档记录 |
| --- | --- | --- |
| 1 | 翻完所有格子，不调 finish | **无记录** |
| 2 | 调 `finish` | `= 5`（完美 + 通关） |

这导致过一批「打了 24 关但一关没存」的情况 —— 看起来有数，
实际是历史遗留记录，新打的全白打。

> 任何批量通关脚本，每局结束必须显式 `finish`。

### 29. `forceset [M]5x5` 被 `StartsWith` 抢先匹配到 `[M][@c]5x5`

集合查找里有一段前缀匹配：

```csharp
if (k == setName || k.StartsWith(setName)) { ... }
```

传 `[M]5x5` 时，字典里 `[M][@c]5x5` 排在前面就先命中了它。
结果打的是另一个集合，统计当然对不上。

修复：前缀匹配之前先做一次**精确匹配**；前缀兜底时选「最短的匹配键」。

### 30. 存档里的关卡 ID 可能带 `@c` 后缀

`[M]` 和 `[N]` 的关卡 ID 实际是 `[M][@c]5x5-10-11976` 这种形式。
统计存档时正则要兼容 `(\[@c\])?`，否则会以为「一关都没记」。

注意这是**游戏自己的命名**，不是选错集合 —— `key=[M]5x5` 是对的，
只是它里面的 puzzle id 带后缀。

