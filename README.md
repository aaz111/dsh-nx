# dsh-nx

**Siemens NX 插件 · DeepSeek Harness 侧栏工作台**

**当前版本：1.0.10** · npm 包名 `@aaz111/dsh-nx`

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
| **会话管理** | `nx_status` `nx_session` `nx_open` `nx_new` `nx_info` `nx_save` | 查看/启动/重启 NX 会话，打开 .prt/.step/.iges，新建零件，查看信息，保存 |
| **测量** | `nx_measure` `nx_faces` | 体积、面积、质量、包围盒、质心；面列表（面积 + 中心点） |
| **实体建模** | `nx_primitive` `nx_extrude` `nx_revolve` `nx_polygon` | 长方体/圆柱/圆锥/球体，拉伸轮廓，旋转轮廓 |
| **曲线曲面** | `nx_curve` `nx_surface` | 直线/圆弧/圆/样条曲线；通过截面放样、网格曲面、拉伸曲面 |
| **基准与草图** | `nx_datum` `nx_sketch` | 基准平面/轴/点；矩形/圆/直线/多段线草图（自动约束），可直接拉伸/切除 |
| **布尔与细化** | `nx_boolean` `nx_fillet` `nx_chamfer` `nx_hole` `nx_thread` `nx_shell` | 合并/切除/相交，圆角，倒角，真实 NX 孔特征，内螺纹（符号+详细），抽壳 |
| **变换与阵列** | `nx_transform` `nx_pattern` `nx_expression` | 移动/旋转/镜像，线性/环形阵列，读写参数表达式 |
| **工程图纸** | `nx_drawing` `nx_pdf` `nx_dimension` `nx_annotate` | 自动投影视图（**只出能标全尺寸的最少数量**：板件 2 个、回转件 2 个）+ 图纸，导出 PDF，原生尺寸标注（读数随模型联动） |
| **制图补充** | `nx_section_view` `nx_detail_view` `nx_note` | 剖视图（指定剖切线），局部放大图（圆形区域 + 比例），文字注释（自动选中文字体） |
| **BOM 与批量出图** | `nx_bom_table` `nx_batch_drawings` | 在图纸上画明细表（自绘表格线 + 每格注释），逐件 A3 图纸 + PDF；代号/名称可用 `labels` 覆盖 |
| **格式导出** | `nx_export` | STEP / IGES / STL（等待 NX 异步翻译器完成） |
| **装配** | `nx_assembly_add/move/fix/mate/list/gap` | 插入组件、定位、约束、最小间隙检查 |
| **组件操作** | `nx_component_pattern` `nx_component_op` `nx_explode` | 组件阵列、替换/抑制/删除、爆炸图（真实位移，可还原） |
| **装配清单** | `nx_assembly_bom` `nx_assembly_clearance` | 按零件号汇总 BOM（数量/体积/质量，可导 CSV），逐对间隙矩阵（`touching` 贴合与 `interference` 干涉分开，干涉靠共享体积判定） |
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

截图展示：
<img width="452" height="316" alt="image" src="https://github.com/user-attachments/assets/655cc60f-f310-4f09-995a-663c939b5310" />
<img width="671" height="363" alt="image" src="https://github.com/user-attachments/assets/4566a7c7-e2eb-4d96-bbcc-a4b77a86bb26" />


<img width="288" height="302" alt="image" src="https://github.com/user-attachments/assets/6c36851b-db2b-464f-803e-d946a3fd3153" />
<img width="299" height="267" alt="image" src="https://github.com/user-attachments/assets/129b7654-8a0a-4c68-9a7b-c475eff26a83" />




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

**DSH 版本支持**：`engines.dsh` 为 `>=0.1.0-rc.7`；`@deepseek-ai/dsh-tools` 的 peer 覆盖 0.0.x / 0.1.x / 0.2.x，并单列 `>=0.2.2-rc.1 <0.3.0-0` 一档以容纳 0.2.2-rc.* 这类预发布。DSH 判定插件兼容性时**优先看 `engines.dsh`，有它时 peer 不参与**；插件市场卡片会把两条取交集，因此 `dsh-tools` peer 的上界决定卡片是否标红。若卡片仍显示红色但 `engines.dsh` 已满足，可直接从 GitHub 安装，或用 `dsh plugin allow-version @aaz111/dsh-nx@1.0.10 <运行时版本>` 放行该精确版本对。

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

**AI生成警告！！！！！**不能保证完全准确，任何功能都是，所有输出均要人工复核才能下一步。

1. **本插件是第三方工具**，非 Siemens 官方产品。NXOpen API 的行为可能随 NX 版本更新而变化，本插件仅在 **NX 2512** 上测试通过，其他版本未经验证。

2. **模型数据安全**：本插件通过后台 NX 会话操作零件文件。请在使用前**备份原始文件**。插件不会主动保存文件（除非显式调用 `nx_save`），但异常中断可能导致未保存的更改丢失。

3. **有限元结果仅供参考**：`nx_fea_solid` 使用体素/铺面网格近似几何，结果精度受网格密度和边界条件简化影响。**不得直接用于工程设计决策或安全认证**，重要结构请使用 Simcenter / ANSYS 等专业 FE 软件复核。

4. **导出文件格式兼容性**：STEP / IGES 导出遵循 ISO 标准，但不同 CAD 软件对格式的解释可能存在差异。请在目标软件中验证导入结果。

5. **第三方依赖**：FE 工具依赖 NX Nastran 求解器（需 `simulation` / `nastran` 许可证）。无许可证时 FE 相关工具将报错，但不影响其他功能。

6. **使用风险**：本插件按 MIT 许可证提供，**不附带任何明示或暗示的担保**。使用本插件产生的任何直接或间接损失（包括但不限于数据丢失、模型损坏、生产延误），作者不承担任何责任。

7. **开源组件**：本插件使用了 LibreOffice Kit（文档渲染）、numpy、Pillow（云图绘制）等开源组件，各自遵循其原始许可证。



> **License**: MIT  

