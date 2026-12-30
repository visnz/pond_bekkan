# 2026-11-29 运动曲线 Motion Style 内置（重写 blender_speed_curve 1.0.2）

## 目标与范围

把官方扩展 `blender_org/blender_speed_curve`（Motion Style 1.0.2）内置进本插件，并解决它
「选中整个角色骨骼就卡一分钟以上」的性能问题。范围只新增两个 Pond 模块 + 一个面板，
不动既有任何模块的行为。

上游的卡顿本质：每次重绘对**每条选中曲线**按 0.01 帧步长全量重采样 → 每条 2.5 万点、
5 万次 `fcurve.evaluate` → 再跑 4 轮纯 Python `[1,2,1]` 平滑（10 万次解释器循环）→
重建全部顶点上传，全程零缓存。选中 150 条曲线时单次重绘 ≈ 750 万次求值 + 1500 万次循环。

## 设计（按使用场景分层）

| 层 | 触发 | 策略 |
|---|---|---|
| 追踪集（默认） | 用户显式 `+` 加入的曲线 | 实时维护，单条点数上限 2 万；微调时只重算被改那条 |
| 全部选中 | 看整段动画的加减速形态 | 总点数预算 5 万 / 曲线均分，曲线越多步长越粗 |
| 缓存 | 曲线未变、视窗未变 | 键 = 关键帧指纹（crc32，含双侧手柄）+ 步长 + 视窗范围 |
| 滴灌 | 单帧预算 35ms 用尽 | 先用旧几何顶着并 `tag_redraw`，下一帧接着算；脏曲线排队首 |

不做线程：`bpy` 动画求值不是线程安全的，worker 里读 F-Curve 在撤销/重载时会崩。

**平滑直接删除**（临时脚本 `temp/test_smoothing_effect.py` 实测）：步长 0.01 时 4 轮平滑
与不平滑最大差 0.05%~0.47%（480px 图上 ≤2px，看不见）；步长 0.5 帧时把「保持后急停」的
直角抹掉 42%，1 帧时抹掉 83%——正好抹掉工具唯一要给人看的加速度突变。中心差分窗口
0.02 帧本身就是低通。

## 精度参数

面板上的「精度」为整数 0~3，步长 = 10^-精度（1 / 0.1 / 0.01 / 0.001 帧），默认 1；
`core/fcurve_speed.py` 的 `clamp_precision()` 再兜一层钳制（旧文件、脚本赋值、直接改属性
都拦得住）。精度只是目标值，硬约束是点数预算，面板底部实时显示**实际步长**，不静默截断。

## 修改文件

新增：

- `core/fcurve_speed.py` — 纯 numpy 采样层（指纹 / 采样 / 顶点打包），不碰 bpy
- `core/motionstyle.py` — Props、5 个 op、draw handler、缓存与滴灌
- `ui/pond/panels/motionstyle.py` — Graph Editor 侧栏「动画」页面板 + 追踪集 UIList

接线（既有文件，改动均为追加一行）：

- `core/__init__.py` — 注册表追加 `motionstyle`
- `ui/pond/prefs.py` — `MODULES` 追加 `("show_motionstyle", "运动曲线")`（16 → 17）
- `ui/pond/panels/__init__.py` — 子面板注册表追加 `motionstyle`
- `prefs.py` / `AGENTS.md` — 计数字样 16 → 17
- `开发计划/模块归属标注.md` — 补三个新文件的归属行

## 与旧版（已废弃的 `Documents/git/pond_bekkan`）的差异

- **UIList 从 core 搬到 UI**：本仓库 AGENTS 规定 core 禁止 Panel/UIList，旧版把
  `POND_UL_motionstyle_tracked` 放在 core，迁移时移到 `ui/pond/panels/motionstyle.py`。
- **热重载安全**：draw handler 句柄改存 `bpy.app.driver_namespace`，并在注册时先摘旧回调；
  `load_post` 回调按 `__module__` / `__name__` 清理同名旧函数。否则按本项目 F8 热重载的
  工作流，每 reload 一次就会多一层绘制回调（旧版重启才触发，问题没暴露）。

## 测试结果

Blender 5.3.0 本机实测（900 条曲线 × 30 关键帧，`fcurve.evaluate` ≈ 0.78µs/次）：

| 场景 | 首次采样 | 缓存命中 |
|---|---|---|
| 微调单条（精度 1） | 3.1 ms | 0.1 ms |
| 追踪 16 条（精度 1） | 46.9 ms | 0.2 ms |
| 常见 630 条 / 200 帧 | 188.7 ms | 8.1 ms |
| 极端 900 条 / 900 帧 | 326.9 ms | 10.6 ms |

用户给的硬指标是常见情况 ≤2s、极端 300+ 骨骼 / 900 帧 ≤60s，实测快两个数量级。
另已验证：整包 `register()` / `unregister()` 无异常、追踪列表存取往返（3 条 → 解析回 3 条）、
面板用到的图标枚举（`IPO_BEZIER` / `IPO_LINEAR` / `IPO_CONSTANT` / `TIME` 等）均在合法表内。

未验证：`-b` 下没有 GPU 上下文，shader/batch 的实际出图（曲线位置、颜色）需要人眼确认。

## 追加：按用户反馈改版（同日）

1. **面板从蛙灾挪到别馆**：`ui/pond/panels/motionstyle.py` 删除，改为
   `ui/bekkan/motionstyle_panel.py`（`BEKKAN_PT_motionstyle` / `BEKKAN_UL_motionstyle_tracked`），
   在 `ui/bekkan/__init__.py` 注册；模块开关 `show_motionstyle` 从 `ui/pond/prefs.py`
   的 `MODULES` 移到 `ui/bekkan/prefs.py`（蛙灾 16 / 别馆 9）。开关字段名不变，旧值继续生效。
   core 常驻，所以切模式时 props 与 draw handler 不受影响。

2. **精度范围 -2 ~ 2**：步长 = 10^-精度 → 100 / 10 / 1 / 0.1 / 0.01 帧。
   `MIN_PRECISION=-2`、`MAX_PRECISION=2`，`clamp_precision()` 越界兜底回 1。
   面板删掉「目标步长 10^-x = y 帧」那行说明。

3. **修 5.2+ 取不到 F-Curve 的隐患**：`_fcurve_collection()` 原来先试 `action.fcurves`
   再试 `anim_utils`。实测（`temp/probe_action_api.py`，Blender 5.3）
   `Action` 已**没有** `fcurves` 属性，现改为按 projects 既有写法
   `action.layers → strip.channelbag(slot) → bag.fcurves`，取不到再退化成该 strip 全部
   channelbag，最后才试旧版 `action.fcurves`。联调 `temp/test_motionstyle_live.py`
   实测 3 条曲线 → 追踪集解析 3 条、选中集 2 条、精度映射全部正确。

4. **绘制段改成自诊断**：回调里每一步早退都写 `_STATS["why"]`，异常写 `_STATS["err"]`
   并 `tick` 计数心跳；面板底部直接显示原因（「追踪集为空」/「取不到区域/视窗」/
   「顶点缓冲创建失败」/ 异常文本）。取不到视窗范围时退回场景帧范围继续画。

5. **建批兼容兜底**：`_make_batch()` 先喂 numpy 数组，失败退回 list 再试一次
   （`GPUVertBuf.attr_fill` 对 numpy 的宽松度各版本不一致）。

> 本轮仍未能验证的部分：`-b` 无 GPU 上下文（`gpu.shader.from_builtin` 直接报
> "GPU functions requires the gpu module to be initialized"），所以实际出图只能靠界面确认；
> 上面第 4 条就是为了下一次出问题时能一眼看到断在哪一步。

## 第二轮（00:55）：追踪集解析不到曲线的四层兜底

现象：面板起来了、开关也开了，追踪列表里 3 条 `rotation_euler` 都在，底部仍报
「本帧没有可绘制的曲线 · 原因：追踪集为空」。说明**加入时正常，解析回来时失败**。

`temp/probe_fcurve_paths.py` + `temp/test_tracked_resolve.py` 在 Blender 5.3 实测确认：
同结构的相机物体 + 物体级 `rotation_euler` 曲线，`_fcurve_collection` 与
`resolve_tracked` 都能取到 3 条，所以问题只出在「存下来的定位字段 ↔ 真实曲线」的匹配上。

改动：

1. **`_action_fcurves()` 拆出来，并处理「slot bag 存在但为空」**：原来只要
   `strip.channelbag(slot)` 不是 None 就用它，哪怕里面 0 条曲线；相机、复用 action、
   重建过 slot 的情况下这种空 bag 很常见，结果就是静默取到 0 条。
   现在空 bag 继续退化成该 strip 的全部 channelbag。
2. **NLA 兜底**：`ad.action` 为空（纯 NLA 驱动）时从各条带的 action 里取。
3. **`selected_fcurves()` 不再只认 `context.active_object`**：曲线编辑器显示的是
   所有选中物体，active 只是最后点过的那个；两者不一致时「全部选中」会一条都取不到。
   新增 `selected_fcurve_pairs()` 返回 `(所属物体, fc)`，加追踪集时用它写 `id_name`，
   从源头避免把曲线记到错误的物体名下。
4. **`resolve_tracked()` 四层兜底 + 会报原因**：
   按记录的对象名精确匹配 → 全库唯一匹配（物体改名/重建后仍能找回）→
   `data_path` 为空时按显示名反推（只认 `属性[下标]` 这种物体级形态）→ 仍失败则
   返回 `(项名, 原因)`，面板直接显示「找不到物体 X」/「X 里没有 rotation_euler[0]」。
   全库索引带 2 秒时效缓存，避免解析失败时每帧重建索引拖慢视图。
5. **UIList 标红 + 「清理失效项」按钮**：解析不到的项在列表里显示 ⚠，
   面板给出原因，并可一键删掉失效记录。

验证（`temp/test_tracked_resolve.py`，Blender 5.3）：正常 3/3、物体名记错 3/3、
空记录按显示名反推成功、全空记录给出可读原因、多物体选中集能同时取到两个物体的曲线、
NLA 驱动下取到 3 条。`temp/test_motionstyle_live.py` 回归全绿。

## 第三轮（01:15）：面板与绘制回调看到的不是同一个 Scene

现象（用户截图）：追踪列表里明明有 2 条 `location`，面板却报
「原因：追踪集为空（左侧选中通道后点 +）」——这句话只在 `len(props.tracked) == 0`
的分支里产生；另一张图里 Z 通道是选中状态，「全部选中」却报「当前没有选中的曲线」。
**两个作用域同时取不到数据，说明回调读到的 Scene / 选择状态和面板不是同一份。**

`bpy.context` 在 draw handler 里是「当前窗口」的上下文，多窗口/多场景时给出的
`scene` 可能不是用户眼前那个曲线编辑器的 Scene。修法是把面板变成权威上下文：

1. **`bind_ui_props()`**：面板每次绘制时把自己看到的 props 记到模块级 `_UI`，
   `current_props()` 优先返回它（`_alive()` 校验结构体是否失效），
   回调不再依赖自己的 `context.scene`。
2. **`selected_fcurves_in_scene(props)`**：「全部选中」在 context 取不到时，
   改为扫 `props` 所属 Scene 里所有动画物体的 `fc.select`（0.5 秒缓存）。
3. **双向诊断**：`_STATS["side"]` 记录回调侧的 `scene 名 / 记录数 / 取到数 / tick`，
   面板底部同时显示「面板：scene=X 记录=N」和这一行；不一致即可判定是上下文问题。
   空结果时每 2 秒往系统控制台打一行同样的信息，面板被截断也能查。

## 终局根因（01:20）：排序键当布尔用，采样从未发生

前面两轮都在猜上下文，真正的原因是**一行代码把排序键和布尔量混在了一起**：

```python
queue.append((0 if dirty else 1, fc, ptr, sig, entry))   # 旧
queue.sort(key=lambda row: row[0])
for dirty, fc, ptr, sig, entry in queue:                 # unpack 出来的是排序键
    if dirty:                                            # 0 → False
        ...采样...
if entry is None or entry["t"].size < 2:                 # entry 永远是 None
    continue
```

`0` 表示「脏、优先」，但它在循环里同时被当作 `dirty` 布尔值使用，于是：

- 越脏的曲线越被当成「干净」→ 直接跳过采样；
- 缓存永远为空（没有旧几何可顶），所以**什么都不画**；
- 耗时只剩指纹（~0.1 ms），`batches=0`、`pending=0`，且**不抛异常**；
- 面板只能显示上一帧残留的 `why`，看起来像「追踪集为空」，把排查引向了解析逻辑。

修法：排序键与布尔分离——`queue.append((dirty, ...))` +
`queue.sort(key=lambda row: not row[0])`（脏的 True 排前面）。

### 复现方式（不靠用户截图）

`temp/gui_probe.py`：**不带 `-b`** 启动真机 GUI，建相机 + location 关键帧，
把最大区域切成曲线编辑器、注册插件、填追踪集、`wm.redraw_timer` 强制重绘，
最后截图 + 打印 `STATS` 与逐段埋点 `_TRACE`：

```
blender.exe --factory-startup --python temp/gui_probe.py
```

修复前：`取到=3 / 缓存=0 / batches=0 / 0.1ms`，`skip location[0] entry=False`
修复后：`curves=3 / points=813 / batches=3`，截图上能看到青色速度曲线（峰值≈2.5，
与 0.1775×14.24 吻合）。`-b` 模式下没有 GPU 上下文，这条路只能这样验。

### 附带的两个加固

1. **每帧清空 `_STATS["why"]`**：成功时不清会把上一帧的原因留在面板上，
   这次就是被它误导了两轮排查。
2. **旧回调自动退休**：F8 热重载后旧函数对象仍挂在 `SpaceGraphEditor` 上，
   而 `importlib.reload` 复用同一份模块 globals，于是旧回调会重复画一遍、并写脏统计。
   `draw_speed_curve()` 开头比对「正在执行的 `__code__`」与「模块里现在绑定的函数」，
   不一致就直接 return，无需枚举 handler（Blender 没有这个 API）。

### 逐段埋点 `_TRACE`

`_STATS["trace"]` 保留：每帧记录 `curves / bounds / step / queue / batches`，
只保留摘要（不是每条曲线一行，900 条曲线时不能拼字符串）；
空结果时随控制台那行一起打印，下次这类问题不用再开 GUI 就能定位。

## 「全部选中」不该在没选中时画出曲线（01:28）

用户反馈：一条通道都没选，切到「全部选中」却画出 425 条（截图里通道行全是暗的，
只有物体名是高亮）。两个缺陷叠加：

```python
curves = selected_fcurves(context) or selected_fcurves_in_scene(props)   # 旧
```

1. **`or` 兜底把「空选择」当成了「上下文失效」**——恰恰是用户取消选择的那一刻
   触发兜底，把整个场景的曲线捞回来。空选择是合法结果，不能兜底。
2. **兜底扫描不过滤物体是否被选中**。`fc.select` 是粘的：切走物体后它仍是 True，
   而曲线编辑器只显示选中物体的通道，所以这些「看不见的选中」被算进来了。

修法：
- 兜底条件改为「`_graph_objects(context)` 连物体都取不到」才启用（真·上下文失效）；
- `selected_fcurves_in_scene` 只扫 `obj.select_get()` 为真的物体；
- 缓存键带上选中物体指针（原来只有 props 指针，勾选变化后 0.5s 内拿旧值）；
- 面板在「全部选中」下显示「当前选中通道 N 条」，0 条时直接写「左侧点通道名，或按 A 全选」。

验证（`temp/probe_select_scope.py` 无 GPU 断言 + `temp/gui_probe_select.py` 真机两阶段）：

| 场景 | 修前 | 修后 |
|---|---|---|
| 只选 A 物体、A 通道未选 | 0（context）/ 9（兜底） | 0 / 3（只算选中的物体） |
| 未选任何通道，真机画面 | 画出整场曲线 | `curves=0 picked=0` + 提示文案 |
| 全选 A 的通道 | — | `curves=3 picked=3`，正常出线 |


## 时间轴叠加 + 加速度曲线（01:30~01:55）

用户要求：曲线编辑器里所有曲线挤在一起看不清，希望时间轴也能显示；同时正式做加速度
曲线（速度 #4CD7D7，加速度 #FF8AD0）。并且明确「自动比例尺时 0 不一定在中线」——
按当前可见范围的实际 min/max 自适应，画面里有个 1000 的尖峰时才把比例尺撑到 1000。

### 结构

- `core/fcurve_speed.py`：`sample_speed` → `sample_motion(fcurve, start, end, step,
  with_accel=)`，返回 `(t, speed, accel)`；新增 `to_pixels()`、`fit_range()`；
  `sample_speed` 保留为包装（旧脚本还在用）。
- `core/motionstyle.py`：绘制拆成 `_collect()` / `_sync_entries()` /
  `_graph_draw_list()` / `_strip_draw_list()`，两个回调共用：
  `draw_speed_curve`（SpaceGraphEditor）+ `draw_strip_curve`（SpaceDopeSheetEditor，
  时间轴、Dope Sheet、Action Editor 都是这个 space）。面板统计分两侧记（`strip_*`）。
- `ui/bekkan/motionstyle_panel.py`：`BEKKAN_PT_motionstyle_timeline`
  （`bl_space_type = DOPESHEET_EDITOR`）继承同一套绘制函数，`timeline=True` 时
  隐藏「曲线幅度」（时间轴是自适应缩放，这个值只对曲线编辑器有意义）。

### 三个踩到的坑

1. **`view_to_region` 在 Dope Sheet 里不可信**：实测 `view_to_region(-14.4, 0)` 返回
   x=12000（区域宽 2100），画出来完全在屏幕外，看起来就是「回调跑了、统计有数、
   但一条线都没有」。改用 `region_to_view(0,0)` / `region_to_view(w,0)` 取左右边缘帧
   再线性插值，稳定。
2. **Dope Sheet 遗留的视图矩阵 y 是 0~1**（不像曲线编辑器是真实数值轴），
   不能直接吃。时间轴这一侧显式接管投影：`gpu.matrix.push()` +
   `load_projection_matrix(2/w, 2/h, -1, -1)`，自己按像素画。
3. **加速度不能沿用 0.02 帧的差分窗口**：`fcurve.evaluate` 返回 float32，
   4.19 这个量级的量化台阶 ≈ 4.8e-7，二阶差分要除以 h²，h=0.02 时假加速度
   ~1e-3，比真实加速度（匀速段 6e-4）还大——曲线变成一片 ±0.002 的锯齿。
   改用 `ACCEL_DELTA = 0.25` 帧，量化误差降到 ~1e-5，24fps 下抹掉半帧细节可以接受。
   另外**尖峰补点只在网格上算加速度、其余点插值**：尖峰点离关键帧只有 0.025 帧，
   拿 0.25 帧的窗口去求值等于跨着拐点算，会在每个关键帧炸出 30 倍的假尖刺。

### 缓存

键从 `ptr` 改成 `(ptr, xmin, xmax, step, with_accel)`：曲线编辑器和时间轴的可见范围
不一样（两个区域宽度不同），共用一份会每帧互相顶掉、反复重采样。两个回调各存各的，
指针回收时才清。

### 实测（Blender 5.3 本机）

| 场景 | 结果 |
|---|---|
| 单词采样 200 帧 / 步长 0.1（2595 点） | 只要速度 4.0 ms，带加速度 8.7 ms |
| GUI 4 条曲线首帧（曲线编辑器 + 2 个 Dope Sheet 区域） | ~180 ms（三次采样，之后缓存） |
| 缓存命中 | 3~4 ms/帧 |
| 无选中 / 关总开关 | 两侧都 0 条（统计同步清零） |

## 时间轴错位修复（02:25~02:50）

用户反馈：峰值在 35 帧，时间轴上却画到别处；缩放/平移只看到曲线整体挪动，比例尺也不跟着变。

**根因**：`to_pixels(t, v, t0, sx, x0, y0, sy)` 的算法是 `x = (t - t0) * sx + x0`，
而调用处传的是 `t0 = k_min`（采样起点）、`x0 = -f_left * sx`（左边缘偏移）。
`f_left` 被减了两遍，整条曲线右移 `|f_left|` 帧——视窗左边缘停在 -20 帧时就右移 20 帧。
缩放/平移改变的是 `f_left`，所以看起来「只是平移」。

**修法**：基准只留一个，`to_pixels(..., f_left, sx, 0.0, ...)`，
即 `x = (帧 - f_left) * sx`；顶点缓存 key 同步改成 `(sx, f_left, y0, sy, w, h)`。

**验证**：不依赖 GPU 的假 region/view2d 单测（`temp/test_strip_map.py`），
700px 宽、视窗 -20..80，帧 0/35/60 映射到 140/385/560px 并与反推帧一致；
GUI 截图里速度谷底落在 343px，按 `sx=7.803、f_left=-9` 反推正好 35.0 帧。

**纵向比例**：随可见范围重算本来就成立（`temp/test_strip_scale.py` 四组范围
均填满可用带，全平段退化成中线直线）。之前「比例尺不变」是错位造成的错觉：
画面里看到的曲线不是决定比例尺的那段数据。

## 面板消失（02:28）

用户侧「曲线编辑器 / 时间轴」侧栏的「动画」页整页不见，曲线仍在画。排查确认：
偏好 `mode=BEKKAN`、`show_motionstyle=True`、类注册正常，无法在干净实例复现。
F8 热重载或重复注册时 `register_class` 会抛 `already registered`，而
`ui/bekkan/__init__.py` 的注册是顺序直调——一处抛错，后面所有面板连同「动画」页
一起不注册，症状与用户描述一致。改为每项 `_safe()` 包裹 + `motionstyle_panel.register()`
幂等（先摘残留类再挂），并让 `module_enabled()` 取不到偏好时按「开」返回。

## 抗锯齿 / 按条数降透明度 / 加速度按需（03:10~03:40）

用户反馈：曲线叠得太乱、能抗锯齿吗、条数越多越淡（反比）、加速度不要一直出现。

### 1. 抗锯齿：换 POLYLINE_UNIFORM_COLOR

`UNIFORM_COLOR` + `GL_LINE` 在核心模式（Blender 4+）下 `line_width>1` 会被驱动夹成
1 像素，且没有边缘渐变——就是截图里那种硬边。改成 `POLYLINE_UNIFORM_COLOR`
（官方 `gpu_extras/presets.py:54` 同样用法）：顶点着色器把折线展开成屏幕空间四边形，
宽度走 uniform，边缘自带渐变。

```
shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
shader.uniform_float("lineWidth", 1.45)
shader.uniform_float("color", color)
```

两个坑：**零基准线必须用 LINE_STRIP 不能用 LINES**（该 shader 只在折线模式展开）；
拿不到 shader / 绘制抛错时置 `_GPU["aa_fail"]=True` 永久退回普通线条，面板会写
「已退回普通线条，无抗锯齿」，而不是每帧重试同一次失败。

### 2. 透明度随条数：alpha = 1/√n（下限 0.15）

1→1.0、4→0.5、16→0.25、64→0.15。两个 draw list 共用 `_curve_alpha()` /
`_with_alpha()`。比换颜色有效：叠十几条时靠透明度能看出「主线在哪」。

### 3. 加速度改成按需

- `show_accel` 默认 `False`。
- 但场景属性存进 .blend，改默认值对老工程无效 → 加 `props_version` 迁移：
  `< 2` 时强制关一次并写 2，之后用户在面板里手动打开会被尊重。
- 面板里加速度关掉时，`加速度幅度` / `加速度色` 置灰（`row.active = False`），
  少两个干扰项。

### 4. 面板「动画」页从来没出现过的真因

`bpy.types.<名字>` 在「名字被上一版模块的类占着」的情况下会返回一个没有 `bl_rna`
可注销、又占着名字的空壳。旧写法先 `getattr(bpy.types, 名字)` 探测是否已注册——
探测本身拿到的是空壳，`unregister_class` 抛错被吞，随后 `register_class` 撞
`already registered` 又被吞，结果：**面板从没注册成功，曲线却照画**（绘制回调在
core 层，和 UI 注册无关），面板里也就永远只有「没注册 / 没取到」的诊断。

改成把「真正注册过的类对象」存进 `bpy.app.driver_namespace`
（`_NS_KEY = "_pond_bekkan_motionstyle_classes"`），注册时按这批对象注销，
不再靠 `bpy.types` 反查。验证：连续 disable/enable 三次（等价 F8），
`BEKKAN_PT_motionstyle(动画)` 与 timeline 版始终在。

### 实测

| 项 | 结果 |
|---|---|
| alpha 表 | 1→1.0 / 4→0.5 / 16→0.25 / 64→0.15 |
| 4 条曲线 | 8 个批次，alpha 全 0.5 |
| 16 条曲线 | 32 个批次，alpha 全 0.25 |
| 老工程迁移 | 首次 register 后 `show_accel=False, props_version=2` |
| 反复关开插件 | 两个面板始终注册 |
| 抗锯齿 | 需要真机看画质；失败会自动退回并提示 |

## TODO

- 缓动滑块、精度、颜色都还是每帧从 props 读；如果以后加更多开关，考虑合并成
  一个 "style struct" 一次性取。
- 面板目前随「别馆模式」注册（`ui/bekkan/motionstyle_panel.py`）。合体版切到蛙灾模式时
  该页签会消失；若之后要两模式通用，得把它提到 `ui/` 层像 `mode_switcher` 那样常驻。
- 追踪项改名（物体重命名）后靠全库唯一匹配兜底；重名物体多时仍会失效，
  届时需要做「重绑定」（当前未做）。

## 「动画」页签在曲线编辑器里永远不出现（重启也没用）

**现象**：时间轴（Dope Sheet）侧栏有「动画」页，曲线编辑器侧栏始终只有
F-Curve / Modifiers / View / Anim_RT；曲线本身照画，日志里也没有注册失败。

**排查**：`bpy.types.Panel.bl_rna_get_subclass_py("BEKKAN_PT_motionstyle")`
能拿到我们的类，`poll()` 也是 True，但读区域里页签的动态枚举
（`region.active_panel_category`，赋值失败时会把合法项列出来）只有
`('View', 'Anim_RT')` —— 说明这个 PanelType 根本没进 GRAPH_EDITOR 的空间面板表。
注意 `bpy.types.<名字>.poll` / `.bl_space_type` 拿不到属性是**正常现象**
（内置面板也没有），要看 `bl_rna_get_subclass_py` 和区域枚举才准。

**根因**：面板继承。原写法

```python
class BEKKAN_PT_motionstyle_timeline(BEKKAN_PT_motionstyle):   # ✗
    bl_space_type = "DOPESHEET_EDITOR"
```

先注册父类（GRAPH_EDITOR）、再注册继承它的子类（DOPESHEET_EDITOR），
**父类的 PanelType 会被从 GRAPH_EDITOR 的面板表里挤掉**。实测三组：

| 注册顺序 | 曲线编辑器「动画」页签 |
|---|---|
| 只注册父类 | 在 |
| 父类 → 子类 | **消失** |
| 子类 → 父类 | 在 |

时间轴那边一直正常，所以看起来像「只有曲线编辑器坏了」。注册 `register_class`
本身不报错，重启也没用（每次启动都是同样的顺序）。

**修复**：两个面板改成兄弟，共用代码放进不继承 `bpy.types.Panel` 的
`_MotionStylePanelBase` mixin：

```python
class _MotionStylePanelBase:          # 纯 mixin
    bl_label = "运动曲线"
    bl_region_type = "UI"
    bl_category = "动画"
    @classmethod
    def poll(cls, context): ...

class BEKKAN_PT_motionstyle(_MotionStylePanelBase, bpy.types.Panel):
    bl_space_type = "GRAPH_EDITOR"

class BEKKAN_PT_motionstyle_timeline(_MotionStylePanelBase, bpy.types.Panel):
    bl_space_type = "DOPESHEET_EDITOR"
```

**验证**：启动后 `probe_kick2` 两侧均 `OK has 动画`；再连续
`ui.unregister()/register("BEKKAN")` 三轮，两侧页签都在，`poll=True`。

**顺带纠正上一次的误判**：`driver_namespace` 那套（存真实类对象）不是这个现象的
解药——它解决的是「热重载后名字被旧类占着」的问题；页签不出现是继承顺序问题，
两者无关。当时 `getattr(bpy.types, 名字)` 拿到没有 `poll` 的空壳其实是正常现象，
被当成了证据。

## 首尾外推尖峰修复

无修改器的关键帧曲线在首键之前和尾键之后通常做常量或线性外推。旧二阶差分在首尾横跨外推区，会把进入或离开这段运动时的斜率差算成尖峰。相机推拉样例在 568 帧的尖峰把加速度叠加线的比例尺拉大了约 12 倍。

`core/fcurve_speed.py` 在普通曲线首尾把加速度的差分窗口移回关键帧区间。两端不足 0.5 帧时按区间长度缩短窗口，区间外按零加速度处理。中间关键帧继续按原窗口采样，保留实际急停。带修改器的曲线继续按原方式求值，以支持循环等区间外运动。速度采样、关键帧和曲线编辑操作未改动。

- `tools/test_fcurve_speed.py` 覆盖首尾外推、非对齐采样网格、亚帧短区间、中间急停、修改器和速度一致性。Blender 5.2.6 LTS 和 5.3.0 的后台回归通过，另复跑母子线的速度与加速度一致性及别馆注册、启停、重载。
- 用镜头取样在两个版本的隔离 GUI 对照。修复前动画区间内的峰值约占整体比例尺的 9%，修复后约占 99%。同一视野中，按截图的加速度颜色统计，动画区间内的纵向跨度在曲线编辑器由 78 px 增至 839 px，时间轴由 3 px 增至 41 px。未重载日用实例或写入镜头工程。
