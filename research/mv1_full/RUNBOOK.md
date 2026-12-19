# 一代 150 种复合规则：全量离线验收规程

本批次只验证本地求解能力，不运行游戏、不连桥接、不动支持名单。原有四组已经过全库验收，本批次不重复计算。原题库需自备，程序与报告不分发谜面、隐藏标记或答案位置。

## 冻结的分母

|组别|组合数|题数|
|---|---:|---:|
|常规局部布局＋线索|101|79,371|
|连通、洞穴或蛇形布局＋线索|39|30,759|
|布局对、复合线索或特殊组合|10|7,968|
|本轮总计|150|118,098|

5×5、6×6、7×7、8×8 的实际库存依次是 29,179、29,635、29,680、29,604。只有 130 组恰为 800 道，其他 20 组按各自实际库存验收。此前 4 组共 3,200 道另列，故一代复合规则实际合计 154 组、121,298 道。

## 执行与恢复

在项目根目录执行，需要 Python、Z3 和与机器匹配的两套原生 DLL。未分发二进制时，先用本目录的 `fastcore_build.ps1` 和 `fast_global_build.ps1` 构建，并与阶段配置里的 DLL 指纹核对。此机器为 Windows x64。每道从原始开局开始。首考设每次求证 2 秒、全题 12 秒目标预算；部分检查在函数边界核对时间，故并非操作系统级硬中断。预算类失败原样留存。分片按源文件内目标题的顺序取模，不按难易挑选。每题完成即写盘，恢复时只接着未写完的题；不要更改同一阶段的代码与预算。

```powershell
python -B research/mv1_full/parallel_run.py --workers 16 --shards 16 --optimized --ledgers research/mv1_full/evidence --budget 2 --board-budget 12
# 首考结束后先独立计数；合法但尚有超时，严格模式退出码为 1。
python -B research/mv1_full/audit_full.py --ledgers research/mv1_full/evidence --output research/mv1_full/first_results
# 每个首考超时和停滞仅复试一次，求证/全题预算为 60/180 秒，6 个工作进程。
python -B research/mv1_full/retry_native.py --jobs 6 --shards 16 --ledgers research/mv1_full/evidence --budget 60 --board-budget 180
# 复考结束后再严格核账；若仍有未通过的题，保留其真实状态。
python -B research/mv1_full/audit_full.py --ledgers research/mv1_full/evidence --output research/mv1_full/results
```

`first` 与 `retry` 分开。只有首考超时或停滞可以复考一次，错步、内部异常等不重新包装为通过。复考仍从原始开局开始，必须重新证明全部动作。不把抽样、只查布局、不能证明却与答案一致的猜测算作解完。独立审计核对每行题目指纹、动作计数和原题清单；每个组合按唯一题号判定，须全库题全部解完才记为全组通过。

**离线通过不是实机启用。** 将某一组合加入现实入口，还需要公开线索格式、标准题号与标签、可选依赖和停止条件的专项路由测试。

