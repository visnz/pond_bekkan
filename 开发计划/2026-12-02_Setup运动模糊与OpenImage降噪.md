# Setup 运动模糊与 OpenImage 降噪

## 目标与范围

用户要求 setup 打开 Eevee/Cycles 两种引擎的 Motion Blur，并将 Render 降噪器改为
OpenImageDenoise。本轮只改 New/Bekkan setup 及相关验证和记录；Mixed/Pond 模块及
共同维护清单不变，已有 Lookdev/材质细化未提交内容保留。不操作用户工程或提交推送。
沿用已读取的个人 addon-development 技能、AGENTS.md 和合并对照清单。

## 修改

- `core/workspace_setup.py:render_settings_plan()`：新增
  `scene.render.use_motion_blur=True`，渲染降噪 `denoiser=OPENIMAGEDENOISE`。
  5.2/5.3 实际 RNA 确认运动模糊主开关属于 Render，两引擎共用，无需切换渲染器。
  视口仍为 OptiX，渲染和视口 GPU 去噪继续开启；原通道/预过滤/质量同步保留。
- `_SETTING_NAMES`：新增通用“运动模糊”中文报告项；沿用现有“修改/一致”、失败恢复
  和当前渲染器保留流程。渲染去噪算法报告沿用 OpenImageDenoise 名称。
- `tools/test_workspace_setup.py`：调整新算法预期、33项一致报告；验证两引擎下运动模糊、
  中文变化报告、重复执行、失败恢复。回退夹具从 OptiX/关闭运动模糊开始，确实覆盖新改动。
- `tools/test_workspace_setup_ui.py`：记录运动模糊到撤销快照，改从 Render OptiX 开始，
  核对真实按钮、原生报告、一次撤销/重做恢复新设置。
- 同步模块归属说明。没有改动 UI 布局、注册或场景搭建逻辑。

## 验证与试错

- Blender 5.2.5 LTS：完整 setup 后台回归通过，包含默认/空/已有场景保护、重复执行、
  报告、资源连接及故障回退。
- Blender 5.3.0：定向执行新降噪/运动模糊/报告/重复执行及故障回退通过；未重复运行
  与本次设置无关的5.3默认三件套识别全量检查。
- 两版本使用场景实例实际赋值，确认两个引擎下运动模糊开启，Render OIDN、Viewport
  OptiX 且 GPU 去噪开启，setup 返回后引擎保持。
- 5.2 隔离 GUI 验证真实 setup 按钮、报告三页、一次撤销/重做、重复执行和报告重开。
- 静态编译与 git diff --check 通过。没有实现试错导致的功能退让或待处理错误。
- 日志在 `temp/setup-motion-oidn52.log`、`temp/setup-motion-oidn53.log`、
  `temp/setup-motion-oidn-ui52*.log`，GUI结果为 `temp/workspace_setup_ui_result.json`。

## TODO

无本次功能遗漏。源码更新，用户当前运行窗口未自动重载；重载插件后再执行 setup。
