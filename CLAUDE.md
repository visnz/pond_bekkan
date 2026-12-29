# PondBekkan · 别馆

开发前阅读 [AGENTS.md](AGENTS.md)，按同一份维护、测试和提交约定执行。当前只有别馆入口。旧合并文档用于追溯历史。

## 常用命令

- `python build.py` 生成主插件 ZIP。
- `python build.py --analyzer` 生成可独立安装的工程分析工具。
- `python -m compileall -q .` 检查 Python 语法。
- `blender --background --factory-startup --offline-mode --disable-autoexec --python-exit-code 1 --python tools/test_reform_lifecycle.py` 检查注册、回退、重载和快捷键。使用独立 Blender 用户目录。

## 工程分析（analyzer）模块地图

- `core/analyzer/` 在 [core/__init__.py](core/__init__.py) 的 `_MODULES` 里**常驻注册**
  （`scene.analyzer_props` 的标记数据随 .blend 保存，重建界面时保留）。注意它的面板
  [ui/bekkan/analyzer_panel.py](ui/bekkan/analyzer_panel.py) 随别馆界面注册。
- 架构：[model.py](core/analyzer/model.py) 数据结构/评级常量 →
  [state.py](core/analyzer/state.py) ✓/× 标记 JSON 持久化 →
  [checks.py](core/analyzer/checks.py) 28 简单检查 + 8 深度检查（`run_quick`/`run_deep`）→
  [fixes.py](core/analyzer/fixes.py) 快速修复 → [ops.py](core/analyzer/ops.py) 操作符 →
  [props.py](core/analyzer/props.py) PropertyGroup。
- 关键防御：判断渲染引擎**只看 `scene.render.engine`**（`checks._engine()`），
  不能看 `scene.cycles`/`scene.eevee` 是否存在（常驻 PointerProperty 永不为 None，见
  `开发计划/工程分析功能 devPlan.md` D4）。图标用前查合法枚举（[analyzer_panel.py](ui/bekkan/analyzer_panel.py) `_icon()`）。
- UIList `draw_item` 签名必须含 `flt_flag=0`，否则真实 GUI 列表为空（devPlan D7）。
