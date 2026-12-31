# dsh-nx

**Siemens NX 插件 · DeepSeek Harness 侧栏工作台**

**当前版本：1.4.2** · npm 包名 `@aaz111/dsh-nx`

![npm](https://img.shields.io/npm/v/@aaz111/dsh-nx.svg)
[![dsh.so install · dsh 0.2.1-rc.5](https://cdn.dsh.so/badge/install/dsh-nx-3@0.2.1-rc.5.svg)](https://www.dsh.so/artifact/dsh-nx-3/?ref=badge-install)

在后台 NX 会话中完成三维建模、工程图纸、格式导出、装配管理与有限元分析，全部通过工具调用或侧栏面板驱动，无需手动操作 NX 图形界面。
甚至可以用许愿式的要求建模，但是ai生成不保证完全准确，生成结果需人工复核。

**插件只是辅助效率工具，而不是自动化工具。为什么不做成自动化？因为返回码正确不代表产物符合要求，设计和制图最终仍需人工审查**

---

## 一、能力边界

### ✅ 能做什么

| 类别 | 工具 | 说明 |
|---|---|---|
| **会话管理** | `nx_status` `nx_session` `nx_open` `nx_new` `nx_close` `nx_info` `nx_save` | 查看/启动/重启 NX 会话，打开 .prt/.step/.iges，新建零件，关闭已加载零件（清理后更快），查看信息，保存 |
| **测量** | `nx_measure` `nx_faces` | 体积、面积、质量、包围盒、质心；面列表（面积 + 中心点） |
| **实体建模** | `nx_primitive` `nx_extrude` `nx_revolve` `nx_polygon` | 长方体/圆柱/圆锥/球体，拉伸轮廓，旋转轮廓 |
| **齿轮建模** | `nx_gear` | **不依赖 GC 工具箱**的渐开线圆柱齿轮：外直齿 / 外斜齿 / 内直齿 / 内斜齿 / 人字齿（渐开线数学齿廓 + 样条拉伸/放样/布尔） |
| **曲线曲面** | `nx_curve` `nx_surface` | 直线/圆弧/圆/样条曲线；通过截面放样、网格曲面、拉伸曲面 |
| **基准与草图** | `nx_datum` `nx_sketch` | 基准平面/轴/点；矩形/圆/直线/多段线草图（自动约束），可直接拉伸/切除 |
| **布尔与细化** | `nx_boolean` `nx_fillet` `nx_chamfer` `nx_hole` `nx_thread` `nx_shell` | 合并/切除/相交，圆角，倒角，真实 NX 孔特征，内螺纹（符号+详细），抽壳 |
| **变换与阵列** | `nx_transform` `nx_pattern` `nx_expression` | 移动/旋转/镜像，线性/环形阵列，读写参数表达式 |
| **工程图纸** | `nx_drawing` `nx_pdf` `nx_dimension` `nx_annotate` | 自动投影视图（**只出能标全尺寸的最少数量**：板件 2 个、回转件 2 个）+ 图纸，导出 PDF，原生尺寸标注（读数随模型联动）。装了 `gb-drawing-kit` 且有 OCP python 时自动改走 kit 出图（见 2.9） |
| **制图补充** | `nx_section_view` `nx_detail_view` `nx_note` | 剖视图（指定剖切线），局部放大图（圆形区域 + 比例），文字注释（自动选中文字体） |
| **BOM 与批量出图** | `nx_bom_table` `nx_batch_drawings` | 在图纸上画明细表（自绘表格线 + 每格注释），逐件 A3 图纸 + PDF；代号/名称可用 `labels` 覆盖 |
| **格式导出** | `nx_export` | STEP / IGES / STL（等待 NX 异步翻译器完成） |
| **装配** | `nx_assembly_add/move/fix/mate/list/gap` | 插入组件、定位、约束、最小间隙检查 |
| **组件操作** | `nx_component_pattern` `nx_component_op` `nx_explode` | 组件阵列、替换/抑制/删除、爆炸图（真实位移，可还原） |
| **装配清单** | `nx_assembly_bom` `nx_assembly_clearance` | 按零件号汇总 BOM（数量/体积/质量，可导 CSV），逐对间隙矩阵（`interference` 干涉 / `touching` 贴合 / `clearance` 间隙由 NX 内核 `UF_MODL_check_interference` 判定，并给出最小距离） |
| **图层与引用集** | `nx_layers` `nx_refset` | 图层状态管理，移动实体到图层；引用集列表/创建/删除 |
| **有限元** | `nx_fea_spec` `nx_fea_solve` `nx_fea_solid` | NX Nastran 悬臂梁快速校核（SOL 101）；真实几何 FE（体素/铺面网格，力/压力/力矩/重力/离心，静力/模态，挠度 + Von Mises 云图） |
| **曲面闭环** | `nx_surface_sew` `nx_thicken` `nx_surface_trim_extend` `nx_surface_nside` | 曲面缝合、加厚成实体、修剪延伸、N 边补面 |
| **同步建模** | `nx_sync_face` `nx_sync_region` | 无草图改面：平移 / 偏置 / 拉出 / 改圆柱直径；删面并自动愈合 |
| **制图标注** | `nx_dimension` `nx_gdt` `nx_balloon` `nx_surface_finish` `nx_centerline` | 原生尺寸（读数随模型联动）、形位公差框、序号气球、表面粗糙度、中心标记 |
| **图框与标题栏** | `nx_drawing_frame` | 在图纸上画真实 GB 图框 + 标题栏（含中文），会随 PDF 打印 |
| **运动仿真** | `nx_motion_open` `nx_motion_status` `nx_motion_solve` `nx_motion_frames` `nx_motion_report` | 打开 .sim 运动模型，求解 NX Motion，采样各连杆位姿（JSON/CSV），出轨迹图 PNG + 动画 GIF |
| **孔型与管路** | `nx_hole`（`type`）、`nx_tube` | 沉头孔 / 锥沉头孔；沿路径生成实心或空心管道 |
| **筋 / 特征阵列 / 坐标系** | `nx_rib` `nx_pattern_feature` `nx_csys` | 轮廓筋、线性特征阵列、基准坐标系 |
| **底层逃生舱** | `nx_python` | 在 NX 会话内执行任意 NXOpen Python 代码 |

**单位统一**：mm / 度 / kg。

### ❌ 不能做什么（已知限制）

| 限制 | 原因 | 替代方案 |
|---|---|---|
| DXF / DWG 导出 | NX 批处理翻译器挂起 | 用 STEP / IGES / STL |
| `nx_annotate` 自动标注 | 只认已有 PMI，普通实体没有 PMI | 用 `nx_dimension` 打原生尺寸 |
| 草图约束尺寸 | NXOpen `CreateDimension` 未打通 | 用 `nx_expression` 驱动参数 |
| 隐藏线 | 批处理无隐藏线消除 | 用 `nx_section_view` 剖视展示内部 |
| 局部放大图内容为空 | 批处理无缩放渲染 | 用剖视图替代 |
| 模板图框（`nx_drawing` 的 template） | 模板图框不随 PDF 输出 | 用 `nx_drawing_frame` 画真实 GB 图框 + 标题栏 |
| 外螺纹（螺柱/凸台） | `NX_Thread_Standard.xml` 只有 `ThreadedHole` 行，缺 `ThreadedShaft` 数据；`external:true` 的参数已接，但提交失败 | 内螺纹完全可用 |
| 直纹面 / 扫掠 / 投影 / 相交 / 回转曲面 | NXOpen 提交即报错 | 用 `through_curves` / `mesh` / `extrude` 替代 |
| 装配体直接导 STEP 前未保存 | 翻译器读磁盘文件 | 先 `nx_save`（STL / IGES 直接走组件实体，不用存） |
| `nx_fillet` 重叠圆角 | NX 拒绝重叠倒角 | 分批选边圆角 |
| 拔模（Draft） | `CreateDraftBuilder` 提交报内存访问违规 | 用 `nx_extrude` 的 `draft` 参数 |
| 面替换（Replace Face） | 会让 NX 批处理会话挂死 | 用 `nx_sync_region` 删面愈合 |
| 特征阵列残留 | 阵列后留下 0 体积 sheet body | 导出时用 `bodies` 指定实体索引 |
| 装配求解器自动移动组件 | NX 批处理仅注册约束不求解 | 用 `nx_assembly_move` 手动定位 |
| 删除图纸上的注释与尺寸 | `AnnotationManager` 不可迭代、无计数方法，`part.FindObject(tag)` 返回空 | 改图走「新建图页 → 重画 → 删旧页」；明细表按记录的 `DSH_NX_BOM_REGION` 区域删除 |
| `nx_drawing` 往已有视图的页上画 | 会破坏该页已有视图的比例（实测 0.19 → 0.004） | 现在目标页非空会自动新开一张同尺寸空页；也可先用 `nx_sheet_delete` 删掉旧页 |
| 明细表列宽上限 | 自适应只在 180 mm 总宽内重分配，不撑大表格 | 条目过长时优先用 `labels` 换成短代号，或传 `columns` 减少列数 |
| 真正共形网格 | 需 Simcenter 网格器 | 用 `draped` 网格（体积误差 −0.9%，孔壁仍为体素形状） |
| 粗网格体积偏差 | `elementSize` 默认取最大尺寸/40；20 mm 厚的板取 8 mm 时体积少算 **−4.8%**（实测 169674.7 vs 178174.4 mm³） | 厚度方向至少铺 3 层单元，即 `elementSize ≤ 板厚/3`，再逐步加密看结果收敛 |
| Nastran 默认内存 14 GB | 桌面机不足 | 已改用 `mem=2000mb` |

---

## 二、使用说明

### 2.1 安装

```bash
# 方式一：npm（推荐）
pnpm add @aaz111/dsh-nx

# 方式二：从 Release 下载 zip 解压后安装
pnpm add file:<解压目录>/dsh-nx
```

> **包名说明**：本插件的 npm 包名是 `@aaz111/dsh-nx`，不是 `dsh-nx` ——
> npm 上的 `dsh-nx` 是另一个作者的包，与本项目无关。GitHub 仓库仍是
> [github.com/aaz111/dsh-nx](https://github.com/aaz111/dsh-nx)。

**DSH 版本支持**：`engines.dsh` 为 `>=0.1.0-rc.7`；`@deepseek-ai/dsh-tools` 的 peer 覆盖 0.0.x / 0.1.x / 0.2.x，并单列 `>=0.2.2-rc.1 <0.3.0-0` 一档以容纳 0.2.2-rc.* 这类预发布。DSH 判定插件兼容性时**优先看 `engines.dsh`，有它时 peer 不参与**；插件市场卡片会把两条取交集，因此 `dsh-tools` peer 的上界决定卡片是否标红。若卡片仍显示红色但 `engines.dsh` 已满足，可直接从 GitHub 安装，或用 `dsh plugin allow-version @aaz111/dsh-nx@1.4.2 <运行时版本>` 放行该精确版本对。

**前提**：本地已安装 Siemens NX。安装路径由 `nxHome` 配置项或 `UGII_BASE_DIR` 环境变量指定；两者都不给时自动探测：先校验 `UGII_BASE_DIR` 确实是 NX 根，再扫常见 Siemens 目录及其两层子目录，最后扫所有存在盘符根（A:–Z:）的一层子目录，取第一个带 `NXBIN\run_journal.exe` 的目录。FE 工具额外需要 `simulation` / `nastran` 许可证。

### 2.2 命令行工具

直接对 AI 说出需求即可，插件会自动选择工具。也可以显式调用：

```
nx_status          # 查看 NX 会话状态
nx_open            # 打开零件文件
nx_new             # 新建 mm 零件
nx_measure         # 测量体积/面积/质量/包围盒
nx_primitive       # 创建基本体
nx_extrude         # 拉伸轮廓
nx_gear            # 无 GC 渐开线齿轮（直齿/斜齿/内齿/人字齿）
nx_boolean         # 布尔运算
nx_export          # 导出 STEP/IGES/STL
nx_drawing         # 创建图纸（自动投影视图）
nx_pdf             # 导出 PDF
nx_section_view    # 创建剖视图
nx_detail_view     # 创建局部放大图
nx_note            # 添加文字注释
nx_bom_table       # 在图纸上画明细表
nx_batch_drawings  # 批量出图（逐件 A3 + PDF）
nx_fea_solid       # 真实几何有限元分析
nx_drawing_frame   # 画 GB 图框 + 标题栏
nx_gdt             # 形位公差框
nx_balloon         # 序号气球
nx_surface_finish  # 表面粗糙度
nx_centerline      # 中心标记
nx_dimension       # 原生尺寸标注
nx_sync_face       # 同步建模改面（move/offset/pull/resize）
nx_sync_region     # 同步建模删面愈合
nx_surface_sew     # 曲面缝合
nx_thicken         # 曲面加厚
nx_tube            # 管道
nx_rib             # 轮廓筋
nx_pattern_feature # 特征阵列
nx_csys            # 基准坐标系
nx_python          # 执行 NXOpen Python 代码
```

> **性能提示**：NX 会话里每个仍是加载状态的零件都会让之后的特征创建变慢（实测连续建 12 件后 P1 直齿从 0.38 s 慢到 1.7 s，清理后回落 0.32 s）。一批零件做完后用 `nx_close`（无参数关闭除当前显示件外的所有零件；有未保存改动的跳过，`force=true` 才强制关）清理；会话卡住或状态累积过多时 `nx_session action=restart` 最彻底。同一 bridge 根目录只允许一个 NX worker（`worker.lock` 独占锁），重启不会留下并行响应请求的旧进程。

> **多 worker 会话（并发上限 16）**：所有 `nx_*` 工具都可带 `session` 参数（0–15，默认 0）。每个 session 是一个独立的 NX 进程（自己的当前零件与已加载零件；独立 bridge 目录 `~/.dsh-nx/bridge-s<N>`、独立输出子目录 `session-<N>`）；不同 session 并行执行（工具并发安全已放开；同一 session 内仍排队），最多 16 个并发。`nx_session action=list` 看全部、`nx_session action=stop session=N` 关一个、`action=stopall` 全关；不带 `session` 时一律是 0 号会话（与旧行为一致）。

面板侧边栏的「会话」块同样按会话列出：每次最多显示 3 行（其余滚动），每行带独立的「实时预览」「关闭」按钮，点一行切换当前会话；面板里的打开零件、出图与其它按钮都作用于当前会话。

### 2.3 侧栏面板

在 DeepSeek Harness 侧栏点击 **NX** 图标即可打开工作台面板：

- **会话卡**：NX 进程 ID、版本、已打开零件、运行时长
- **打开零件**：输入路径打开文件，支持中文路径（自动解码 URL 编码）
- **分组操作**：
  - 零件：信息 / 测量 / 面列表 / 图层 / 引用集
  - 出图：建图纸（可选 A4/A3/A2/A1）/ 打印 PDF / 剖视图 / 技术要求
  - 文件：STEP / IGES / STL / 保存
  - 装配：装配清单 / BOM 表（可选中英文 + 七列）/ BOM CSV / 间隙检查 / 爆炸图 / 批量出图
- **上一步结果**：显示最近操作的输出摘要 + 文件链接（点击可预览/打开文件夹）
- **最近产物**：输出目录下的最新文件列表，新文件标绿点
- **出图引擎**：auto / kit / nx 三选一（存 localStorage `dsh-nx.engine`）；选 kit 但未安装时给出 gb-drawing-kit 仓库链接；仅对 `nx_drawing` 与 `nx_batch_drawings` 生效（`nx_pdf` 仍走 NX 内部打印）
- **3D 预览**：点击预览按钮查看 STL 网格渲染（支持剖切滑杆）

### 2.4 配置项

| 配置键 | 默认值 | 说明 |
|---|---|---|
| `panel` | `true` | 设为 `false` 跳过侧栏面板路由 |
| `outputDir` | `~/.dsh-nx/out` | 产物收集目录（也可用 `DSH_NX_OUT` 环境变量指定）|
| `nxHome` | 自动探测 | NX 安装路径（也可用 `UGII_BASE_DIR` 环境变量指定）|

### 2.5 快速上手示例

```
# 1. 新建零件并建模
nx_new → 创建 120×80×20 长方体 → 打孔 → 圆角 → 测量

# 2. 出图纸
nx_drawing（A3）→ nx_section_view → nx_note → nx_pdf

# 3. 装配
nx_assembly_add → nx_assembly_move → nx_assembly_bom → nx_batch_drawings

# 4. 有限元
nx_fea_solid（mesh=draped, loads=pressure+force）→ 查看云图
```

### 2.6 保存 `nx_save` 的返回值

`nx_save` 会回读磁盘上的文件，`saved` 不再只是"调用了 Save"：

| 字段 | 含义 |
|---|---|
| `saved` | 文件确实存在。不在盘上会**直接报错**，不会返回成功 |
| `bytes` / `modified` | 保存后文件的实际大小与修改时间 |
| `dirty` | `part.IsModified()` 的结果；取不到时为 `null` |
| `warning` | 大小与时间戳都没变时出现：若这次确实改过模型，说明写入可能没落盘 |

保存路径与当前零件的路径相同时走 `Save`，不同时走 `SaveAs`。`SaveAs` 本身不覆盖已有文件，所以 `overwrite: true` 会先删除目标文件再保存。

工具输出是**一行**（多行会被工具结果层截成首行，正好丢掉这些证据）：

```
saved E:\...\vt.prt  (61392 B  ·  2026-12-07 21:11:16)  ·  part vt
```

有 `warning` 时同一行带 `⚠`。看到 `bytes` 和 `modified` 就是真写盘了；只看到路径没有括号内容，说明 worker 是旧版。

### 2.7 尺寸标注 `nx_dimension`

在已有图纸上打**原生**尺寸：读数是 NX 真实测量值，改模型后跟着变。
如果只需要制图功能可前往https://github.com/aaz111/nx-draft

```
nx_dimension                                  # 默认标 Top + Front
nx_dimension views=["Top","SX"]               # 指定视图（也接受部分名称）
nx_dimension length=false diameter=true       # 只标直径，不标线性尺寸
nx_dimension count=false                      # 重复孔径不加 "2×" 前缀
nx_dimension step=12 textSize=3.5             # 尺寸线间距 / 文字高度
```

| 参数 | 默认 | 作用 |
| --- | --- | --- |
| `views` | `["Top","Front"]` | 要标注的视图，名称可只给一部分 |
| `length` | `true` | 标总体尺寸和特征位置（横向/纵向线性尺寸） |
| `diameter` | `true` | 每种孔径出一个 Ø 引线（重复的加 `2×`） |
| `count` | `true` | 重复孔径是否加 `2×` 前缀 |
| `step` | `10` | 尺寸线之间的间距，mm |
| `textSize` | `3.5` | 尺寸文字高度，mm |

行为要点：

- **自动避让**：尺寸沿视图四周的走廊分配，按剩余空间排序，不压标题栏、不互相重叠
- **跨视图去重**：同一个 Ø 只在一个视图里标一次
- **直径贴圆**：Ø 引线贴着各自的圆周，同心圆按等角散开，不叠在圆心
- **装配体可用**：内部走 `assembly_bodies()` 遍历组件实体，装配图能像零件图一样标注

返回值里 `skipped` 会列出没能放下的尺寸及原因，不会静默丢尺寸。

### 2.8 明细表 `nx_bom_table`

在图纸上画 GB 明细栏（自绘表格线 + 每格一个 drafting note）。代号与名称默认取零件文件名和组件名，可用 `labels` 覆盖：

```
nx_bom_table                                  # A3 图页，默认六列
nx_bom_table size=A2 rows=19                  # 换图纸尺寸
nx_bom_table labels={"bracket.prt":"SKSJ-Ⅱ-4-03","BRACKET":"支架"}
nx_bom_table columns="no,part,name,qty,material,note,unit,total"
nx_bom_table fixedColumns=true                # 沿用默认列宽，不做自适应
```

`labels` 的键按顺序匹配：先比零件文件名（含扩展名 → 不含扩展名），再比组件名。零件自带 `PART_NO` 属性时，无覆盖就用它替代文件名。

**列宽自适应**：画表前按各列最长内容重算宽度，在固定 180 mm 总宽内重新分配。代号/名称列会被撑宽，序号/数量等数值列按比例让出空间但不低于 12 mm。实测 26 字符的 `40a230_bearing_housing.prt` 会把代号列从 30 mm 撑到 57.9 mm，字号 2.8 完整显示。传 `fixedColumns: true` 可关闭。

**重复调用会替换而非叠加**：上次表格占用的区域记在零件的 `DSH_NX_BOM_REGION` 用户属性里，重画前先删掉区域内的曲线与注释。但图纸注释删不掉这件事有前提——只能删自己按区域记录过的那些，见「已知限制」。

### 2.9 gb-drawing-kit 出图引擎

`nx_drawing` 默认 `engine: auto`：能探测到 `gb-drawing-kit` skill 且有一个装得下 `cadquery-ocp` 的 Python 时，走 kit 出图；否则回退到 NX 内部出图。`engine: kit` 强制走 kit（缺依赖直接报错），`engine: nx` 强制走 NX 内部出图。

```
nx_drawing                  # auto：有 kit 就 kit，没有就 NX
nx_drawing engine=kit       # 强制 kit，缺依赖时报错
nx_drawing engine=nx        # 强制 NX 内部出图
nx_drawing outDir=E:\...    # kit 引擎的输出目录（默认 <bridge out>/kit）
```

**分工**：NX 只导出 STEP（`nx_export`）；视图、GB 图框标题栏、剖面线、标注、审图全部由 kit 的 OCP HLR + `GBDrawingSheet` + `gb_audit` 完成。

**规则仍是 dsh-nx 的**（`kit_rules.py` + `kit_features.py`，两条路共用）：

- **视图要覆盖全部特征，不是固定「最少两个视图」**：`kit_features` 从面级 B-Rep 抽出特征清单 —— 孔组（同位置的多段圆柱合并成沉孔/阶梯孔，再按规格归并成 N× 同规格孔）、T 型槽（槽口 / 槽肩 / 槽底）；`kit_adapt.decide_views` 按「尺寸 + 孔轴方向 + 槽截面方向」贪心选视图。工作台（40a010）因此出 **top + front + left** 三视图：左视给 T 型槽截面，俯视给孔圆。
- **第一角网格布局**（`VIEW_GRID`/`layout_block`/`place_block`）：俯视在主视正下、左视在正右；块按真实视图外包尺寸套图幅（不再拿 bbox 当两视图并排估算）。
- **隐藏线**：有孔/沉孔的零件，俯视/主视带 HIDDEN 层（虚线）—— 底面沉孔必须在俯视里能看见。
- 视图间距 ≥10% 幅宽、20 mm 尺寸走廊、剖切面选在最多内孔处、图幅/比例 1:1 优先照旧。
- **特征标注**：孔组引线（`N×Φd 沉孔ΦD↓h`）、槽口宽与槽深（在截面视图上）、孔组明细表（标题栏上方）；**有槽的复杂件再补全**：俯视总宽、孔位 x/y 坐标开链、T 槽节距链、槽肩宽/肩深、底部凹槽宽深、侧面凹槽宽高与位置、未注圆角 R2.5 技术要求。
- **自动剖视 + 微小结构局部放大**：有槽复杂件自动选剖切位替换视图（条件：剖视 2D 范围与原视图一致 = 仍能完整表达原视图所有尺寸、剖面环 ≤2 不碎；剖切位置线细点画线贯穿视图 + 两端粗短画/投射箭头（方向随视线）+ A—A 名）。**局部放大改为通用「微特征」触发（不写死特征类型）**：候选原子 = 槽（任意六面开口/走向：开口宽/槽深/槽肩宽/槽肩深）+ 小台阶（`detect_steps`：相邻 ledge 面小落差 dz）；`min_dim × 视图比例 < 8 mm`（纸面，`MICRO_FEATURE_PAPER_MM`）即触发；剖视图只取被剖切面切到的原子；2D 聚类 → 同型簇去重 + 对称镜像簇去重（关于视图中心镜像且尺寸同型只放大一处）→ 每簇一张放大图（自动选倍数 `detail_scale`、自动找位置）；`min_dim / 零件同轴总长 > 20%` 的大台阶/主轮廓不算微特征。**局部放大图带统一圆形边框**：细实线圆直径 127.5 mm（Ø170 半径再缩 1/4；图幅短边 ×0.36 封顶），内容按圆内径自适应实际倍数、能落标准档时对齐并把比例文字改为实际值；**多张放大图竖向对齐**（同 x 中心线、间距 14 mm 紧排）。
- **槽识别覆盖六个开口面**（`detect_slots`）：±X/±Y/±Z 任意外表面的断口槽（通槽/T 型槽）与内环盲槽（局部凹槽/槽腔；孔 wire 不算）都能识别；槽走向轴进 `slot_dirs` 决定剖面视向（侧面槽/底面槽同样可触发自动剖视），候选剖切位含槽跨度中点，剖切符号支持竖线/横线与 up/down/left/right 箭头。鞍座（侧面 + 底面盲槽）因此出 `top+front+left` + A—A 剖视。
- **半剖 / 局部剖**（`kit_render` 规则 `section_style`: `full`(默认) | `half` | `local`）：`half` 以视图对称中心线为界，一半外形视图、一半剖视图（中心线绘点画线）；`local` 为外形视图 + 底部盲槽局部剖窗口（每个窗口切在对应槽跨度中心，可不同切深；波浪线围出、窗口内用剖视替换外形）。2D 裁剪支持线段/多边形/HLR 图层（`_clip_line` / `_clip_poly_rect` / `_clip_layers_rect`）。
- **局部剖候选**：底部盲槽 + **沉头孔**（剖切面过孔轴，按纸面尺寸小优先、贪心选不重叠窗口）；半剖/局部剖模式下同样启用自动局部放大（外形特征 + 剖切后暴露的孔/台阶特征都参与判定；外表面特征优先，剖后暴露特征排后）。
- **特征覆盖数**随结果返回：`features.holes / slots / hole_axes / slot_dirs`。
- **螺纹画法（阶段 49~72）**：NX Thread 特征驱动；剖视图内/外螺纹按国标简化（牙顶粗实线 + 牙底细实线 + 终止线；内螺纹剖面线止于牙顶）；轴向视图里螺纹孔为小径粗整圆 + 大径细 3/4 圆；区间按「段直径≈大径」选段、外螺纹 bbox 优先；类型未知的重复记录不生成假外螺纹（阶段 72 修复阀体内螺纹取错整段、掩盖内部特征）。
- **补全标注**：孔位坐标开链、台阶链、直径台阶、孔距链、端视总体尺寸；孔组明细表（螺纹/沉孔/光孔）；小图幅（A4H/A3）尺寸走廊与视图间距自动收紧；孔标注标签与其它视图冲突时自动改放 top 视图上方。
- **装配图**（阶段 60~65）：中心剖视 A—A + 俯视；BOM 明细栏 + 球标（按暴露比分散到各视图、避免正交与交叉）；子件螺纹与局部放大；横板两视图左右并排。

kit 只提供画布、HLR 和审图。

**环境要求**：
- `gb-drawing-kit` skill（默认 `~/.dsh/skills/gb-drawing-kit`，或用 `GB_DRAWING_KIT_HOME` 指定）
- 一个能 `import OCP` 的 Python（venv 里 `pip install "cadquery-ocp>=7.7.2,<7.9.4" ezdxf reportlab pymupdf`），用 `GB_DRAWING_KIT_PYTHON` 指定，或放在 `~/.dsh/skills/gb-drawing-kit/.venv`、`E:\GRAPH\nx_work\*\venv` 等探测路径下

**实测**（2026-12-15，13 件样本）：kit 路径 13/13 全部 `ERROR=0`；NX 内部出图对照 `--strict` 13/13 FAIL（图框压线、字体、中心线）。

**注意**：走 kit 时 NX 里**不建图纸视图**（`nx_info` 看不到 sheet），`nx_dimension` / `nx_pdf` 对这次出图不适用（kit 自己出 PDF）。切回 `engine: nx` 才有 NX 图纸。

### 2.10 渐开线齿轮 `nx_gear`（不依赖 GC 工具箱）

`nx_gear` 用纯 NXOpen 几何生成渐开线圆柱齿轮，不调用 `GCToolsFeatureCollection` / `CylinderGearBuilder`，因此不需要 NX 的 GC 工具箱：

```
nx_gear kind=external_spur module=2 teeth=20 faceWidth=20
nx_gear kind=external_helical module=2 teeth=20 helixAngle=15 faceWidth=25 handedness=right
nx_gear kind=internal_spur module=2 teeth=40 faceWidth=20 outerDiameter=100
nx_gear kind=herringbone module=2 teeth=24 helixAngle=20 faceWidth=30
nx_gear kind=external_spur module=2 teeth=20 profileShift=0.5 method=polyline
nx_gear kind=rack module=2 teeth=16 faceWidth=20 baseThickness=2
nx_gear kind=bevel_spiral module=2.5 teeth=20 coneAngle=45 faceFactor=0.3 helixAngle=35
nx_gear kind=bevel_zerol module=2.5 teeth=20 coneAngle=45 faceFactor=0.3
nx_gear kind=worm module=2 teeth=1 q=10 faceWidth=40
nx_gear kind=worm_wheel module=2 teeth=30 starts=1 q=10 faceWidth=20
nx_gear kind=worm_wheel module=2 teeth=30 starts=1 q=10 faceWidth=20 envelope=false
```

| 参数 | 说明 |
|---|---|
| `kind` | `external_spur`（默认）/ `external_helical` / `internal_spur` / `internal_helical` / `herringbone` / `rack`（直廓齿条）/ `bevel_straight` / `bevel_helical` / `bevel_spiral` / `bevel_zerol`（锥齿轮，相交轴）/ `worm`（蜗杆）/ `worm_wheel`（配套蜗轮，交错轴） |
| `module` / `teeth` | 法向模数 m_n、齿数 z（≥3），必填 |
| `pressureAngle` / `helixAngle` | 法向压力角（默认 20°）、螺旋角（斜齿/人字齿必填） |
| `faceWidth` | 齿宽（默认 20 mm） |
| `handedness` | `right`（右旋，+扭转）/ `left`；`twist` 可直接给全齿宽总扭转角（度） |
| `addendumFactor` / `clearance` / `profileShift` | ha*（1.0）/ c*（0.25）/ 变位系数 x（0） |
| `rootFillet` | 外齿轮齿根 Bezier 过渡（默认 true，按 GC 特征齿根圆角拟合）；false = 径向直连到基圆 |
| `outerDiameter` | 内齿圈外径（默认 齿根圆直径 + 5·m） |
| `baseThickness` | 齿条底板厚度（默认 = m）：根线 y = −(ha*+c*)·m 以下为实心底板，齿顶线 y = +ha*·m |
| `coneAngle` | 锥齿轮分锥角 δ（度，默认 45；δ<90）。相交轴配对时两轮 δ 之和 = 轴交角（如 45+45=90°） |
| `faceFactor` | 锥齿轮齿宽系数 b/R（默认 0.3）；给 `faceWidth` 时直接取齿宽 b |
| `q` | 蜗杆直径系数 q = d1/m（默认 10），分度圆 d1 = q·m |
| `starts` | 蜗轮：配对蜗杆头数 z1（默认 1）；蜗杆自身用 `teeth` 当头数 |
| `throat` | 蜗轮：是否切出喉部（默认 true：毛坯齿顶先抬高 1 个模数到 Ø68，按**圆环体（环面）喉部**削每个齿顶——中面齿顶 Ø64、两侧 Ø68）；false = 普通斜齿圆柱 Ø64 |
| `envelope` | 蜗轮：**滚刀展成包络**（默认 true）——以 ZA 蜗杆（齿顶加间隙）为滚刀，按啮合运动 `ψ=φ·z1/z2` 求每截面扫掠包络，得到与蜗杆共轭的真实齿面；false = 旧的斜齿圆柱近似（involute 齿冠 + 环面喉部） |
| `envelopePoints` / `envelopeSteps` | 展成：每个齿距采样点数（默认 48 → 30 齿共 1440 点/截面）/ 蜗杆一转的 φ 采样步数（默认 240，收敛误差 <0.004 mm） |
| `nSide` / `nTip` / `nRoot` | 渐开线每侧采样（8）/ 齿顶弧（2）/ 齿根弧（3） |
| `sections` | 斜齿/人字齿放样截面数（9） |
| `method` | `auto`（默认：样条，失败回退折线）/ `spline` / `polyline`（折线：齿顶圆精确、面为小平面） |

实现：`python/gear_geom.py`（纯数学：渐开线齿廓、斜齿端面参数 m_t = m_n/cosβ、α_t = atan(tanα_n/cosβ)、扭转率 tanβ/r）→ `python/gear_nx.py`（NXOpen：闭合周期样条或折线 → 拉伸 / 旋转截面放样 / 布尔）。

- 外直齿：齿廓拉伸；外斜齿：沿齿宽逐截面旋转 θ(z)=z·tanβ/r 的放样实体；人字齿：两段反向斜齿放样布尔合并；内齿：外圆柱减齿槽体。
- 齿根过渡：默认 `rootFillet` 为三次 Bezier 过渡（对 GC 特征齿根圆角拟合，m2 z20 与 GC 截面逐点对比：齿侧/齿顶偏差 ≤0.006 mm、齿根区最大 0.135 mm、均方根 0.021 mm）；`rootFillet: false` 为径向直连到基圆（齿根角点处偏差最大 1.28 mm）。
- **样条平滑（消除「锯齿」波纹）**：截面样条前对轮廓做**等弧长重采样**（`gear_geom.resample_closed`，默认间距 0.15 mm → 每截面 ~1500–2000 点），并加密放样截面（斜齿/内斜齿/人字齿 9、锥齿轮 9（弧齿 11）、蜗轮展成 17、蜗杆 52）。原做法直接对稀疏且不等距的采样点（齿侧 8 点、齿顶 2 点、根弧 3 点）做周期三次样条插值，节点疏密不均 + 角点造成过冲/振铃：实测 P1 直齿样条对解析齿形最大偏差 0.105 mm、波纹 0.071 mm；等弧长重采样后 0.021 mm / 0.018 mm（STEP 曲线逐点评估），齿顶过冲消除（bbox 44.14→44.00），锥齿轮 bbox 55.17→55.00、体积 10561.3（解析 10562）；C4 展成蜗轮截面偏差 rms 0.021→0.015、max 0.124→0.073。`method:"polyline"` 不重采样（保持精确折线）；齿条始终折线；蜗杆由折线截面改为等弧长重采样样条（齿顶弧 24 点基础上平滑，无 V 形凹陷）。
- **两种光滑化路线（A/B 实测）**：① **最小二乘极点 ByPoles 样条**（`_FIT=True`，截面按等弧长 0.4 mm 拟合成少量极点、周期三次 B 样条，`gear_geom.fit_closed_bspline` + `gear_nx._spline_closed_poles`）：无插值振铃、控制点少——P1 0.9–2 s、C4 展成 15.4 s（干净会话；同一会话连续构建会慢到 ~70 s），C4 rmax 34.09；② **分段截面 `method:"multi"`**（默认用于渐开线/锥齿家族：外直/外斜/内直/内斜/人字/交错轴斜齿/锥齿轮）：在尖角处把轮廓拆成多段（直线/圆弧/每段齿侧样条），多段拼成闭合截面（`_multi_section`），无单条样条穿过尖角——P1 0.4–2 s、P3 4–8 s、P5 3.6 s、B1 20 s；bbox 精确（P1 44.00、P2 84.00、B 55.00）、P1 STEP 曲线 max 误差 0.022 mm；但复杂轮廓（展成蜗轮）较慢（41.7 s）且端部过冲更大（bbox 68.25）。`method` 可选：`auto`（默认，按规则自动）/ `multi`（分段）/ `fit`（ByPoles 极点拟合）/ `spline`（过点插值）/ `polyline`（折线）。两套整批对照已生成：`E:\GRAPH\nx_work\gears_20261228\类别验证_fit\`（全部 fit）与 `类别验证_multi\`（全部 multi），对照表见同目录 `方案A_fit_vs_方案B_multi_对照.md`。`auto` 默认分工：除蜗轮（fit，ByPoles）外全部用 `multi`（含蜗杆：蜗杆轮廓只有 4 个尖角 → 4 段光滑样条，截面 `ceil(turns*10)+1`=65，实测 5.1 s、bbox 24.07×24.07×40、STL rmax 12.045）；蜗轮 fit 尖角倒圆 R0.42（`_CORNER_R*1.4`），C4 15.1 s、68.08×68.07×18。全部 16 件已按此重建（P1–P8、B1–B4、C1–C4）。
- 样条面在齿顶/齿根角点略圆滑（齿顶圆约 +0.14 mm，如 44 → 44.14），体积偏差 <0.1%；要精确齿顶圆用 `method: "polyline"`（齿廓面积×齿宽与 GC 体积差 ≤0.2%）。
- **截面样条去点（2026-12-29 提速）**：`method:"multi"` 分段样条在创建 NX 前对每段做 RDP 简化（`gear_geom.simplify_open`，弦高容差 0.01 mm，`gear_nx._PIECE_TOL`），NX 过点样条的点数降到原先的 46%（蜗杆 248→116）～78%（渐开线族）；蜗杆构建同会话 A/B 4.58/5.18 → 2.51/2.89 s，体积 12666.3546→12666.3451（−0.00007%）、bbox 差 <1e-6 mm；其它齿轮体积变化 ≤0.006%（内齿、蜗轮不变）。`fit`/`polyline` 路径不受影响。
- **样条创建走 UF API（2026-12-29 提速）**：`gear_nx._uf_spline` 用 `UFSession.Curve.CreateSplineThruPts` 直接建插值样条（不再逐点建 NX Point、不再提交样条特征）：12 点样条约 4.2 ms → 0.04 ms。`_open_spline`（multi 分段）与 `_spline_closed_poles`（蜗轮 ByPoles 曲线按每极点 4 点采样后重建，首点重复+端点斜率保持周期切线）都改走它；12 件整批 117.0 → 26.0 s（4.5×），体积漂移 ≤0.006%，bbox 仅 C2 蜗轮 X 向由 68.065 变 67.999（ByPoles 过冲消失、更贴采样多边形）。要点：`SlopeType`/`CrvatrType` 必须用 `-1`（0 会被当 AUTO 报 Illegal Spline data）；周期样条（periodicity=1）的 UF 参数校验在 2512 上不稳定，闭曲线改用首点重复的非周期插值。
- **齿条（`kind: "rack"`）**：直廓齿条（直线齿侧、压力角 α、齿顶/齿根平顶），齿顶线 y=+ha*·m、根线 y=−(ha*+c*)·m、底板厚 `baseThickness`（默认 m），p=πm、L=z·p、齿厚 πm/2+2x·m·tanα；齿条全为直线段，固定用折线截面（样条会在长直边过冲）；无齿根圆角。
- **锥齿轮（`kind: "bevel_straight" | "bevel_helical"`，相交轴）**：非 GC 的 Tredgold 近似——当量齿数 `z_v = round(z/cosδ)` 的渐开线齿形，沿轴线用等比缩小模数的平面截面放样（`m(z)=m·z/z_big`，z 从大端 `R·cosδ` 到小端 `(R−b)/R`）；大端 d=m·z、R=r/sinδ、b=Φ_R·R，齿顶 Ø=d+2ha·cosδ、齿根 Ø=d−2hf·cosδ；斜齿锥齿轮再按 `ψ=tanβ·b/r_mid` 逐截面扭转。属近似（非球面渐开线/展成齿面），样条齿顶约 +0.8 mm；`method:"polyline"` 可去掉过冲（面为小平面）。
- **弧齿 / 零度弧齿锥齿轮（`bevel_spiral` / `bevel_zerol`）**：在锥齿轮平面截面放样基础上，按圆弧齿线（半径 ρ = R−b/2）逐截面旋转：`β(s)=hand·(β_m+(s−s_m)/ρ)`、`φ=∫tan β(s)/(s·sinδ) ds`（沿锥距 s，大端→小端）；`helixAngle` 为齿宽中点螺旋角 β_m（弧齿必填，如 35°；零度弧齿 β_m=0，中段弯曲、两端净扭角≈0）。右旋为正、左旋镜像。
- **蜗杆（`kind: "worm"`，交错轴）**：ZA 阿基米德蜗杆近似——横截面单齿瓣（轴向齿厚 `t(ρ)=πm/2+2(r−ρ)tanα`，横截面半角 `π·t/p`），沿轴按 `θ(z)=2π·z/lead` 扭转放样（`lead=z1·πm`）；`teeth` = 头数 z1（≥1），`q` = 直径系数，`faceWidth` = 蜗杆长度（默认 40）。横截面齿顶弧宽（±48°）需 24 等分，且**强制用折线截面**（样条穿过稀疏齿顶点会在齿顶中间凹成 V 形）。m2 z1=1 q10 L40：导程 6.283、导程角 5.711°、齿顶 Ø24、齿根 Ø15、体积 12637.9 mm³（解析截面 317.01 mm²×40 ≈ 12680，−0.34%）、bbox 24.09×24.09×40、80 点/截面。
- **配套蜗轮（`kind: "worm_wheel"`，交错轴 90°）**：与 ZA 蜗杆配对。端面模数 m、齿数 z2=`teeth`、`d1=q·m`、`d2=m·z2`、中心距 `a=(d1+d2)/2`、`β2 = 蜗杆导程角 atan(z1/q)`（同旋向）。
  - **滚刀展成包络（`envelope: true`，默认）**：滚刀 = ZA 蜗杆齿顶加间隙（`r_a_hob = r + (ha+c)·m = 12.5`，`r_f_hob = r − (ha+c)·m = 7.5`）；蜗杆转 φ 时蜗轮转 `ψ=φ·z1/z2`，在固定平面 Z=z 内滚刀截面（由螺旋面参数方程 `α=π−asin(d/ρ), X=(α−ψ_profile−φ)/k, Y=a+ρ·cos α`）平移 `−φ/k` 并绕轮轴转 `−ψ`；轮齿 = 毛坯（喉部圆环面齿顶：中面 Ø64、两端 Ø68）减去该扫掠并集。截面取径向最外材料半径 `r(θ)`：未切为 `r_tip(z)`，被切则在 `[r_f2, r_tip]` 二分求边界（移除区沿射线单调）；一个啮合周期（φ=0..2π）只切一个齿距（12°），按 30 齿旋转对称复制 → 1440 点/截面、13 截面样条放样。得到**与蜗杆共轭的齿面**（不再是假设的渐开线圆柱齿形）。
  - **旧近似（`envelope: false`）**：斜齿圆柱（`m_n=m·cosβ2`、`α_n=atan(tanα·cosβ2)`、齿宽扭转 `tanβ2·b/r2`）+ `raise_crest` 抬高齿顶 + 环面喉部 `clamp_radius`（`r_tip(z)=a−√(r_throat²−(z−b/2)²)`，`r_throat=r_f1+c·m=r1−ha=8.0`）。
  - 实测（m2 z2=30 q10 z1=1，b=20）：d2=60、a=40、β2=5.711°；展成后 **体积 61781.6 mm³**、bbox 68.33×68.37×20、13 截面 × 1440 点；中面（z=10）齿根 27.50、齿顶 32.00 = 喉圆 Ø64，节圆齿厚 **3.142 mm = πm/2**（与滚刀节圆齿厚共轭），截面积 2814 mm²；端面（z=0）仅能切到 r=32.54（滚刀外径 √(12.5²−10²) 限制），外径 Ø68 保留、成浅槽（30 个，齿不全，因 b=20 > 0.75·d_a1=18 推荐有效齿宽）；齿顶扭转 ≈ +3.9°（右旋 ✓）；纯 Python 截面梯形积分 61817.1 vs NX 实测 61781.6（−0.06%）；STL 切片 vs 展成截面 rms 0.021–0.050 mm（样条圆角/网格离散）。预览 `E:\\GRAPH\\nx_work\\gears_20261228\\类别验证\\C4_worm_wheel_envelope.png`、`C4_worm_wheel_slices.png`。
- 啮合（`EngageGear`）、准双曲面锥齿轮不在 `nx_gear` 范围（需自建或用旧版 DLL；参见 `E:\\GRAPH\\nx_work\\gears_20261228\\无GC渐开线齿轮验证记录.md`）。

---

## 三、安全说明

通用安全扫描器会把本插件标出若干项。它们全部是本机行为：插件不访问外网、不收集数据、不上传任何文件。逐条对应如下：

| 扫描项 | 实际行为 | 能否关闭 |
|---|---|---|
| 执行动态代码（exec） | nx_python 工具在 NX 进程内执行调用方给的 NXOpen Python，是插件唯一执行外部代码的入口 | 设 DSH_NX_ALLOW_PYTHON=0 后该工具直接拒绝 |
| child_process 调 taskkill | 只用于结束本插件自己启动的 NX worker 进程树 | 不可关 |
| child_process 启动 run_journal.exe | 启动 NX 自带的 NXBIN 目录下的 run_journal.exe 运行 nxworker.py，这是与 NX 通信的唯一方式 | 不可关 |
| 文件系统写入 | 向 .dsh-nx/bridge 下的 req 与 resp 目录写 JSON 请求、响应（文件队列协议） | 不可关 |
| fetch | 侧栏面板在浏览器与 DSH 本机服务之间请求 state 与 action 两个端点，不指向外网 | 不可关 |
| process.env 读取 | 读 UGII_BASE_DIR、DSH_NX_OUT、NXBRIDGE_* 等路径，并传给 worker | 不可关 |

收紧方式：

1. 不需要跑任意 Python 时，在启动 DSH 前设环境变量 DSH_NX_ALLOW_PYTHON=0；
2. 只需要只读能力时，用 panel: false 关掉侧栏面板。

## 四、免责声明

**AI生成警告！！！！！不能保证完全准确，任何功能都是，所有输出均要人工复核才能下一步。**

1. **本插件是第三方工具**，非 Siemens 官方产品。NXOpen API 的行为可能随 NX 版本更新而变化，本插件仅在 **NX 2512** 上测试通过，其他版本未经验证。

2. **模型数据安全**：本插件通过后台 NX 会话操作零件文件。请在使用前**备份原始文件**。插件不会主动保存文件（除非显式调用 `nx_save`），但异常中断可能导致未保存的更改丢失。

3. **有限元结果仅供参考**：`nx_fea_solid` 使用体素/铺面网格近似几何，结果精度受网格密度和边界条件简化影响。**不得直接用于工程设计决策或安全认证**，重要结构请使用 Simcenter / ANSYS 等专业 FE 软件复核。

4. **导出文件格式兼容性**：STEP / IGES 导出遵循 ISO 标准，但不同 CAD 软件对格式的解释可能存在差异。请在目标软件中验证导入结果。

5. **第三方依赖**：FE 工具依赖 NX Nastran 求解器（需 `simulation` / `nastran` 许可证）。无许可证时 FE 相关工具将报错，但不影响其他功能。

6. **使用风险**：本插件按 MIT 许可证提供，**不附带任何明示或暗示的担保**。使用本插件产生的任何直接或间接损失（包括但不限于数据丢失、模型损坏、生产延误），作者不承担任何责任。

7. **开源组件**：本插件使用了 LibreOffice Kit（文档渲染）、numpy、Pillow（云图绘制）等开源组件，各自遵循其原始许可证。



> **License**: MIT

## 五、版本记录

| 版本 | 日期 | 主要内容 |
|---|---|---|
| 1.4.2 | 2027-01-01 | 多 worker 会话（NxPool，session 0–15，并发上限 16）：所有 nx_* 工具带 session 参数、不同会话并行、nx_session action=list/stopall；侧边栏 NX 工作台多会话——会话列表最多 3 行+滚动、每会话独立实时预览/关闭；共 2 项新增 |
| 1.3.6 | 2026-12-29 | 新增无 GC 工具箱齿轮建模 nx_gear（渐开线/斜齿/内齿/人字齿/齿条/锥齿/蜗杆/展成蜗轮 12 类）；新增 nx_close 会话零件清理；性能优化（NX worker 单实例锁、齿轮截面 RDP 去点、UF 样条创建，12 件整批 117.0→26.0 s）；修复装配间隙检查的干涉判定（改用 UF_MODL_check_interference，甘蔗收割机装配查出 2 对干涉）；共 6 项新增/修复 |
| 1.2.101 | 2026-12-26 | 新增 gb-drawing-kit 出图引擎（规则驱动的视图/剖视/局部放大/标注/审图）；阶段 37~72 制图规则与修复（螺纹简化画法、半剖/局部剖、装配图与球标、补全标注、孔组明细表、A4H 小图幅、阀体内螺纹区间与剖面环修复等），共 101 项新增/修复 |
| 1.1.4 | 2026-12-07 | 图纸安全、明细表与保存证据，11 项实机验证修复 |
| 1.0.10 | 2026-11-26 | 首个以 `@aaz111/dsh-nx` 发布到 npm 的版本 |

完整记录见 [CHANGELOG.md](CHANGELOG.md)。
