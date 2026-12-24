# Cycles 实时 Alpha Mask 按 ID 提取

## 使用

1. 在 **别馆 → 灯光合成 → 创建 Alpha Mask 节点组** 准备两个组，或者在对应节点编辑器的 **别馆** 侧栏直接添加。按钮只添加组，不接线或改变场景设置。
2. 在材质的实际 Cycles Material Output 前，插入 **Alpha Mask · 材质编码**。原 Shader 接组的 Shader 输入，组输出接 Surface。Mask ID 默认 0，按区域填 1、2、3。共用同一 ID 的不同材质会进入同一个选区。
3. 在合成器添加 **Alpha Mask · 按 ID 提取**，将同一场景、同一 View Layer 的 **Render Layers → Alpha** 接入，填写对应 ID。可将 **Mask** 接至 RGB Curves 的 Factor。
4. 实时检查使用 Cycles 的 Rendered 视口和 Combined 通道，合成选 Camera（进入相机视图）或 Always。先将 Mask 接 Viewer。如视口仍读主输出，可暂时把 Mask 也接到当前合成组的 Image 输出，检查后恢复。

接入口前查看材质的使用对象和场景实例。跨场景复用时，可用 Shader Attribute（View Layer）读取目标场景的自定义整数属性，再把 Fac 接到 Mask ID。其他场景缺省返回 0。薄雪或贴花遮住目标时先查可见表面；需要纳入同一个 ID 时，可以在原 Shader 和已编码 Shader 之间按覆盖层的原 Alpha 再混合，必要时按镜头乘距离选区。轮廓的抗锯齿或透明叠层会混合多个 ID，可能需要对用于调色的 Mask 轻量收边。

## 实现与验证

- `core/alpha_mask.py`：材质端用 `ID × 0.0005` 混入 Holdout；合成端用 `Alpha × -2000 + 2000` 和 Compare（Epsilon `0.495`）。两组均用整数 ID，材质默认 0，合成默认 1。保留 Alpha=0 给完全透明背景。
- `ui/bekkan/shader_panel.py`、`ui/bekkan/geometry_panel.py` 添加当前编辑器入口；`ui/bekkan/light_compose_panel.py` 添加成对创建入口；`core/__init__.py` 注册。蛙灾界面无新入口。
- `tools/test_alpha_mask.py` 直接使用插件生成组，用四块不透明面片、共用 ID 的门框和两帧动画验证。Alpha 样本使用 32 位 OpenEXR；8 位 Alpha 无法保留 `0.0005` 的 ID 间距。
- Blender 的着色器和新版合成器均通过 `ShaderNodeMath` 创建 Math。合成测试分别适配 5.2 的场景合成节点组和 5.3 的效果栈。
- 5.2.5 LTS 和 5.3.1 Cycles：Film Transparent 开关两种状态均取得约 `[1.0000, 0.9995, 0.9990, 0.9985]`；ID 1、2、3 的面片内区判定均为 1，其他内区为 0。共享 ID、门洞留空、动画第 20 帧跟随均通过。实际视口切换 ID 1、2，通过截图核对；两边的编辑器添加按钮保留原连接。
- 用 5.2.5 的 `tools/build_alpha_mask_nodes.py` 导出 `core/alpha_mask_nodes.blend`，文件只含两个节点组。合体版和别馆版的 zip 均已核对包含该文件，可直接从文件追加。插件按钮本身使用同一份 Python 定义创建组。
- 目标镜头尚未指定。本次验证使用独立测试文件；接入真实镜头后再检查透明覆盖、轮廓和原输出。若交付需要普通透明 Alpha，另行恢复或专门输出。
