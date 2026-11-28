# 《14种扫雷变体》引擎与 Mod 可行性调查

调查对象：本机 Steam 库
`C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants`（1 代）
`C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2`（2 代）

## 结论速览

| 项目 | 结果 |
| --- | --- |
| 引擎 | **Godot Engine 3.4.5 stable, Mono 版（C#/.NET）** |
| 启动器版本串 | `3.4.5.stable.mono.official.f9ac000d5`（`MineVar.exe --version`） |
| 两代关系 | exe 完全相同（SHA1 一致），只有 `.pck` 内容不同 |
| 资源包加密 | **未加密**（无 script encryption key，`GDPC` 明文包） |
| 逻辑代码 | 托管 C# 程序集 `Minesweeper Variants(. 2).dll`，**未混淆** |
| 官方 Mod / 创意工坊 / 关卡编辑器 | **没有**（游戏内无入口，程序集里无 workshop/mod/editor 相关字符串） |
| 实际能不能改 | **能**（已实测跑通，见下） |

## 判定依据（实测）

1. `MineVar.exe` 的文件版本信息：ProductName = `Godot Engine`，FileVersion = `3.4.5`，
   ProductVersion = `3.4.5.stable.official`；带 Mono 启动参数时输出
   `3.4.5.stable.mono.official.f9ac000d5`。
2. 资源包 `MineVar.pck` 头部为 `GDPC` + pack format 1 + 版本 (3,4,5)。
3. 安装目录有 `data_Minesweeper Variants/Mono/`（Mono 运行时数据）。
4. 包内 `.mono/assemblies/Release/` 下有 `GodotSharp.dll`、`Minesweeper Variants.dll`
   (199 KB, 106 类型 / 825 方法)、`MinesweeperAnalyzer.dll`、`CSPCore.dll`
   （作者自己的 C# 求解器 + Sugar CSP 的 C 实现 `csugar.dll`）。
5. 包内 `script/*.cs` 只有 1 字节占位（Godot Mono 导出时源码不打包），但 DLL 可直接反编译。

## 包结构（1 代，307 个文件）

```
MineVar.pck
├─ .mono/assemblies/Release/*.dll     游戏逻辑 + 依赖
├─ puzzle/all_puzzles_dedup.txt       146291 条谜题（12.4 MB）
├─ puzzle/tutorial/tutorial_[X]_n.txt 教学盘面
├─ *.tscn / *.tres                    场景与主题（明文文本）
├─ translation/strings.<locale>.translation
└─ texture/ sound/ font/
```

谜题库是纯文本，制表符分隔：

```
[规则][标签]尺寸-雷数-编号<TAB>盘面(每格1字符)<TAB>推理统计
[C][T]7x7-20-10013	qfofqoqfqffofff…	4x3,3x3,2x5,1x9,-1x1,-3x1
```

存档是明文 JSON：`%APPDATA%\Godot\app_userdata\Minesweeper Variants\`

- `minevar_v2.save` —— 进度
- `minevar_state_v2.save` —— 当前盘面状态

## 已实测跑通的 Mod 方式

把 `MineVar.pck` 解包 → 替换文件 → 用本目录脚本重新打包 → 放回游戏目录同名 `MineVar.pck`。
实测一次替换 4 个文件（`project.binary` / `Version.tscn` / `all_puzzles_dedup.txt` /
`Minesweeper Variants.dll`）后游戏正常启动，窗口标题变为改过的项目名 `Minesweeper ModTest!`，
说明资源、数据、代码三层都能改。

## 工具

| 脚本 | 用途 |
| --- | --- |
| `pck_tool.py` | 列目录 / cat 单文件 / 整包解包：`python pck_tool.py X.pck extract outdir` |
| `pck_pack.py` | 重新打包，支持整包回写或按路径替换：`python pck_pack.py X.pck sub out.pck "res://a=b"` |
| `patch_pck.py` | 就地改 `application/config/name`（会连带改变存档目录） |

## 注意事项

- 改 `application/config/name` 会改变 `user://` 路径，等于换存档目录；要沿用原存档就别改名。
- 文件被改后 Steam 云同步可能覆盖回去，建议关掉该游戏的云同步再测试。
- 分发时不要带原作者的美术/音频/谜题库。
