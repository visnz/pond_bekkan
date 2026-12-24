# 合成节点 Label → Name

需求是在合成和几何节点编辑器的别馆侧栏提供 Label → Name。核对发现几何节点脚本已有该入口。

- `core/node_tools.py` 增加当前合成节点树识别，复用 Label 改名、清空标签、开启 Show Options 和跳过 Frame/备注的操作器。
- `ui/bekkan/geometry_panel.py` 增加独立的合成节点脚本面板，沿现有别馆注册入口成对注册。两块面板根据当前编辑器显示。
- 扩展 `tools/test_node_labels.py`，以合成节点顶层和进入组后的编辑上下文验证操作器，以及几何和合成面板显示条件。Blender 5.2.5 与 5.3.0 后台均通过，5.2 的独立 GUI 验证合成侧栏绘制及实际操作器执行。
- 无待办。
