# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 格式，版本号遵循语义化版本。

## [1.4.2] - 2027-01-01

### 新增 · 侧边栏 NX 工作台多会话适配（2027-01-01）

- 「会话」块改为可滚动的会话列表（每行 40px，最多同时露出 3 行，其余纵向滚动；运行中的排前）：每行状态点 + 会话号 + pid/空闲，并自带「实时预览」「关闭」按钮；点一行切换“当前会话”，面板的状态查询、打开零件与全部按钮操作都带该 session。
- 「实时预览」按钮从标题栏移入每个会话行；预览页 `/dsh-nx/live3d/?session=N`、`/dsh-nx/live3d/mesh?session=N`、`/live3d/quality?session=N` 按会话取各自 work part 的网格（preview.js 每 session 独立 state/输出文件，preview.html 把 session 带进请求）。
- 面板路由 /dsh-nx/state、/action、/open、/session/stop 都接受 session（0–15，越界 400）；state 返回 session、maxSessions、sessions[] 与所选会话的 bridge/probe。
- 新增 tests/test-panel-sessions.mjs（13 项断言：state 按 session、probe 带 session、action/open 带 session、stop 按 session、越界 400）；test-client-id/load/schema 全过；页面实测截图：会话 0 运行中、1/2 空闲，三行露出+滚动条，每行有实时预览/关闭。

### 新增 · 多 worker 会话（并发上限 16）

- `lib/bridge.js` 新增 `NxPool`：session 0 = 原来的 `~/.dsh-nx/bridge`（输出 `~/.dsh-nx/out`），session i≥1 用 `<root>-s<i>` 与 `<out>/session-<i>`；每个 session 一个独立 `NxBridge`/NX 进程，各自 work part 与已加载零件；`normalizeSession` 硬校验 0–15（越界报错）；`stop()` 不带 session 时停全部。
- `lib/index.js` 改用 `NxPool`（`maxSessions` 配置项，默认 16）。
- `lib/tools.js`：所有 nx_* 工具自动加可选 `session` 参数；`AsyncLocalStorage` 把 session 透传给 `call(...)`；`isConcurrencySafe` 放开为 true（不同 session 可并行，同一 session 由 bridge 队列串行）；`nx_session` 新增 `action=list` / `stopall`，`status`/`stop`/`restart` 按 session 生效；`nx_status` 渲染带 session。
- `lib/prompt.js` 与 README 加多 worker 会话说明。
- 依据：16 线程（8 核）机上实测 2 session 同时建蜗轮 9.5 s（单 session 8.8 s）；48 session 全成功但吞吐回落（0.46/s），16–40 吞吐平台 ~0.65–0.71/s；故并发上限取 16。

## [1.3.6] - 2026-12-29

### 修复 · 装配间隙检查的干涉判定（2026-12-29）

- 根因：`cmd_assembly_clearance` 的 `pair_overlap_volume` 调 `occurrence.Copy()` —— `FindOccurrence` 返回的是 `NXOpen.Body`，没有 Copy 方法；异常被吞后永远返回 None → 所有距离 0 的配对都被判 `touching`，真正的重叠从不显示为 `interference`。
- 修复：改用 NX 内核 `UF_MODL_check_interference`（`NXOpen.UF.UFSession.Modeling.CheckInterference`：1=干涉 / 2=无 / 3=接触（重合面）），对每个组件对都调用（36 组件 630 对约 0.1 s），按 UF 结果给 `relation`；最小距离仍照旧给出。工具描述与 README 同步更新。
- 实测（小型甘蔗收割机_装配.prt，36 组件 / 45 体 / 630 对）：修复前 `25 touching + 605 clearance + 0 interference`；修复后 **`2 interference`（STEERING↔SEAT、CHUTE↔BASKET）+ `20 touching` + `608 clearance`**。
- 另发现：会话内状态可能不同于磁盘文件（该装配早期会话里 STEERING 在 X=-130，磁盘文件为 -170）——重启后重新打开才与文件一致，报告以磁盘文件为准。

### 性能 · 样条创建改走 UF API、蜗轮 ByPoles 曲线采样重建（2026-12-29 深夜）

- **`gear_nx._uf_spline`**：用 UF `UF_CURVE_create_spline_thru_pts`（Python 里是 `UFSession.Curve.CreateSplineThruPts`）代替 `StudioSplineBuilderEx` 逐点建 NX Point + 提交样条特征。12 点样条 4.2 ms → 0.04 ms（含 Python 侧结构体），且不再往特征树塞节点。要点：`SlopeType`/`CrvatrType` 必须用 `-1`（`UF_CURVE_SLOPE_NONE` / `UF_CURVE_CRVATR_NONE`），0 会被当作 AUTO 并报 `Illegal Spline data`；周期（`periodicity=1`）在 2512 上参数校验不稳定（同参数时成时败），所以闭曲线用「首点重复 + 端点斜率 = 周期切线」的非周期插值。
- **`_open_spline`（`method:"multi"` 分段路径）** 改走 `_uf_spline`（异常回退 StudioSpline）：渐开线族 / 锥齿 / 蜗杆全部受益。
- **`_spline_closed_poles`**：ByPoles 周期 B 样条（数百~千级极点）先由 `gear_geom.sample_closed_bspline` 每极点 4 点采样，再由 UF 插值样条重建（均匀参数）。910 极点的 13 个蜗轮截面 10.5 s → 0.14 s。踩坑：闭曲线用弦长参数会让蜗轮体积 +0.14%、loft 慢 20 倍（`_uf_spline(uniform=True)` 已避开）。
- 12 件整批（同为新会话首跑）**117.012 → 26.008 s（4.5×）**：P1 0.425、P2 0.927、P3 0.214、P4 1.000、P5 2.514、P7 0.046、B1 0.847、B2 1.091、B3 1.297、C1 0.506、C2 8.315、C3 8.826 s。体积漂移 ≤0.006%；bbox 除 C2 的 X 向 68.065→67.999（ByPoles 的过冲消失，新曲线更贴采样多边形）外全部一致。`method:"fit"` / `"spline"` 的 P1（24687.75 / 24688.35）照常。
- 其它路径实测（100×80×20 块）：measure 0.10 s、STL 0.15 s、STEP 16.9 s（NX 翻译器固有）、nx_drawing（nx 引擎）0.68 s；nx_fea_solid（h=5, 1280 element）24.4 s 里 Nastran 20.5 s；kit 引擎本机未安装（gb-drawing-kit skills 目录不存在），未测——这些是 NX/外部求解器开销，未改。

### 性能 · NX 会话与齿轮建模提速（2026-12-29）

- **同一 bridge 根目录只允许一个 NX worker**（`nxworker.py` 的 `main()`）：启动时用 `msvcrt.locking` 对 `worker.lock` 加独占字节锁，抢不到锁的进程直接退出、不写 ready.json。修掉重启后残留两个 worker 同时处理同一 `req/*.json` 的问题（bridge.log 里同一 request id 被处理两次；一次探针的两轮计时 41.6 ms vs 181.2 ms 就是两个进程各做一遍）。修复后重启无重复请求、`run_journal` 只剩一个。
- **新增 `nx_close` 工具 / `close` worker 命令**：加载过的零件越多，后续特征创建越慢（同一会话连续建 12 件后 P1 直齿 0.376→1.715 s，23 件时 3.875 s；关闭其它件后 0.321 s）。无参数关闭除当前显示零件外的所有零件；有未保存改动的零件进 `skipped`，`force: true` 才强关。实测：修改过的 P1 被跳过，`force: true` 才被关闭。
- **齿轮分段截面 RDP 去点**：新增 `gear_geom.simplify_open`（Ramer-Douglas-Peucker，保留端点，去掉的点到弦距离 ≤ tol），`gear_nx._multi_section` 在创建过点样条前对每段执行（`_PIECE_TOL = 0.01` mm）。蜗杆轮廓 248→116 点；同一会话 A/B：蜗杆 4.584/5.180 → 2.507/2.890 s（≈1.8×），体积 12666.3546→12666.3451（−0.00007%）、bbox 差 <1e-6 mm；P1 直齿 A/B 无显著变化（0.525/0.686 vs 0.582/0.643）。12 件整批（同为新会话，后段带会话累积）：117.0→93.4 s。
- 整批前后记录：`work\\nx\\验证记录\\阶段73-性能优化\\out\\bench_summary_clean.json`（前）/ `bench_summary_opt2.json`（后）；体积变化：外直/斜/人字 +0.005%，锥齿 +0.0001~0.0006%，内齿/齿条/蜗轮 0，蜗杆 −0.00007%。单测新增 `simplify_open` 3 项，全部通过。验证记录 `work\\nx\\验证记录\\阶段73-性能优化\\性能优化验证记录.md`。

### 修复 · 蜗轮齿槽内未切小凸包（尖刺）（2026-12-28 深夜 3）

- 根因：展成蜗轮端面附近的齿槽（z=0 截面，b=18）右肩有 0.9° 宽的未切小凸包（r 从 31.4 升到 33.1 再落到 32.2）——滚刀在该处扫掠覆盖不足的真实残余，n_phi 240→480 不变，非离散误差。
- worm_wheel_envelope_section 增加 **despike**（细网格 r(θ) 上迭代 12 轮）：若某点 r < rmax−0.25 且比两侧 ±0.8° 内谷底都高 >0.35 → 下沉到谷底值；单调齿侧与齿顶（r≥rmax−0.25）不动。每截面附加耗时 <0.1 s。
- 实测：z=0 截面凸包消除（11.0~12.0° 处 r≈31.4 平槽，随后 12.3° 起单调升至 34）；重建 类别验证\C4_worm_wheel_z30_m2_q10.prt：16.9 s、体积 54813.6、bbox 68.07×68.08×18、STL rmax 34.083；STL z=0.9 截面齿槽内凸包计数 **0**（0.1° 扫描）。蜗杆 C3 不变（上轮已修）。


### 修复 · 蜗杆齿顶波/过冲与蜗轮角点尖刺（2026-12-28 深夜 2）

- **蜗杆改 multi 分段截面**（仅 4 个尖角 → 齿侧/齿顶/齿根 4 段光滑样条，段端在角点，无振铃），弹性截面数改 ceil(turns*10)+1（m2 q10 L40 → **65 截面**，原 40）；展成蜗轮保持 fit（ByPoles）且尖角倒圆 R 加大到 0.42（_CORNER_R*1.4）。
- 实测（类别验证）：**C3 蜗杆 5.1 s（原 41–47 s）、体积 12666.4、bbox 24.07×24.07×40（原 24.15）、STL 最大半径 12.045（原 12.075/12.288，超径点 0 个 >12.05）**；C4 蜗轮 fit 15.1 s、体积 54815.7、bbox 68.08×68.07×18（角点倒圆加大后同前）。其它件不变（默认渐开线族仍 multi）。
- 代价：无额外耗时（蜗杆反而快 8×）。


### 修复 · 齿轮表面锯齿状波纹（样条过冲/振铃）（2026-12-28）

- **原因**：截面样条直接对稀疏且不等距的采样点（齿侧 8 点、齿顶 2 点、根弧 3 点；展成截面 r(θ) 每 0.25° 一点）做周期三次样条插值，节点疏密不均 + 角点导致振铃过冲；放样截面数偏少（锥齿轮 5、蜗轮 13）加剧 z 向偏差。
- **修复**：`gear_geom.resample_closed` / `polygon_perimeter`（闭合轮廓等弧长重采样）；`gear_nx._profile_section(n_res=…)` 在样条前重采样（默认间距 0.15 mm，n 400–4000 点）；默认放样截面数：斜齿/内斜齿/人字齿 9、锥齿轮 9（弧齿/零度弧齿 11）、蜗轮展成 17、蜗杆 52；蜗杆截面由折线改为重采样样条（修掉折线棱面）；`polyline`/齿条仍用精确折线不重采样。
- **验证**（STEP 导出真实样条曲线逐点评估 P1）：最大偏差 0.105→0.021 mm、rms 0.019→0.0031、波纹 max 0.071→0.018；bbox 44.14→44.00（齿顶过冲消除）；P1 体积 24711.8→24691.2。锥齿轮 bbox 55.17→55.00、体积 10561.3（解析 10562）。C4 展成蜗轮截面偏差 rms 0.021→0.015、max 0.124→0.073；体积 61781.6→61758.4、bbox 68.34×68.46×20。全部 16 件已用新方法重建（P1–P8、B1–B4、C1–C4；P7 齿条与参数无关保持原折线精确件）。单测新增等弧长重采样 5 项。
- **追加（尖刺/表面不平整与效率）**：`round_corners`（尖角按 R0.3 圆角，消除样条在尖角处的过冲细刺）；放样截面轴向**余弦分布 `_sec_u`**（两端加密，消除 NX 放样端部 v 向过冲：C3 最大半径 12.29→12.08、C4 34.33→34.05）；展成截面 r(θ) 4× 细网格 + 0.18° 角向高斯平滑；蜗杆截面默认采样加密（flank32/tip64/root120）；**展成蜗轮限制 faceWidth ≤ 0.75·d_a1**（超限报错：端面出现半齿/细尖刺；C4 以 b=18 重建，体积 54815.3、bbox 68.09×68.06×18）；效率：重采样间距默认 0.25 mm、放样截面 斜齿/内斜齿/人字齿 9、锥齿 7/9、展成 13、蜗杆 6/turn → C4 246→75 s、C3 48→41 s（C3 体积 12549.7、bbox 24.15×24.15×40）。
- **两种光滑化路线（A/B 实测，2026-12-28 深夜）**：① **最小二乘极点 ByPoles 样条**（gear_geom.fit_closed_bspline + gear_nx._spline_closed_poles，_FIT=True 默认）：轮廓按等弧长 0.4 mm 拟合成少量极点（P1 620 极点 vs 过点样条 2473 控制点）、周期三次 B 样条，无插值振铃；P1 0.9–2 s、C4 展成 15.4 s（干净会话）、控制点/STEP 体积小；P1 拟合误差 max 0.075（角点被圆化）、rms 0.010；C4 rmax 34.09。② **分段截面 method:"multi"**（_multi_section，默认用于渐开线/锥齿家族，method:"auto" 自动选择）：按尖角把轮廓拆成多段（直线/圆弧/每段齿侧样条）拼成闭合截面；P1 0.4–2 s、P3 4–8 s、P5 3.6 s、B1 20 s；bbox 精确（P1 44.00、P2 84.00、P8 46.00、B 55.00）；P1 STEP max 误差 0.022；复杂轮廓（展成蜗轮）较慢 41.7 s 且端部过冲大（68.25）。**取舍**：渐开线类默认 multi（快、精确）；蜗杆/展成蜗轮默认 fit（15 s 级）；全部 16 件按此重建完（P1 24692.7、P2 99792.6、P3 33092.4、P4 60665.4、P5 56170.4、P6 48935.6、P7 8807.2、P8 27170.5、B1-4 10561.9–10562.2、C1 34975.3、C2 46009.9、C3 12548.9、C4 54815.6）。

### 新增 · 无 GC 工具箱的渐开线齿轮 `nx_gear`（2026-12-28）

- **`nx_gear` 工具**：不依赖 NX GC 工具箱（不调用 `GCToolsFeatureCollection` / `CylinderGearBuilder`）的渐开线圆柱齿轮 / 直廓齿条生成，纯 NXOpen 几何：
  - `kind=rack`：直廓齿条（直线齿侧、压力角、齿顶/齿根平顶、底板 `baseThickness`）；`gear_geom.rack_profile` / `rack_dims` / `rack_area_analytic`；折线截面强制（样条在长直边过冲）；m2 z16 α20 B20 base2 → L=100.531、H=6.5、体积 8807.19 mm³（= 解析面积 440.360 × 20）；单测含齿条 11 项。
  - `kind=bevel_straight` / `bevel_helical`：相交轴锥齿轮（非 GC，Tredgold 近似：当量齿数 z_v=round(z/cosδ)、大端 d=m·z、R=r/sinδ、b=ΦR·R、齿顶 Ø=d+2ha·cosδ、齿根 Ø=d−2hf·cosδ），沿轴线用等比缩小模数的平面截面放样 `m(z)=m·z/z_big`，斜齿按 `ψ=tanβ·b/r_mid` 逐截面扭转；参数 `coneAngle`、`faceFactor`。实测 m2.5 z20 δ45 Φ0.3：体积 10570.2（解析 10562，+0.08%）、bbox 55.17×55.17×7.5；斜齿 β20 右扭转 10.41°。共同 `nx_gear` 非 GC 生成 8 平行轴 + 2 锥齿轮 + 2 交错轴斜齿轮（轴交角 Σ=β1+β2=30°）；验证记录 `E:\GRAPH\nx_work\gears_20261228\类别验证\齿轮分类验证记录.md`。单测含锥齿轮 8 项。
  - `kind=bevel_spiral` / `bevel_zerol`：弧齿/零度弧齿锥齿轮（非 GC 近似）——圆弧齿线（半径 ρ=R−b/2，中点锥距）逐截面转角：`β(s)=hand·(β_m+(s−s_m)/ρ)`、`φ=∫tanβ/(s·sinδ)ds`；`helixAngle` 为齿宽中点螺旋角 β_m（弧齿必填，零度弧齿=0，中段弯曲 1.14°、两端净扭角≈0）。m2.5 z20 δ45 Φ0.3：β_m=35° 右旋小端扭转 20.10°，体积 10570.2，bbox 55.17×55.17×7.5。
  - `kind=worm`：ZA 阿基米德蜗杆（非 GC，交错轴）——横截面单齿瓣（轴向齿厚 `t(ρ)=πm/2+2(r−ρ)tanα` → 横截面半角 `π·t/p`），沿轴 `θ(z)=2πz/lead` 扭转放样（`lead=z1·πm`，`q`=直径系数，`teeth`=头数 z1，`faceWidth`=长度）。**齿顶弧宽 ±48° 采 24 等分 + 强制折线截面**（最初 3 点样条在齿顶中间凹成 V 形，已修：80 点/截面、齿顶 ≥20 采样）。m2 z1=1 q10 L40：导程 6.283、导程角 5.711°、齿顶 Ø24、齿根 Ø15、体积 12637.9 mm³（解析截面 317.01×40=12680，−0.34%）、bbox 24.09×24.09×40（52 截面放样）。
  - `kind=worm_wheel`：配套蜗轮（非 GC，交错轴 90°）——**滚刀展成包络（默认 `envelope:true`）**：滚刀 = ZA 蜗杆齿顶加间隙（`r_a_hob=r+(ha+c)m=12.5`, `r_f_hob=7.5`），蜗杆转 φ / 蜗轮转 ψ=φ·z1/z2；固定平面 Z=z 内滚刀截面由螺旋面解析（`α=π−asin(d/ρ)`, `X=(α−ψ_profile−φ)/k`, `Y=a+ρcosα`）平移 `−φ/k` 后绕轮轴转 `−ψ`；毛坯为喉部圆环面齿顶（中面 Ø64、两端 Ø68），截面沿每条射线求径向最外材料半径（未切=r_tip(z)，被切则二分 `[r_f2, r_tip]`，移除区沿射线单调）；一个啮合周期（φ 0..2π）只切一个齿距（12°），按 30 齿旋转对称复制 → 1440 点/截面、13 截面样条放样（`worm_wheel_envelope_section`，纯 Python）。实测 m2 z2=30 q10 z1=1 b=20：**体积 61781.6 mm³**、bbox 68.33×68.37×20；中面齿根 27.5、齿顶 Ø64、节圆齿厚 3.142=πm/2（共轭 ✓）、截面积 2814 mm²；端面 z=0 滚刀只能够到 32.54（浅槽，b=20>0.75·d_a1=18 时边缘齿不全）；齿顶扭转 ≈+3.9°（右旋 ✓）；φ 收敛：n_phi 240 vs 360 差 <0.004 mm；纯 Python 梯形积分 61817.1 vs NX 61781.6（−0.06%）；STL 切片 vs 截面 rms 0.02–0.05 mm。`envelope:false` 保留旧近似（involute 冠 + 环面喉部 `clamp_radius`，`r_throat=r1−ha=8.0`，体积 57698.0）。历史：初版按 r_a1+c·m=12.5 整圆柱切把中间整排齿切到齿根；第 2 版改圆柱（轴=蜗杆轴）；第 3 版按图纸改为环面喉部削每个齿顶；第 4 版改为滚刀展成包络。预览 `C4_worm_wheel_envelope.png` / `C4_worm_wheel_slices.png`。
  - `gear_geom.py`（纯数学）：渐开线齿廓（渐开线齿侧 + 齿顶/齿根圆弧），支持外齿轮/内齿轮、变位系数 x、法向模数与螺旋角（端面参数 m_t = m_n/cosβ、α_t = atan(tanα_n/cosβ)、扭转率 tanβ/r）。
  - `gear_nx.py`（NXOpen）：闭合周期样条（或折线回退）→ 拉伸（外直齿）、旋转截面放样（外斜齿/内斜齿，θ(z)=z·tanβ/r）、两段反向斜齿放样布尔合并（人字齿）、外圆柱减齿槽体（内齿）。
  - `kind`：`external_spur` / `external_helical` / `internal_spur` / `internal_helical` / `herringbone`；参数 `module`、`teeth`、`pressureAngle`、`helixAngle`、`faceWidth`、`handedness`、`twist`、`addendumFactor`、`clearance`、`profileShift`、`rootFillet`（默认 true）、`outerDiameter`、`nSide`/`nTip`/`nRoot`、`sections`、`method`=auto/spline/polyline。
  - 实测（NX 2512）：m2 z20 直齿、m2 z20 β15 斜齿、m2 z40 内直齿（外径 100）、m2 z24 β20 人字齿、内斜齿、x=+0.5 变位折线齿均成功；**形状级对比**（GC 01_spur_gear 截面逐点 r(θ)，相位对齐）：齿侧/齿顶偏差 ≤0.006 mm、齿根区最大 0.135 mm、均方根 0.021 mm；`polyline` 齿廓面积×齿宽与 GC 体积差 ≤0.2%（直齿 -0.013%、斜齿 -0.13%、内齿 -0.06%、人字齿 -0.11%）；样条面体积差 <0.1%、齿顶圆约 +0.14 mm。
  - 修正：`gear_lib.py` 式 `phi(ρ)` 对外齿轮写反（齿顶变宽）；标准式 `half + inv(α_t) − inv(α_ρ)`（内齿轮为 `half + inv(α_ρ) − inv(α_t)`）。齿根默认三次 Bezier 过渡（r_t = rb + 0.35·m_t 至根圆 0.922·π/z 处，切线连续、无自交），按 GC 特征齿根圆角拟合；`rootFillet:false` 退回径向直连。
  - 限制：锥齿轮、齿条、啮合、蜗杆/弧齿锥齿轮不在范围（仍需 GC 特征或旧版 DLL）；齿根过渡为 Bezier 拟合（非真实摆线/滚刀展成），齿根区残差 ≤0.135 mm。
  - 单测 `tests/test_gear_geom.py`（29 项）。

## [1.2.101] - 2026-12-26

### 新增 · gb-drawing-kit 作为出图引擎

- **`nx_drawing` 支持 `engine`（默认 `auto`）**：能探测到 `gb-drawing-kit` 且有一个装得下 `cadquery-ocp` 的 python 时，NX 只负责导出 STEP，视图 / GB 图框标题栏 / 剖面线 / 标注 / 审图全交给 kit（`step_read_part` HLR + `GBDrawingSheet` + `gb_audit`）。kit 或 OCP 不可用时自动回退到 NX 内部出图（`engine: nx` 强制走旧路，`engine: kit` 强制走 kit 并报错）。
- **dsh-nx 的规则作用于 kit**：视图选择按**特征覆盖**（尺寸轴 + 孔轴方向 + 槽截面方向，`kit_features` 从面级 B-Rep 抽出孔组/沉孔/T 型槽/槽肩，`kit_adapt` 贪心覆盖；工作台因此出 top+front+left，左视给 T 型槽截面）、第一角网格布局（俯视在主视正下、左视在正右，块按真实视图组套图幅）、视图间距 ≥10% 幅宽、20 mm 尺寸走廊、剖切面选在最多内孔处、图幅/比例按 1:1 优先 —— 这些规则来自 `kit_rules.py`（从 `nxworker.py` 抽出，纯函数，两条路共用），kit 本身只有画布和审图。
- **复杂件把全部特征表达在图上**：有孔/沉孔时俯视带隐藏线（底面沉孔可见）、孔组引线 `N×Φd 沉孔ΦD↓h`、槽口宽/槽深在截面视图上标注、孔组明细表（标题栏上方）；结果里返回 `features`（holes/slots/hole_axes/slot_dirs）。
- **图纸标注补全（有槽的复杂件）**：俯视总宽、孔位 x/y 坐标开链（末段不标避免封闭链）、T 槽节距链（70+90×4）、槽肩宽 30 与肩深 14、底部凹槽 220×15、侧面凹槽 140×60 与位置 179、未注圆角 R2.5 技术要求。简单件不启用（避免坐标链文字拥挤）。工作台出图 0 ERROR / 0 WARN。
- **试验：剖面视图 / 局部放大图创建（rules 开关）**：`section_view`（把任一视图位换成剖视：真实剖切 HLR + 45° 剖面线 + 俯视剖切符号 + A—A 视图名）与 `detail_view`（从源视图裁 region 内轮廓按 2:1 等比放大重绘 + 母视图圈注 Ⅰ + Ⅰ 2:1 标头）。工作台被验证：A—A 剖视（x=250，左视方向，1 个剖面环）+ 中间 T 槽 2:1 局部放大图，审计 0 ERROR / 0 WARN（+1 INFO DENSE_HIDDEN_LINES）。
- **自动决策（剖视 + 局部放大）+ 微小结构尺寸只在放大图**：有槽复杂件自动选剖切位（仅当剖视 2D 范围==原视图、剖面环≤2 不碎时替换该视图，剖切符号画在能见剖切线的视图上，视图名 A—A）；按视图比例判定微小结构（纸上尺寸 <15mm，`kit_rules.is_micro`），自动选放大倍数（`detail_scale`：使最小特征≥12mm 的最小阶梯 2/2.5/4/5:1）与位置（`place_detail_box`：优先右侧空白、放不下回退其它空白，从右到左从上到下扫），把该组微小尺寸从原视图撤掉、只在放大图里标（工作台：T 槽 18/30/30/14 → Ⅰ 2:1；底部垫脚/底槽 5/15/105 → Ⅱ 2.5:1，母视图圈注用细实线圆/细长时长圆）。
- **`nx_batch_drawings` 同样走 kit**：批量每件先试 kit，成功直接用 kit 的 PDF（跳过 NX 侧 dimension/print），失败回退 NX 内部出图。
- 新增模块：`kit_rules.py`（规则）、`kit_features.py`（面级 B-Rep → 特征清单：孔组/沉孔/T 型槽）、`kit_adapt.py`（kit 摘要 + 特征清单 → 规则决策）、`kit_draw.py`（探测 + 调 kit）、`kit_render.py`（在 OCP python 里跑，多视图 HLR + 第一角布局 + 特征标注 + 审图）。

### 新增 · 阶段 37 剖切符号补全 + 局部放大图统一圆形边框

- **剖切符号更完整**：自动剖视的剖切位置线以细点画线贯穿被剖视图（`draw_trace=True`），两端粗短画 8 mm + 箭头 10 mm；**修正投射箭头方向**（原先朝左，应为朝右指向左视剖视方向）。
- **剖视标注**：`A—A` 视图名靠近剖视图上沿 22 mm（原 34 mm）、字号 12 pt；俯视图底部孔位坐标链与总长链下移（避让下端剖切符号的 A 字母与箭头，不再与 62 尺寸文字打架）。
- **局部放大图统一圆形边框**：每个局部放大图加细实线圆框，直径统一 **127.5 mm**（`kit_rules.DETAIL_FRAME_DIA_MM`，Ø170 半径再缩 1/4；图幅短边 × 0.36 为上限定值，小图幅自动收缩如实测 `detail_frame_dia(420,297)=106.92`）。
- **圆框限径**：内容按圆内径（留 4 mm 余量）自适应实际倍数，能落标准档（1:1/2:1…）时对齐标准档并把比例文字写成实际值（`_scale_text` 支持 `1:n` 缩小形式）。工作台：Ⅰ 槽截面保持 2:1；Ⅱ 底部垫脚长条由 2.5:1 被 127.5 圆框限到 **1:1.3**（内容仍完整、圆框内放得下）。结果 `details` 新增 `draw_scale` / `frame_dia`。
- **多张局部放大图对齐**：`kit_rules.place_detail_column` 找一条共同竖列（同 x 中心线）从上往下紧排（间距 14 mm 一致），优先最右侧、排不下逐列左移；`place_detail_box` 新增 `align_x` 兜底对齐。工作台 Ⅰ/Ⅱ 同 x=1003.32、间距 153.5 mm 一致。
- 单元测试 `tests/test_kit_rules.py` 新增 9 条（圆框直径、限径、内容在框内、对齐/竖列紧排、比例文字）；工作台 A0 审计 0 ERROR / 0 WARN（仅 +1 INFO `DENSE_HIDDEN_LINES`）。

### 新增 · 槽识别覆盖六个开口面（阶段 38~39）

- **`kit_features.detect_slots` 从「只看 +Z 顶面」扩展到 ±X/±Y/±Z 任意外表面**：开口两类 —— ① 外表面被槽切成多块（区间断开，通槽/T 型槽）；② 外表面上一整块面里的内环 wire（局部盲槽/槽腔，内环短边 ≥20 mm 才算槽，孔/沉孔 wire 不算；槽底平面必须与开口矩形同大，垫脚类不误判）。槽底 = 同向、朝内更深、覆盖开口的平面；槽肩 = 介于开口面与槽底、比开口宽的台阶面；槽走向轴 = 开口矩形较长的面内轴。slot 新增 `open_dir / open_axis / opening_axis / dir_axis / face / span`。
- **`read_surfaces` 法向修正**：OCP 平面自身 normal 与面朝向无关，现按 `face.Orientation()` 取「朝材料外」方向；并记录每张平面面的内环 bbox（`inner`，`BRepTools.OuterWire` + 各 wire bbox）。**修正后工作台 5 条 T 槽槽肩才正确**（槽肩台阶面实际朝下 ±Z）。
- **视图/剖视决策适配**：`decide_views` 按 `slot_dirs` 选剖面视向（顶/侧/底槽都可能触发）；`_auto_section` 候选剖切位加入槽跨度中点（局部槽腔只在其中段剖得到），剖切符号支持竖线（u=常数）与横线（v=常数）两种、箭头 `up/down/left/right`；无视图能标剖切符号时不做自动剖视（避免 `SECTION_UNPAIRED_LABEL`）。T 槽专用尺寸/放大逻辑改为只对「+Z 开口、沿 X 走的 T 槽」生效。
- **效果**：工作台 slots=10（5 顶 T + 4 侧面盲槽 + 1 底面台阶槽），仍 0 ERROR / 0 WARN，details（Ⅰ 2:1 / Ⅱ 1:1.3）不变；鞍座 `40a030_saddle` 识别出 10 个槽（4 侧面 + 6 底面，`slot_dirs=[0]`）→ 视图 top+front+left，自动 A—A 剖视（x=1327，Ø 剖面环 1），审计 0 ERROR / 1 WARN（既有的 `EXCESSIVE_DIM_OFFSET '5'`）。
- 回归：13/13 ok / errors 0（warnings 8，均为既有 `EXCESSIVE_DIM_OFFSET`/`DENSE_HIDDEN_LINES`）；`tests/test_kit_rules.py` 新增 7 条槽识别断言全过。

### 新增 · 阶段 40 局部放大改为通用「微特征」触发（不写死特征类型）

- **`_auto_details` 重写**：不再写死「T 槽截面 / 底部垫脚底槽」两类。候选原子全部来自 B-Rep / 特征清单：
  - 槽（任意六面开口、任意走向）：开口宽 / 槽深 / 槽肩宽 / 槽肩深；
  - 小台阶（新增 `kit_features.detect_steps`：相邻 ledge 面之间的小落差 dz，任意轴/朝向；bbox 重叠取交，相接取「以接触点为中心、宽 0.5×min(两面沿 b 长度)」的局部窗口）。
  判定：`min_dim × 视图比例 < kit_rules.MICRO_FEATURE_PAPER_MM (8 mm)`（纸面尺寸）即触发；单个原子纸面外框 > 60mm 不算局部特征（`DETAIL_ATOM_MAX_PAPER_MM`）。
- **剖视图只取被剖切面切到的原子**（特征沿剖切面法向的跨度含 cut 值）：`_section_cut` 从视图视线轴与 `cut_origin` 得 `{axis, value}`；没有剖视时取能看到槽截面的视图（sight == 槽走向轴）。
- **2D 聚类 + 同型去重**：纸面 5mm 容差内相接的原子并成一簇；同尺寸签名的簇（如 5 条相同 T 槽）只放大一处；每簇一张放大图（区域=簇外框+3mm 纸面余量；倍数 `detail_scale(min_dim)`）。台阶簇的尺寸取簇内原子；槽簇只取槽自身尺寸（槽口/槽肩/槽深），不混入旁边台阶的零碎尺寸。
- **尺寸自动布置**：簇内按「方向+数值」去重；水平尺寸堆在区域上/下、竖直尺寸堆在左/右（按簇在视图里的位置选边），固定纸面间距 4+6i mm；母视图圈注罗马数字的引线方向按左右自适应（靠右 135°、靠左 45°）。
- **对称去重与相对尺寸判定（阶段 41）**：① 关于视图（零件）中心镜像、尺寸同型（`min_dim` 差 ≤0.5mm、数值集合重叠 ≥60%）的簇只放大一处 —— 鞍座 Ⅰ/Ⅱ、Ⅳ/Ⅴ 镜像重复合并；② 微特征还要满足 `min_dim / 零件同轴总长 ≤ kit_rules.MICRO_FEATURE_MAX_RATIO (0.2)` —— 鞍座 Ⅵ（30mm 台阶 / 140mm 总高 = 21.4%）不再算微特征，工作台 T 槽（14/115=12%）仍保留。
- **效果**：鞍座出 3 张放大图（Ⅰ 底部薄台阶、Ⅱ 顶部脊台阶、Ⅲ 顶部小凸台），0 ERROR / 2 WARN（`EXCESSIVE_DIM_OFFSET` '8' 34.3mm、'5' 34.2mm 略超 34mm）+1 INFO；工作台出 2 张（底部 ~1:1、T 槽 2:1），0 ERROR / 0 WARN +1 INFO。
- `tests/test_kit_rules.py` 新增 8 条（`detect_steps` 小台阶、通用槽触发/不触发、台阶触发、对称去重、相对尺寸 20% 判定）全过；13 件回归 13/13 ok / errors 0。

### 新增 · 阶段 42 半剖 / 局部剖（`section_style`）
- `kit_render` 新增规则 `section_style`：`full`（默认）/ `half` / `local`：
  - **半剖 `half`**：剖视目标视图以视图对称中心线（u 中位）为界 —— 左半画外形视图（重投 `project_shape_hlr` 无隐线）、右半（`u >= 中位`）画剖视图，剖面线同步裁剪到右半；中心线处画点画线；视图名 `A—A` 不变。
  - **局部剖 `local`**：外形视图 + 底部盲槽（`-Z` 开口、走向 = 视线轴）局部剖窗口：按 (width, depth, length) 签名各取一个代表槽，窗口在视图内互不重叠并夹紧到视图 bbox；每个窗口切在对应槽的跨度中心（底部不同 x 位置的槽可有不同切深）；窗口内用该切面的剖视 HLR/剖面线替换外形，窗口外保留外形；用交替圆弧近似波浪线围出窗口（贴在视图外边界上的边不画）。
  - 2D 裁剪工具：`_clip_line`（矩形内/外）、`_clip_poly_rect`（Sutherland–Hodgman）、`_clip_layers_rect`（LINE/POLYLINE 逐段裁剪，CIRCLE/ARC 整体判定）、`_wavy_arcs_rect`（波浪线圆弧）。
  - 结果新增 `section_style` / `section_windows`；半剖/局部剖模式下暂不启用自动局部放大（剖切位与细节基准不一致时易误导）。
- 验证：鞍座 `section_style=half`（A—A，x=1327）0 ERROR / 1 WARN（既有 '5'）+1 INFO；`section_style=local`（底部 210 长槽 1 个窗口 + 837 长槽 1 个窗口，切各自跨度中心）0 ERROR / 1 WARN +1 INFO；默认 `full` 的 13 件回归不变（13/13 errors 0）。
- 单测新增 8 条（线段/多边形裁剪、半剖分层与剖面线半边、局部剖窗口/夹紧/剖面线）。
### 新增 · 阶段 43 局部剖纳入沉头孔 + 半剖/局部剖启用自动局部放大 + 剖后暴露特征
- **局部剖窗口候选新增沉头孔**：`holes` 组里带 `counterbore` 的孔，窗口以孔截面为区域、剖切面过孔轴（`cut = 孔在视线轴的位置`）；与底部盲槽候选按纸面尺寸一起排序（沉头孔肩宽/沉孔深最小优先），贪心选不重叠窗口（最多 6 个，夹紧视图 bbox）。鞍座出 2 个沉头孔窗口 + 1 个底部盲槽窗口。
- **半剖/局部剖启用自动局部放大**（原先 `section_style != full` 时关闭）：半剖/局部剖的视图同时含外形与剖面，`_auto_details` 的 `cut` 传 `None`（不能只按单一剖切面过滤）；细节源图层改用 `overrides` 合并层（外形 + 剖视）。鞍座 local/half 各出 6 张放大图。
- **`_auto_details` 新增孔/沉头孔原子**（`kind="hole"`）：沉孔深 / 沉孔肩宽 `(D-d)/2` /（可选）全孔深 任一纸面 < 8mm → 原子；region=孔截面矩形，dims=对应深度/肩宽；剖视（cut 非空）要求剖切面穿过孔轴。聚类时孔原子单独成组（不与槽/台阶原子混并，避免合并大簇）。
- **优先顺序**：聚类排序改为 **外表面特征（槽/台阶）优先，剖切后暴露的新特征（孔）排后**；同组内纸面尺寸最小优先；签名去重区分 `hole`。
- 效果：鞍座 `local`（`v15_local`）6 张放大图（含 Ⅵ 沉头孔 2.2:1：肩宽 2.5 / 沉孔深 5 / 全孔深 12.86）—— 0 ERROR、warnings 7（`HATCH_ANGLE` 2 + `EXCESSIVE_DIM_OFFSET` 3（34.3/34.2mm 略超 34）+ INFO）；鞍座 `half`（`v16_half`）6 张放大图，0 ERROR、同类 warnings；默认 `full` 的 13 件回归 13/13 ok / errors 0（warnings 9 既有）。
- 单测新增 2 条（沉头孔原子、局部剖沉头孔窗口）共 10 条阶段 42/43 断言全过。
### 修复 · 阶段 44 局部放大误判 / 重复 / 越出圆框
- **`kit_features.detect_steps` 加「ledge 面法向同向」条件**（`n1[a]·n2[a] > 0`）：法向相反的相向内表面（鞍座 z=75 孔底 +Z 与 z=49 腔顶 −Z；y=170 与 y=190 两壁）会被 bbox 重叠配成假台阶（Ⅴ 的 26mm、Ⅳ 的 20mm，模型里没有这种台阶）→ 不再产生。
- **沉头孔附近台阶原子剔除**：`_auto_details` 里与沉头孔原子区域重叠（交集 > 较小者 25%）的台阶/槽原子删掉 → 同一沉孔只由孔原子出 1 张放大图（鞍座 Ⅰ/Ⅵ 重复消失）。
- **放大图内容越界**：`CIRCLE`/`ARC` 仅在 bbox 完全落在 region 内时绘制（跨界整枚丢弃），不再有穿出圆框的大圆弧。
- **圆框适配算入尺寸堆叠**：按 hor/vert 尺寸数估算外扩 `4+6(n-1)+4.5mm` 并按 `stack_h/stack_v` 方向加到内容框；`detail_frame_scale(_k, ...)` 迭代收敛（修掉 v17 误用 k_nom 导致的 4.3:1 反弹 → 内容/尺寸越界）。
- 效果：鞍座 `local` `v18_local` 4 张放大图（Ⅰ 底部、Ⅱ 顶部脊、Ⅲ 顶部小台阶、Ⅳ 沉头孔），0 ERROR、warnings 2（`HATCH_ANGLE` 1：5 条 11.5° + 既有 `'5'` 34.2mm）+1 INFO；`half` `v19_half` 同类；默认 `full` 13 件回归 13/13 ok / errors 0（warnings 8 既有）。单测全过。
### 新增 · 阶段 45 局部剖同特征去重
- `_section_style_override(local)` 的窗口选择增加**特征签名去重**：底部盲槽签名 `("slot", width, depth)`、沉头孔签名 `("hole", cb直径, 沉孔深, 孔径)`；同一签名只开一个局部剖窗口（首个位置与已选窗口冲突时可换同组另一位置，仍只占一个名额）。
- 效果（鞍座 `v20_local`）：局部剖窗口由 3 个（2 个同规格沉头孔 + 1 个底槽）降为 **2 个**（1 个沉头孔 + 1 个底槽）；0 ERROR、warnings 2（`HATCH_ANGLE` 1 + 既有 `'5'`）+1 INFO；4 张放大图不变。单测 +1（同规格沉头孔多个位置只开 1 个窗口）。
### 修复 · 阶段 46 局部剖窗口内残留「椭圆开口」（后方可见轮廓）
- 现象：底槽局部剖窗口内出现一个腰形/椭圆开口。查明是真实几何：鞍座端面（x≈1617..1657，深 40）上的 **腰形孔**（轴沿 X，Φ30 圆端，圆端中心 y=439.3/462.3、z=32.4 → 宽 30×长 53），局部剖切面 x=1512（底槽中心）在其前方，剖切面后方（x≥1512）该孔口经底槽腔体可见 → `project_section_hlr` 的 OUTLINE「后方可见轮廓」把它画进窗口。**不是几何/投影错误，是剖视表达 + 剖切位置问题**。
- 修复：局部剖窗口内改为只画**剖切面本身的轮廓**（剖面环 `hatch_loops` 的边界线，剪到窗口内）+ 剖面线，不再取 `sec2.layers`（含后方可见轮廓）；全剖 A—A 视图仍保留后方可见轮廓不变。
- 效果：鞍座 `v21_local` 窗口内椭圆消失，只余 剖切面轮廓 + 剖面线 + 波浪线边界；0 ERROR、warnings 2（`HATCH_ANGLE` 1 + 既有 `'5'`）+1 INFO；单测全过。
### 修复 · 阶段 48 泵体 A2：剖切位过中心 + 全部孔纳入局部剖判定
- **剖切位置未过中心**：泵体自动剖视原选 x=22.5（偏在中心孔外 → 剖面是实心块，中心孔/侧孔都没剖到）。根因：候选 1/4、1/2、3/4 中 x=0 处 kit 的 `hatch_loops` 提取为空 —— 剖切面经过回转体对称轴/圆柱轴时布尔切出的截面面不是 `GeomAbs_Plane`（实测 x=0 切后 236 面、剖切面上平面面 0 个）→ 被 `if not loops` 跳过 → 落在 22.5。
- **修复**：`kit_render._fallback_section_loops`（不改 kit）—— `BRepAlgoAPI_Section(shape, gp_Pln)` 平面×实体求交 + `ShapeAnalysis_FreeBounds.ConnectEdgesToWires` 取闭合环再采样投影（坐标与 kit 一致）；kit loops 空时用它兜底。`_auto_section`：候选按 **穿过孔轴数量** (`_hole_hits`) 优先、再比轮廓段数；兜底环的拒绝条件改为「孤岛数 > 4」（相交通孔会把剖面合法地分成多个岛）。
- **结果**：泵体 A—A `cut_origin=[0,0,0]`（过中心孔轴 + 横向孔轴），A2 剖视显示中心孔等内部特征；0 ERROR / 0 WARN。
- **局部剖纳入全部孔 + 触发条件**：`_section_style_override(local)` 候选从「仅沉头孔 + 底槽」扩到 **所有 hole 组**；触发条件 `expressed = 有视图沿孔轴看（圆可见）且（单段孔 或 剖切面过孔轴）`，未表达 → 生成局部剖窗口（剖切面过孔轴、窗口=孔截面）；同规格签名仍只开一个窗口。视图 sight 集合补上 `end` 视图（之前 `view_axis` 没有 end → 沿 z 的孔被误判未表达）。
- 泵体 A2 + `section_style=local`：窗口 = 1 个 6×Φ4.6/Φ5 孔窗口 + 1 个底槽窗口（4×Φ10 单段孔端视圆可见不触发；中心孔/横向孔已由 x=0 剖视表达不触发）；3 张放大图；0 ERROR / 0 WARN。默认 full 13 件回归 13/13 ok / errors 0（warnings 8 既有）；单测全过。
### 新增 · 阶段 49 螺纹特征从 NX 特征读取并进 kit 标注
- **数据来源**：`nxworker.cmd_drawing_kit` 新增 `_collect_threads(part)` —— 读 NX `THREADS` 特征（`NXOpen.Features.Thread`）的表达式（按 `Description` 末尾键取：Thread Size / Standard / Length / Major / Minor / Pitch / Angle / Tapped Drill Size / Radial Engage）+ 特征边的顶点求包围盒 → 传给 `kit_draw.render(threads=...)` → `_kit_job.json` 增 `threads` 字段。STEP 导出丢了螺纹语义，故从 .prt 取。
- `kit_render._attach_threads(features, threads)`：按大径 ≈ 孔组任一圆柱直径（容差 0.6，多组时按螺纹 bbox 中心到孔轴点距离挑最近）挂 `g["thread"] = {size, standard, length, pitch, major, minor, tap_drill, tolerance:"6H"}`（放在 `rules["features"]` 替换之后，避免被 make_rules 的 features 覆盖）。
- 标注：`_thread_callout` → 孔组明细表/视图孔引线用 `M5×0.8-6H↓20` 形式（内螺纹公差带默认 6H；`M5 x 0.8` → `M5×0.8`），无螺纹孔保持 Φ 写法。
- **验证（泵体 A2，`阶段47-泵体A2出图/out_threads`）**：孔组明细表 → 1: M5×0.8-6H↓20（6）；2: Φ10（4）；3: M36×2-6H↓14（1）；4: M16×2-6H↓20（1）；0 ERROR / 0 WARN。单测 +2（螺纹挂接、标注文字）。
- 已知：外部螺纹未处理（内螺纹 6H 默认）；`Mirror Feature` 螺纹无 Description → 跳过（但孔数按几何）；kit 把两侧 M16 同轴孔合并成 1 组（count=1），数量需人工核。
### 新增 · 阶段 50 视图上的螺纹画法（与光孔区分）+ 螺纹孔引线
- **标准画法**（`kit_render.build`，视图绘制后、`left` 槽标注前）：对带 `g["thread"]` 的孔组，在**轴向视图**（视线轴 = 孔轴，含 `end` 视图）里：
  - 先删原 HLR 中该孔螺纹螺旋面产生的圆/弧/小线段（与原孔同心的 ARC/CIRCLE 且半径在 0.3×小径 ~ 0.5×大径+0.3 内；以及整段落在该半径框内的 LINE/POLYLINE）；
  - 再画内螺纹 GB 画法：**小径（牙顶）粗实线整圆 + 大径（牙底）细实线 3/4 圆（45°→315°）**；
  - 每个螺纹孔组在该视图上方左侧加一条引线标注（`M16×2-6H↓20`、`6×M5×0.8-6H↓20`、`M36×2-6H↓14`），错开 10mm/条；`top` 视图已有孔引线时那里不重复画；单个孔不再加 `1×` 前缀（`_thread_callout` 只在 count>1 时加）。
- 首版引线放在视图右上 → 与 `A` 剖切符号/尺寸文字挤（TEXT_OVERLAP / TEXT_CROWDING）或被判 EXCESSIVE_DIM_OFFSET（40.5mm > 34）→ 改为**视图上方 28% 宽度处**、向上错开，0 ERROR / 0 WARN。
- 验证：泵体 A2 `out_threads/泵体.png` —— end 视图 6 个 M5 孔 + 中心 M36 孔呈「粗整圆+细 3/4 圆」并带引线；back 视图 M16 孔同；孔组明细仍为 M5×0.8-6H↓20 / Φ10 / M36×2-6H↓14 / M16×2-6H↓20；0 ERROR / 0 WARN；单测全过；13 件默认回归 13/13 ok / errors 0。
### 新增 · 阶段 51 剖视图螺纹画法（内/外螺纹）+ 外螺纹数据源 + 引线
- **外螺纹数据源**：`nxworker._collect_threads` 同时收 `FeatureType == "DETAILED_THREAD"`（导向轴套：`NXOpen.Features.Thread`，表达式 Shaft Size）；`external` = 有 `shaft size` 或没有 `tapped drill size`。
- `kit_render._attach_threads`（加 `summary` 参数）：内螺纹按大径挂孔组（同前，`bbox` 一并存）；外螺纹（`external=True` 或匹配不到孔）在 `summary["cylinders"]` 里找直径≈大径的圆柱 → `features["threads_external"]`（axis/pos/axial_range；公差带 `6g`）。
- **轴视图外螺纹**：`build` 轴视图块把 `threads_external` 也纳入：外螺纹画 大径粗整圆 + 小径细 3/4 圆（内螺纹反之），引线 `M36×2-6g↓14`（单件不加 `1×`；内螺纹 6H）。
- **剖视/外形侧视螺纹画法**（`build`，视图绘制前）：凡视线轴≠螺纹轴的视图（剖切面过轴，或外螺纹的非剖视外形视图）里：删掉螺纹带（轴向=螺纹区间、横向=±大径/2+0.6）内 OUTLINE 与 HIDDEN 层的螺旋面乱线/圆/弧；重画：外螺纹 大径粗实线、小径细实线、终止线粗实线只画在材料带（不穿内孔）；内螺纹 小径粗实线、大径细实线。内部螺纹的轴向区间取「孔段合并区间中长度≈NX 螺纹包围盒轴向长度」的那些（M16 两侧各一段不再横穿型腔）。
- **对称轴剖切失效修复**：kit 的布尔剖切在 x=0（回转体对称面）切不动（体积≈原、hatch_loops 空、outline 仍是整件）；新增 `_section_from_loops` —— 用 `BRepAlgoAPI_Section` 求交环重建剖视：OUTLINE=环边界、hatch_loops=环、bbox=环包围盒；`_auto_section` 与 build 的显式 section 路径在 kit 环为空时都走它。泵体 A—A 现在是真的中心剖视轮廓（之前 outline 是整件外形、只靠兜底环填剖面线）。
- **验证**：导向轴套 `out1`（nx_drawing A3：front+end）end 视图 M36×2-6g↓14 引线 + 外螺纹圆画法，front 外形视图螺纹带呈「粗大径+细小径线」、螺旋面乱线清掉；`sec_out`（rules `section_view`={"view":"front","cut_origin":[0,0,0],"symbol":{"view":"end","axis":"v","value":0,...}}）A—A 剖视图外螺纹画法（终止线仅材料带）；均 0 ERROR / 2 WARN（`FLOATING_DIM_TEXT` '1'/'Φ25' 是孔组明细表文字被审计当尺寸，待查）。泵体 A2 `out_threads` 0 ERROR / 0 WARN；单测全过；13 件回归 13/13 ok / errors 0（warnings 8 既有）。
### 修复 · 阶段 52 内螺纹重复记录生成假外螺纹（重复引线 + 视图多出螺纹框）
- 现象（泵体 A2）：end 视图出现两条 M5 引线（`M5×0.8-6g↓20` + `6×M5×0.8-6H↓20`），back 视图右上多出一个矩形"螺纹带"（用户疑为局部剖）。
- 根因：NX 每个螺纹孔各一个 Thread 特征（M5 共 6 条记录）；`_attach_threads` 第一条挂到孔组后，其余记录找不到空闲孔组 → 掉进「外螺纹」分支，在 `summary.cylinders` 找到 d≈5 的圆柱 → 生成假 `threads_external` 条目（6g）→ 轴视图多一条引线 + back 视图把它当外螺纹画出螺纹带。
- 修复：`_attach_threads` —— 内螺纹记录（`external=False`）匹配不到孔组或对应孔组已挂过 thread 时直接 **continue**，不进外螺纹分支；只有 `external=True`（NX DETAILED_THREAD / Shaft Size）才走外螺纹。
- 结果：泵体 A2 `out_threads` end 视图只剩 `6×M5×0.8-6H↓20` + `M36×2-6H↓14`，back 视图红框矩形消失（全剖模式本来就没有局部剖窗口）；0 ERROR / 0 WARN；导向轴套 out1/sec_out 外螺纹不变（0 ERROR / 2 WARN 既有）；单测 +1 全过。
### 新增 · 阶段 53 全剖模式启用局部剖窗口（优先非剖视图）
- `kit_render.build`：`section_style == "full"`（默认）也生成局部剖窗口：
  - 先遍历 **非剖视图**（不在 section/extra_section 替换视图里的 views，且 view_axis 有该视图）调用 `_section_style_override(local)` → 有窗口就用它；
  - 所有非剖视图都没有可用的 → 退回剖视图上开（与局部剖模式一致）；
  - `_section_style_override` 加 `sec_meta_view`：孔"已表达"判定用现有剖视（如 front A—A）的切面，而不是 tgt 自己；槽若已被现有剖视表达（切面法向=槽走向轴且切值在槽跨度内）不再开窗；窗口内剖面 HLR 环为空时走 `_section_from_loops` 兜底重建。
- 效果（泵体 A2 `out_threads`，full）：局部剖窗口落在 **back（非剖视）** 视图上（1 个窗口，围绕 6×M5×0.8 螺纹孔，波浪线+剖面线+孔剖面；0 ERROR / 0 WARN）；front A—A 全剖不再承担局部剖。导向轴套 out1（无剖视）无窗口；sec_out（end 视图不含孔轴）无窗口。13 件回归 13/13 ok / errors 0（warnings 8 既有，无新增）；单测全过。
### 新增 · 阶段 54 局部剖触发规则 + 窗口内螺纹国标简化 + 无剖视也开窗 + 自动半剖
- **孔"已表达"判定收紧**：`expressed = 有视图沿孔轴看（圆可见）且 现有剖切面过孔轴`（不再对单段/通孔豁免）→ 未被任何剖切面剖到的孔（泵体 4×Φ10 底部通孔）也触发局部剖窗口。
- **局部剖窗口内螺纹按国标简化画法**（`_section_style_override` 的 wins 循环）：窗口内螺纹带删去真实螺旋面轮廓；重画内螺纹 小径（牙顶）粗线 + 大径（牙底）细线 + 终止线（粗）；剖面线止于牙顶（把孔截面作内环加入奇偶剖面区）；外螺纹 反之（大径粗/小径细）。
- **无剖视时也启用局部剖窗口**：`full` 且无任何剖视时，只对「相对视图较小」的未暴露特征开窗（特征尺寸纸面 < 8mm 或 特征纸面 / 视图最小边 < 0.3）；大特征（如泵体内腔）不开窗。
- **自动剖视样式**（未显式给 `section_style` 时）：已有剖视 + 零件对称（回转件，或剖切点=包围盒中心）+ 最大孔/沉孔径纸面 ÷ 视图最小边 ≥ 0.2 → **半剖**（`half`）；否则 `full`。泵体自动判为 half（front A—A 变半剖：左半外形、右半剖面、中心线点画线）。
- 局部剖窗口（full/half/local）统一优先开在**非剖视图**，无可用非剖视再退回剖视图。
- **验证（泵体 A2 `out_threads`）**：`style=half`，`section_windows=[{"view":"back","windows":[[9.5,57.23,19.5,79.5],[-42.5,0,-27.5,16.5]]}]`（back 视图：M5 螺纹孔窗口 + Φ10 底部通孔窗口，均带波浪线/剖面线；M5 窗口螺纹为国标简化画法）；0 ERROR / 0 WARN。13 件回归 13/13 ok / errors 0（warnings 8 既有）；单测全过（`ov_h3` 补 section_meta）。
### 修复 · 阶段 55 半剖分界改为「视图对称轴」（不再固定左右中位）
- `_section_style_override(style="half")`：分界线取视图对称轴而不是 bbox 的 u 中位：
  - 回转件：取回转轴（`primary_axis` + `primary_axis_point_mm`）在视图中的位置 —— 回转轴在视图里水平（轴 = u 方向）→ **上下半剖**（分界 v=const，上半外形、下半剖面）；回转轴竖直（轴 = v 方向）→ 左右半剖（分界 u=const）；
  - 非回转件：用轮廓点集对 u 中位 / v 中位做镜像匹配（容差 2% 或 0.5），≥90% 命中才认；
  - 都不满足时退回原 u 中位。
  - 返回 `center_u`（竖分界）或新 key `center_v`（横分界）；绘制循环两向都画点画中心线。
- 效果（泵体 A2，half）：A—A 分界为**水平中心线 v=0**（回转轴 z 在 front 视图里沿 u）—— 上半外形视图、下半带剖面线（含中心孔等），中心点画线与分界重合；0 ERROR / 0 WARN；13 件回归 13/13 ok / errors 0（warnings 8 既有）；单测全过。
### 修复 · 阶段 56 半剖外形半边露出了螺纹/内部轮廓线
- 现象（泵体 A—A 半剖）：上半（外形半边）出现螺纹/内部轮廓线（用户红框）。
- 根因：阶段 51 的「剖视螺纹画法」块对剖视目标视图**直接向图纸画**牙顶/牙底/终止线（不知该视图被半剖 override 覆盖），线画在整个视图上；同时半剖剖半边用的是真实剖切轮廓（含螺旋面线）。
- 修复：
  1. `build` 的剖视/侧视螺纹块：`if _vn in overrides: continue` —— 有 override 的视图不再直绘螺纹线；
  2. `_section_style_override(half)`：剖半边内做螺纹简化（清真实螺旋面线、画牙顶粗/牙底细 + 终止线、内螺纹剖面线止于牙顶→孔截面作内环加入奇偶剖面区）；外形半边保持纯外形 HLR（include_hidden=False，无螺纹/隐藏线）。
- 效果：泵体 A—A 半剖上半外形干净、下半剖面（+简化螺纹）；0 ERROR / 0 WARN；13 件回归 13/13 ok / errors 0（warnings 8 既有）；单测全过。
### 新增 · 阶段 57 补全尺寸标注（包围盒 + 孔距 + 台阶）+ 孔组明细表上移
- **补全尺寸标注**（只对「多孔自动半剖件」：`section_style == "half"` 且 `views ≥ 3` 且孔组 ≥ 4，避免简单件拥挤）：
  - 端视/后视的总体宽高尺寸（泵体 end 90×90、back 90/79.5）；
  - 非螺纹孔引线标注（`4×Φ10↓14`；带沉孔 `Φ20 沉孔Φ38↓51.5`；螺纹孔已有 M 规格引线）；
  - **孔距**：轴视图上每个孔组中心到视图中心线（u 中心线/ v 中心线）的水平/垂直距离（泵体 Φ10 → 35/35；M5 → 14.5/25.1；中心孔跳过）；
  - **台阶尺寸**：沿主轴的轴向坐标链（取非螺纹孔段端点、沉孔、槽 face/floor，仅 ≥6mm 段）标在前视下方（泵体：14（法兰/底台阶）、51.5（Φ38 深））；末段不标避免与总长 79.5 构成封闭尺寸链。
- **孔组明细表上移 22mm**（`draw_generic_table` top_left y 加 22），不再压标题栏。
- 验证：泵体 A2 `out_threads`：0 ERROR / 0 WARN；13 件回归 13/13 ok / errors 0（warnings 14：原 8 + 6 条新告警来自孔组明细表单元格 '1'/'Φ10' 被审计当浮空尺寸与文字碰线，非阻断，待后续处理）；单测全过。
### 新增 · 阶段 58 直径台阶 + 孔距链 + 孔表文字审计豁免
- **直径台阶（Ø）**：自动半剖多孔件在轴视图（端视图）上，取 `summary["cylinders"]` 中轴线=主轴、直径 ≥8 且不是孔/沉孔/螺纹面直径的圆柱 → `add_diameter_dim`（泵体 → **Φ68**，由外/内腔圆柱而来）。
- **孔距链**：轴视图上对矩形阵列孔组（非螺纹、positions 有两个不同 u 或 v 值）→ 标孔中心间距（泵体 4×Φ10 → **70 / 70**，放在总尺寸 90 外层，offset ±corridor*2.05）；「孔中心到中心线」的 35/35、14.5/25.1 保留。
- **孔表文字豁免**：捕获孔组明细表 bbox/单元格文字（`draw_generic_table` 返回值）；审计 issue 中 `FLOATING_DIM_TEXT/TEXT_LINE_COLLISION/TEXT_OVERLAP/TEXT_CROWDING` 且 bbox 中心落在表框内（±2mm）的 → 豁免，并从 audit 计数重算 errors/warnings/passed。
- 验证：泵体 A2 `out_threads`：0 ERROR / 0 WARN（端视图 90×90、70/70、35/35、14.5/25.1、Φ68、4×Φ10↓14、M36、6×M5）；13 件回归 13/13 ok / errors 0（warnings 7，较基准 8 少 1）；单测全过。
### 新增 · 阶段 60 装配图：视图组 / 装配剖视 / BOM+球标 / 子件螺纹 / 装配局部放大
- `nxworker.cmd_drawing_kit`：检测装配（`ComponentAssembly.RootComponent.GetChildren()`）；收集子件清单（`AskComponentData`：名称/装配原点/路径）→ `assembly={"enabled":True,"components":[...],"threads":[...]}`；尝试子件 Thread（原型/按路径 OpenBaseDisplay 后 `_collect_threads`）。
- `kit_draw.build_job/render` 增加 `assembly` 参数 → `_kit_job.json["assembly"]`。
- `kit_render.build`（`_asm_mode`）：
  - **视图组**：取投影面积最大的轴向为基础视图 front（eye=该轴，xr=下一轴），俯视图 top =（eye=eye×xr, xr 同）；views=["front","top"]。
  - **装配剖视（半剖）**：front 视图中心剖（cut_origin=装配包围盒中心）；装配 STEP 大（8.2MB、含真实螺纹螺旋面）布尔剖切超时 → 改用 `BRepAlgoAPI_Section` 求交环 + `_section_from_loops` 重建（实测 47s/35 环/4.1 万点）；剖切符号画在 top 视图；section_style 强制 half（斜/不规则对称时回落 u 中位）。
  - **装配不生成孔组明细表 / 不生成零件专用孔引线 / 尺寸补全 / 局部剖窗口**（`not _asm_mode` 门槛）；装配局部放大改用 `_asm_details`：按组件装配原点聚类，**只对 ≥2 个非紧固件零件的组合**出放大图（螺钉/螺栓/螺母/螺柱/垫圈/弹簧垫/平垫/销/挡圈/卡簧/O形圈/密封 等按名称排除）。
  - **BOM 明细栏**（`draw_generic_table` 列：序号/代号/名称/数量/材料，按名称归并数量，标题「明细栏」放在标题栏上方）+ **球标**：每个零件组序号画圆圈（半径 4.5mm，细实线）+ 引线指向该组件装配原点投影（front 视图），绕视图按序号错开；序号自动编号。
- **验证（`阶段59-装配A2出图/out2`）**：14 组件 → BOM 12 行（弹簧塞×2、阀体1、阀体、销轴、手摇曲柄、手柄曲柄、柱塞2、偏心轴、支撑板×2、导向轴套、固定板、泵体）；视图 front/top + 半剖 A—A；局部放大 3 张（2:1）；球标 1..12。
- **已知问题**：子件 Thread 特征仍未取到（原型 Features=0、OpenBaseDisplay 后也为 0——NX 批处理下子件特征未加载）→ 螺纹处仍是真实螺旋面黑块；装配渲染仍报 2 ERROR / 若干 WARN（文字重叠、图元出框、剖切符号未配对标题等），需继续调；一次渲染约 8 分钟（装配 Section 47s + 4 万点绘制/剖面线）。
### 更新 · 阶段 61 装配球标分散到各视图 + 球标数字豁免
- 球标分配：每个 BOM 行取首个组件的装配原点，投影到 front/top 视图，落在某视图 bbox 内的为候选；多候选按序号交替分配（**分散到各视图**）；无候选则按序轮换。球标沿所属视图外围环布（角度均分、半径 1.0~1.19 倍视图半宽/半高），位置夹在 (22,12)~(W-12,H-12) 内；引线从组件投影点到气球边缘。
- 球标序号（纯数字圆圈）被审计判 FLOATING_DIM_TEXT 的豁免：`_balloons` 列表 + 消息 "'N'" 匹配；豁免块在无孔表（装配）时也运行（`if _table_bbox or _balloons`）。
- 结果（装配 A2 `out2`）：球标 1..12 分布在 front 与 top 两个视图周围（如 top 上 3/4/8/11、front 上 1/2/5/6/7/9/10/12）；从 14 WARN 降到 **0 ERROR / 2 WARN**（仅剩 `GEOM_OUT_OF_BORDER` 40 条 与 `SECTION_UNPAIRED_LABEL`）+1 INFO。
### 修复 · 阶段 62 装配图出框 + 球标视图外就近摆放 + 引线避交叉
- **明细栏出框**：BOM 列宽 14+34+60+18+44=170，x = 图框右边(宽-10) - 170 → 右边缘 = 宽-10（之前 180 宽到 宽-3 越框）。
- **视图出框**：装配视图间距 `gap = min(gap, 24)`（front+top 两块总高不再超可用高度）；球标环/引线夹在内图框内。
- **球标改为视图外就近摆放**：候选 = 以组件投影点为中心、半径 8..120（步 4）× 角度每 15° 的网格；条件：在内图框内（左25+8 / 其余 10+8 余量）、**不在任何视图 bbox(+2mm) 内**、不压明细栏/标题栏/技术要求区、不与已放球标重叠（<2r+2mm）、引线不与已放引线相交（`_segs_cross`）；按半径从小到大取第一个 → 就近且不交叉、全在视图外。fallback 取远点并夹在图框内。
- 结果（装配 A2 `out2`）：**0 ERROR / 0 WARN**（+1 INFO DENSE_HIDDEN_LINES）；球标 1..12 全部在视图外（top 4/11/2 上、5/9 下；front 6/3/7/10/12/8 等环绕）；明细栏/视图均在 A2 内图框内；A—A 标题可见并配对。
### 修复 · 阶段 63 非俯仰视图 +z 朝上 + 球标避免正交摆放
- **视图定向规则**：除 top / bottom（俯/仰视图）外，所有视图竖直方向 +z 朝上 —— 水平视线 e 时取视图水平轴 `xr = z × e`（则 `up = e × xr = +z`）；装配基础视图（投影面积最大轴）同样按此取向，俯视图 eye=+z、xr 同基础视图；`end` 视图（主轴水平时）同样 +z 朝上。所有按 view_axis 计算的剖切符号/尺寸/引线自动跟随。
- **球标避免正交**：球标候选角度去掉 0°/90°/180°/270°，只用斜向角度（45/135/225/315、30/60/120/150/…、15/75/105/…），仍保持视图外、就近、避让、引线不相交；装配 A—A 标题 `label_gap=8`（不越出/不压线）。
- 验证：泵体 A2 重跑（视图转 +z 朝上）0 ERROR / 1 WARN（既有 '70' EXCESSIVE_DIM_OFFSET 42.4）；装配 A2 `out2` 重跑见后；13 件回归待跑。
### 新增 · 阶段 64 横板两视图横向排布 + 螺纹兜底几何识别 + 坐标轴说明
- **横板两视图横向排布**：`len(views)==2` 且图纸宽>高 → 手动 rel：v0 左、v1 右（gap 分隔），块宽=w0+gap+w1、块高=max(h0,h1)；装配 front+top 左右并排（columns=2）。13 件回归 13/13 ok / errors 0（warnings 8）。
- **+z 朝上**：规则已覆盖剖视图——剖视投影用 view_axis（已归一化 `xr=z×eye`），A—A 剖视即 +z 向上；俯视图（eye=+z）为 x/y 平面不含 z（符合定义）。STEP 与 .prt 坐标一致（装配 bbox x151.5 × y100.8 × z159.5，z 高度）。
- **螺纹兜底几何识别** `kit_render._geom_threads(summary)`（NX 子件 Thread 取不到时启用）：`summary.cylinders` 中找同轴（平行+轴距≤0.5）、轴向重叠率≥70%、长度差≤35%、直径差 0.3~3.0mm、且长度/大径≥3mm 的圆柱对 → 螺纹（大径=max、小径=min）；沉孔两圆柱深度差距大被排除；**无螺距 → size 只写 `M{大径}`（不标 ×螺距）**；内/外按是否匹配孔组判定。调用：`_attach_threads` 后若无任何 thread 挂上 → fallback；NX Thread 仍为首选。
- 泵体 `_geom_threads` 自测：识别 M36（35/36）、M16×2 两侧、M5×6 → 与 NX 一致（不标螺距）；Φ10/Φ20 沉孔对不误判。
- 装配 A2 `out2`（fallback 后）：出现 `M16-6H↓14.13`、`M5-6H↓19.77` 等（无螺距）；之前误报的 M10-6H↓0.71（倒角短圆柱对）已加长度/大径 ≥3mm 过滤。
### 修复 · 阶段 65 装配非剖切视图不画隐藏线（俯视图只外轮廓）
- 用户澄清：NX 图一俯视为 X-Y 平面（z 朝屏幕外），图二前视为 X-Z 平面（z 朝上）——与 kit 的 top / front（A—A）一致；之前俯视图看起来像剖视，是因为非剖切视图带了隐藏线（虚线）+真实螺纹密线。
- 修复：`_asm_mode` 下 `want_hidden = False` → 非剖切视图只有可见外轮廓（内部不可见）；剖视/局部剖内容只来自 A—A 半剖。俯视图现在只余外轮廓（框体、手柄等可见边）；螺纹密集线基本消除（仍余 2 处小黑块）。
- 结果：装配 A2 `out2` 0 ERROR / 2 WARN（`M5-6H` 34.5mm、`M16-6H` 41.8mm 引线偏移略超）+1 INFO。

### 修复 · 阶段 71 阶段 70 遗留 WARN 清零（泵体 / 固定板 / 柱塞2）

- **固定板孔标注压线（2 处 `TEXT_LINE_COLLISION`）**：横板两视图（top/front）左右并排时，孔组引线统一放 top 右侧会被 front 视图占住。新增避让：标签框与其它视图纸面矩形/图框边界相交时改放 top 视图上方（elbow 在视图左缘内 4mm，按锚点相对位置向左/右展开，按实测文字宽度校验）。
- **固定板 `'80'`/`'10'` 过密、柱塞2 `'85'`/`'63.2'` 重叠**：孔位坐标链只比总长内收 0.2×corridor（A4H≈2.7mm < 字高）。链偏移改为 `max(1.15c, 1.65c-4.6)`（c=corridor），与总长线至少错开 4.6mm。
- **泵体 `EXCESSIVE_DIM_OFFSET 'M16×2-6H深20'` 29mm>28**：轴向视图螺纹孔引线为避剖切符号改放视图右缘+10，改为右缘+6。
- 验证：实训装配 10 件按阶段 70 `_kit_job.json` 重渲，全部 **0 ERROR / 0 WARN**（泵体 0/1、固定板 0/3、柱塞2 0/1 清零，其余 7 件不变）；`阶段70-实训装配零件图/阶段70-验证记录.md` 第 7 轮。

### 修复 · 阶段 72 阀体内螺纹长度取错、内部特征被掩盖

- **半剖 override 分支区间选择未同步**：`_section_style_override` half 分支内螺纹只按长度匹配（bbox=None → 整段 0..34），未同步阶段 70 的「段直径≈大径选段」；外螺纹未同步 bbox 优先。已补齐。
- **逐项「清理+重画」互相覆盖**：后一项螺纹的清理矩形把前一项刚重画的简化线裁掉（阀体内螺纹被外螺纹覆盖）。改为先统一清理所有螺纹区、再统一重画（`_simplify_section_threads` 与 half 分支）。
- **假外螺纹**：`_attach_threads` 对类型未知（`kind_known=false`）的记录，若同规格内螺纹孔组已挂 `thread` → 判为重复记录，不再把内孔圆柱当外螺纹大径（去掉阀体假 `M10×1.5-6g` 及重复标注）。
- **剖面环缺失**：kit `hatch_loops` 只取平面截面面，剖切面过螺纹/回转轴时右段整块缺失 → 内螺纹内环孤立被 even-odd 填满内孔。`_simplify_section_threads` 新增 `cylinders` 参数，按圆柱轴向分段把缺失段补成矩形剖面环（内半径=牙顶 mn/2、外半径=该段最大圆柱半径），已补环的内螺纹区不再追加内环。
- 验证：阀体 `0/0`（内部 Φ3 孔、凸缘、Φ8.5 底孔、内螺纹 21.63..34 牙顶粗/牙底细、M16 外螺纹 22..34 均正确，假 M10 外螺纹标注消失）；10 件全部重渲 0 ERROR / 0 WARN。
- 补充：图上实际绘制螺纹线的是 build 内另一套 `THREADBLOCK`（剖视图螺纹画法，3930~）——其内螺纹区间同样只按长度（bbox=None 回退整段）、外螺纹用 `axial_range`（错位），并删掉清理矩形内的孔轮廓线。已同步「按直径选段」+ 外螺纹 bbox 优先；阀体剖面恢复真实形状（Φ3 孔、锥面、Φ8.5 底孔、内螺纹 21.63..34、外螺纹 22..34）。

### 修复

- **阵列孔不再被剖开**：导轨 38 孔 / 台面 40 孔 / 鞍座 70 孔剖开后产生十几个孤立剖面环，审计报 `SECTION_ISOLATED_HATCH_ISLAND`。孔数 ≥16 时跳过剖视。
- **大件压标题栏**：143×150 的件在 A4H 上按 1:1 放，视图块与右下 180×56 标题栏横向重叠，审计报 `TEXT_OVERLAP`。视图块与标题栏重叠时整体上移。
- **kit python 探测**：`E:\GRAPH\nx_work\*\venv` 这种"kit 测试文件夹带 venv"的布局原来探不到（只找 kit 同级的 `.venv`）。现在也会扫 `GB_DRAWING_KIT_VENV_ROOTS` / `E:\GRAPH\nx_work` / `D:\dsh\work\nx` 下的 `*/venv`。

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
