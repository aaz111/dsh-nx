# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 格式，版本号遵循语义化版本。

## [1.1.4] - 2026-12-07

基于 SKSJ-Ⅱ-4 纵向进给部件设计任务的真实使用反馈（NX 2512.3002 batch 模式，四轮实机验证）。
下列 11 项修复**全部经过实机验证**，另有 2 项仅有单元测试覆盖（见末尾）。

### 修复 · 保存与文件

- **`nx_save` 静默不写盘（严重）**：`part.Save()` 返回后直接报 `saved: true`，实际文件可能没更新 —— 一次图纸大改后工具回报成功，磁盘上仍是旧内容，导致向用户报告了不存在的状态。现在保存后回读文件的实有大小与时间戳写进返回值（`bytes` / `modified`），文件不在盘上直接报错；大小与时间戳都没变动时给出 `warning`，并附 `dirty`（`part.IsModified()`，取不到时为 `null`）。
- **`nx_save` 的写盘证据在工具输出里只剩首行**：`render` 返回多行 text，但工具结果层只透出第一行 —— 正好丢掉 `bytes` / `modified` / `warning` 这三个要暴露的字段。现在合并成一行：`saved <路径>  (61392 B · 2026-12-07 21:11:16)  ·  part vt`，有 warning 时同一行带 `⚠`。
- **`nx_save` 的 `overwrite` 不起作用**：`SaveAs` 自身不会覆盖已有文件，之前只是跳过报错检查就调用它，于是照样 `File already exists`。现在 `overwrite: true` 会先删除目标文件再保存。

### 修复 · 图纸

- **`nx_drawing` 的 `sheetName` 被忽略**：该参数原本只在"新建图页"时用作页名，想画进一个已存在的指定页会被 `reuse` 规则绕过。现在先按名字找页，找到就直接画进去；找不到才新建并以该名命名。
- **`wizard` 布局会把已有视图改坏（严重）**：wizard 的 `Commit()` 画进 NX 自己认定的当前页，不理会 `sheetName` —— 指定 `Sheet 9` 时它仍把 4 个视图放到 `Sheet 3`，并把 Sheet 3 原有的 4 个视图比例从 0.19 压到 0.0417。现在 wizard 只在该页为空时使用：页上已有视图就回退到显式布局，不会再去缩放它们。
- **显式建视图路径不检查目标页是否为空（严重）**：上一轮只给 `wizard` 分支加了空页守卫，但当 `wiz.Commit()` 抛异常时控制流落到「显式建视图」路径，那条路径直接在 `sheet` 上 `CreateBaseView`，不查是否已有视图 —— 于是 Sheet 3 的 4 个视图被 `layout_views_with_rules` 从 0.19 缩到 0.004。现在显式路径也检查：目标页非空则**新开一张同尺寸空页**，开不出来就明确报错，绝不覆盖已有图纸。
- **自动比例在大装配上失控**：wizard 的 auto-scale 曾把 2076 mm 装配排成 `0.006`（视图只占 A0 的 1.1%）。现在读回实际比例与视图边界，占图幅不足 15% 时按图幅反算并取标准比例阶梯上的值。
- **比例校正只在 `layout: "wizard"` 下生效**：校正逻辑原本写死在 wizard 分支里，而默认布局是 `fitted`。现在抽成 `rescale_undersized_views()`，在任意布局完成后统一跑一遍。
- **比例校正的 share 用错了口径**：原用「所有视图的联合外框」占图幅，可视图之间有大片空隙 —— 实测 Front 宽 110 mm、Right 宽 39 mm，两者相距 300 mm，联合外框 478 mm 占 A0 的 40.2 %，而实际墨迹只有 0.39 %。share 超过 15 % 阈值，校正永不触发。现在改用「各视图面积之和 / 图幅面积」，与 `layout_views_with_rules` 报的 `views cover` 口径一致。
- **目标比例按线性倍数算会过冲**：面积随比例**平方**变化，线性乘 30 倍会让面积涨 900 倍。实测 0.4 % 的视图被算到 0.3，面积 333 %，溢出图幅。现在改用 `sqrt(目标面积 / 当前面积)`，0.4 % → 40 % 得 10 倍、比例 0.1、面积 37 %。
- **`fitted` 布局的比例阶梯有负反馈**：阶梯乘的是视图**当前**比例，一个已经处在 0.04 的视图只会被越乘越小。现在进入布局前若发现当前比例低于 1:10，先把基准归一到 1.0（视图框同步换算，不动真实几何）。

### 修复 · 明细表

- **`labels` 参数根本没被注册**：参数声明写成 `{ type: 'object', description: ... }`，而 DSH 的参数编译器要求**每个 object 参数显式声明 `additionalProperties: true|false`**（`dsh-tools/lib/types/schema.js` 的 `compileValueSchema`，`case 'object'`），否则作者期直接报 `parameters.labels.additionalProperties must be explicitly true or false`。所以 `labels` 传的映射全部丢失，代号列仍显示文件名。已补 `additionalProperties: true`。
- **明细表长条目被截断成 `..`**：`40a230_bearing_housing.prt` 是 26 个字符，在 30 mm 代号列里即使压到字号地板 2.0 仍需 35 mm —— 不是阈值宽松度的问题，是真放不下。现在画表前按各列最长内容重算宽度，在固定 180 mm 总宽内重新分配：代号/名称列变宽，序号/数量等数值列按比例让出空间但不低于 12 mm。实测代号列 30 → 57.9 mm，26 字符文件名以字号 2.8 完整显示，总宽仍为 180 mm。`fixedColumns: true` 可关闭自适应。

### 修复 · 装配检查

- **`nx_assembly_clearance` 无法区分贴合与干涉**：配合面接触的最小距离就是 0，与真干涉同值 —— 一次 351 对的检查全部报 `0 mm`，等于没查。现在距离为 0 的对会再比对一次共享体积，`relation` 字段区分 `touching` / `interference` / `clearance`，并新增 `touching` 列表把两类分开。实测 27 组件 351 对：`clearance` 314 / `touching` 37 / `interference` 0。

### 修复 · 开发部署

- **`switch-to-local.ps1` 的报错指向错误**：重命名失败时提示「DSH 还在运行」，实际占用者通常是 NX 的 `run_journal` / `ugraf`。现在会检测并列出这些进程，没有时再提示退出 DSH。

### ⚠️ 不要用 junction 切换开发版

`switch-to-local.ps1` 曾用 junction 把 `node_modules\dsh-nx\dsh-nx` 指向工作区里的开发目录，而该路径向上找不到 `node_modules`，`tools.js` 的 `import '@deepseek-ai/dsh-tools'` 因此失败 —— 插件注册表里 `fiberPhase` 变成 `null`（其余插件都是 `active`），所有 `nx_*` 工具报 `unknown tool`。

依赖解析依赖「外层包 + 内层实体目录」这个结构：`node_modules\dsh-nx\dsh-nx\lib\` 向上能找到 `node_modules\`。junction 把路径跳到工作区，链条就断了。

脚本已改为**复制**：把开发目录内容复制到 `node_modules\dsh-nx\dsh-nx`，保留结构，复制前先备份原版。改完代码要重跑脚本，且**必须重启 DSH**——宿主在启动时把模块载入内存，之后改文件不生效。

### 测试

`tests/` 下 8 个测试文件，共 175 项断言，全部通过：

| 文件 | 断言 | 覆盖 |
|---|---|---|
| `test_fixes.py` | 43 | 首轮 7 项修复的纯逻辑 |
| `test_reverse.py` | 17 | 上述修复改回旧行为必须翻红 |
| `test_aftermachine.py` | 42 | 保存输出、比例归一、wizard 准入、切换脚本 |
| `test_aftermachine_reverse.py` | 17 | 同上反向 |
| `test_share_fix.py` | 22 | share 口径、平方根反算、显式路径页面检查 |
| `test_share_fix_reverse.py` | 12 | 同上反向 |
| `test_bom_columns.py` | 12 | 列宽重分配，含「原始 30 mm 列确实放不下」 |
| `test-schema-labels.mjs` | 10 | 用从 `app.asar` 提取的真实编译器规则，含全量扫描 10 个 object 参数 |

`test-schema-labels.mjs` 依赖 `tests/_schema-core.js`——从 `app.asar` 的 `dsh-tools/lib/types/json-schema.js` 提取的校验器（补了 `HarnessError` / `isJsonValue` 两个桩）。重新生成方法见该文件头部注释。

### 实机验证覆盖

11 项通过：`overwrite`、`sheetName`、`labels`、明细表列宽、`relation` 三分、比例校正（0.01042 → 0.1）、`wizard` 不覆盖已有页（Sheet 3 的 0.19 未变）、`nx_save` 输出证据。

2 项仅单元测试覆盖：`fitted` 基准归一的独立效果、切换脚本的占用检测提示（当前用复制方式部署，走不到那条路径）。

### 已知限制（本版再次确认，无 API 路径）

- **图纸注释（drafting note）无法删除**：`part.Annotations` 是 `AnnotationManager`，不可迭代且无计数方法；`part.FindObject(str(tag))` 返回 `None`；`uf.Drf.AskOrigin` 报参数无效。只有 `clear_previous_bom` 里那套「按记录的 `DSH_NX_BOM_REGION` 区域 + `UF_OBJ_cycle_all` 找 `major==70`」能删掉自己画的明细表文字，通用删除做不到。
- **尺寸标注无法删除**：`BaseView` 与 `Sheet` 都没有尺寸集合，`view.GetDimensions()` 不存在。因此装配图不要调 `nx_dimension`；零件图若要标注，先想清楚要哪些。
- 后果与对策：改已有图纸走「新建图页 → 重画 → 删旧页」，不要在原页上原地重画。

## [1.0.10] - 2026-11-26

首个以 `@aaz111/dsh-nx` 发布到 npm 的版本。npm 上的 `dsh-nx` 是其他作者的包，与本项目无关。

### 修复

- **装配引用污染（严重）**：`nx_batch_drawings` 对装配组件执行 `SaveAs` 时，会把装配里该组件的引用改指到输出目录的副本，属于静默改坏用户装配。现在 `SaveAs` 后自动关闭副本并重新打开原路径，组件引用恢复原样。
  实测对 14 组件装配跑 11 个零件批量出图，出图后 BOM 路径 11/11 保持原路径。
- **`outDir` 指向源目录时会删掉源文件**：`SaveAs` 前无条件 `os.remove(model_target)`，当 `outDir` 恰好是零件所在目录时，`model_target` 就是源文件本身，会先删模型再写图纸。现在检测同路径并报错，不删文件。

### 改进

- **空闲 CPU 占用**：worker 主循环从固定 4 ms 忙等改为指数退避（4 ms → 100 ms），client 侧轮询同样退避。实测空闲 20 秒 CPU 增量从打满单核降到 1.36 s（6.8% 单核）。
- **优雅退出**：`stop` 从固定等 300 ms 就 `taskkill /F` 改为轮询等待应答，宽限 5 s，避免砍掉正在跑的导出任务。
- **同源校验**：`panel` 与 `preview` 路由新增 `sameOrigin()` 检查 —— 非 loopback 的 `Host` 拒绝（防 DNS rebinding），非 loopback 的 `Origin`/`Referer` 拒绝（防跨站）。16 项运行时验证通过，预览 iframe 与面板按钮功能零破坏。

### 文档

- 统一四处文档矛盾：Motion（实为已注册 5 个工具）、原生尺寸标注（`nx_dimension` 可用，`nx_annotate` 才依赖 PMI）、外螺纹（参数已接但本安装缺 `ThreadedShaft` 数据、提交必失败）、装配体导出（STL/IGES 可用，STEP 需先保存）。
- 两份 README 同步，功能表补充 Motion 一行。
- 包名变更为 `@aaz111/dsh-nx`，`cordis.patch.yml` 同步更新。

### 已知限制

- 同心圆 Ø 引线在圆密集时（如阀体俯视图 14 个圆）会交叉，需人工调整。
- 外螺纹参数可用但提交失败，属 NX 精简安装缺数据。
- 局部放大图内容空白、投影视图无隐藏线，均为 batch 会话限制。

## [0.5.1] - 2026-11-15

- 制图规则、批处理中可编辑 prt、面板尺寸拆分。

## [0.5.3]

原生尺寸标注（`nx_dimension`）打通 UF_DRF 路径；视图只留最少数量；圆柱长度标注。

## [0.5.0]

装配图、明细表、批量出图。
