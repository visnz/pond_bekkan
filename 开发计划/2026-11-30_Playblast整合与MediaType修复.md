# Playblast 整合与 Media Type 修复

## 目标与范围

将用户提供的同级 `playblast/` 插件整合进 PondBekkan，重点修复 Blender 5.x 在
Output → Media Type = Image 时设置 FFmpeg 报错。来源为 carlosmu 的 Playblast
1.3.0，沿用 GPL-3.0-or-later，来源和完整条款收录于 `core/playblast_assets/`。
原独立插件目录不改写，不自动关闭旧插件，不重载或保存用户当前工程。

已读取本项目 AGENTS.md、CLAUDE.md、合并对照清单及用户技能库的
`blender/addon-development/SKILL.md`。保留本次开始前 Git 拉取重载、Label→Name 等
未提交修改；本次没有 commit 或 push。

## 模块与接入

- `core/playblast.py`：独立场景 PropertyGroup、输出命名/缩放、临时设置保护、录制、
  回放、打开目录、版本、旧设置导入和旋转相机。core 无 Panel/UIList。
- `core/__init__.py`（New）：末尾追加常驻逻辑注册。
- `ui/bekkan/playblast_panel.py`：独立「别馆 → Playblast」侧栏与顶部快捷入口，右键
  入口可选；设置和快速覆盖共用绘制函数，两个 Panel 共用纯 mixin，互不继承。
- `ui/bekkan/panels.py`（Bekkan）：现有工具箱委托新面板 register/unregister。
  新面板在工具箱注册后注册，工具箱注销前注销。
- `tools/test_playblast.py`、`tools/test_playblast_ui.py`：隔离后台和真实 GUI 验证。
- `开发计划/模块归属标注.md`：同步新模块及既有容器职责。

最初曾询问是否修改 Mixed 的 `ui/bekkan/__init__.py`。随后确认可通过现有
Bekkan 工具箱管理独立面板，已向用户说明改用此方案。因此本次没有改 Mixed
注册中心、根偏好或 Pond 专属文件，也无需增改共同维护索引。没有改变颈椎拯救者
的恢复顺序。Playblast UI 仅别馆显示；切模式时 Scene 设置继续保留。

## 根因、修复与试错

1. 两版原生探针确认 `scene.render.image_settings.media_type` 有 IMAGE、
   MULTI_LAYER_IMAGE、VIDEO 三类；IMAGE 下 `file_format` 的合法枚举不含 FFMPEG。
   原插件在 try/finally 外写 FFmpeg，报错前输出路径等已经被修改。
2. 新实现先捕获设置，进入 try/finally 后切 VIDEO，再设 FFMPEG 和视频编码。
   成功、录制异常、配置阶段异常均走同一恢复路径。恢复先还原 FFmpeg，再恢复
   原 Media Type/文件格式/颜色模式/色深，然后路径、尺寸、叠加和帧/subframe。
3. 首轮只恢复显式修改的编码字段仍有差异：Blender 切到 VIDEO 会初始化
   video_bitrate/maxrate/muxrate/buffersize/packetsize。将这五项纳入快照后，两版
   ImageSettings/FFmpeg 的全部标量 RNA 前后比较通过，包括原值为 0 的隐藏字段。
4. 使用 `EXEC_DEFAULT` 在 3D 窗口区域同步录制；完成后核对生成的视频文件。
   播放器失败只报告警告，录制成功的文件保留，设置仍恢复。
5. 输出路径通过 Path 拼接；渲染路径是 `//output/output.png` 时取父目录。
   保留原插件偶数尺寸逻辑，百分比最小 1，避免原来的除零。
6. 5.x 不再提供 AVI_RAW/AVI_JPEG 文件格式，保留 AVI 容器；旧设置导入时分别转换
   为 AVI/FFV1、AVI/H264。其他原设置字段、默认值、快速覆盖和版本命名思路保留。
7. 新设置保存在 `scene.playblast_visn`，不增加第二个 AddonPreferences，也不侵占
   旧插件的 Scene 字段或 operator 名称。旧插件设置只在用户点击导入时读取。
   原插件启用时不注册重复快捷键；切换使用新版快捷键前先禁用旧插件并重载新版。
8. 旋转相机创建独立集合、相机与 pivot，不删除原有对象；用 5.x 分段 Action API
   遍历 fcurves 设置插值，避免已移除的 `Action.fcurves` 单一路径。
9. 持久化测试最初尝试 libraries.load 当前已打开的 .blend，被 Blender 拒绝；改成
   复制本测试创建的文件后加载副本。旧设置测试最初调用 addon_utils.enable/disable
   触发 Blender 扩展缓存同步，相关外部缓存操作因权限失败；改为仅在隔离实例注册
   旧插件偏好和属性，仅读取测试数据，不再触发扩展同步。
10. 旧相对目录导入暴露 StringProperty 缺少相对路径支持标记；使用 DIR_PATH 和
    PATH_SUPPORTS_BLEND_RELATIVE，两版均能保留 `//` 且无该警告。
11. GUI 测试通过真实工具箱入口断言已接入，再测试模式切换；展开内容使用 popover
    强制绘制。`wm.call_panel` 返回 INTERFACE，不能把它误判为必须 FINISHED。

## 验证结果

在隔离配置及 factory startup 实例中验证，不连接用户的 MCP 9876 工程。

- Blender 5.2.5 LTS、5.3.0 后台测试通过：PNG/RGBA16、JPEG/RGB8、EXR Multilayer/
  RGBA32、FFmpeg/RGB8；成功与故障注入后的完整设置恢复、无效 codec 配置失败、
  帧/subframe 恢复、版本/帧范围命名、透明 MOV/QTRLE、旋转相机分段 Action 及
  线性中间帧、参数保存/加载、回放切换、播放器失败、旧设置导入及旧值保持。
- 两版真实 GUI 从 Image/PNG/RGBA16 出发，实际生成两帧 H.264 MP4；解析文件确认
  MP4 容器、H.264 视频、64×64、2 帧，测试文件为 1624 字节；原输出仍为 Image、
  PNG、RGBA16、128×128、57%，前后快照一致。
- 切 Pond 后新面板注销，core op 与 Scene 参数仍在；切回 Bekkan 后两种面板及
  两条快捷键重新注册。截图与 JSON 在 `temp/playblast-ui-2/`、`temp/playblast-ui-3/`。
- 测试保存文件时宿主 OpenImageIO 缩略图缓存写入失败；.blend 保存、重新加载和
  MP4 导出均通过。未为此修改用户缓存或扩大权限。
- 静态 compileall、`git diff --check` 通过；四种 zip 构建通过并逐包检查 CRC。
  三个完整插件包的新源码、注册入口、来源说明与 GPL 条款均与工作区一致；工程分析
  独立包不含 Playblast。两版展开 popover 截图已检查，按钮及设置正常绘制。

## 未覆盖与后续

- 外部播放器真实启动未实测；测试通过替身覆盖正常及报错路径，GUI 录制关闭自动播放。
- 实际视频端到端验证使用 H.264/MPEG4；其他容器/编码由设置路径验证，未逐一实际编码。
- 需要先保存 .blend 才能录制/回放，沿用原插件行为。
- 原独立入口仍指向旧插件；使用整合后的「别馆 → Playblast」。可先导入旧设置，再禁用
  原独立插件并重新加载 PondBekkan，避免重复入口。
