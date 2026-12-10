# Shader 贴图尺寸检查与 JPG 转换

## 目标与范围

用户希望按像素量快速查找高消耗贴图：全局 Shader 图片节点套无标题色框，压缩后自动
全局刷新；2K/1K 压缩默认处理所选图片的全部引用。后续追加选中图片转 JPG 按钮，
位于压缩按钮下方。目的分别是减少像素负担和按需减小打包图片文件体积。

新增 `core/texture_resolution.py`；修改 New/Bekkan 的 `core/image_downscale.py`、
`core/shader_tools.py`、`ui/bekkan/shader_panel.py`，新增/更新相关测试与模块归属记录。
无 Mixed/Pond 文件或注册中心变更。保留前两项不可选对象管理、远程资产兼容的未提交
改动；本轮不 commit/push，不修改/保存/重载用户现场。

## 尺寸检查

- `band_for_size()` 按 `宽×高` 对照 `1024² / 2048² / 4096² / 8192²` 分档。
  边界值属于较低档；3000×5000 为4K，4096×1024 为2K。
- 颜色：≤1K蓝、≤2K绿、≤4K黄、≤8K红、超8K紫。按钮悬停解释档位，Frame 无标题。
- 扫描全文件材质、World、灯光和 Shader 节点组，包含未使用本地组，共享树只处理
  一次；覆盖 Image Texture 与 Environment Texture，不改几何/合成节点。
- 按 Image 数据去重查询尺寸，不遍历像素数组。只读树跳过；缺图/未知尺寸不给错误
  的颜色，清除原有专用框。再次运行复用并更新专用Frame，也清理遗留空框。
- 在用户原有Frame内嵌套专用小框，保持原节点绝对位置、连线、选择和活跃节点。
  保留原Frame颜色/标题。色框可随文件保存，重开后不会再重复套框。
- 新功能由既有 `shader_tools.register/unregister` 成对接入，材质及 World Shader
  均有检查按钮。压缩/JPG成功执行后自动刷新全局色框，合入同一次 Undo。
- 这是像素量检查，不是精确显存计量；通道/位深/格式等会影响实际消耗。
  UDIM未聚合全部瓦片，当前按 Image.size 表示的图幅分档。

## JPG 转换和压缩默认范围

- 2K/1K与JPG共用引用确认弹窗，每次打开默认 ALL；仍可选择复制当前所选节点。
  数量按材质ID去重，包含共享组。只转换选中 Image Texture 的图，其他图不转换。
- `_replace_images()` 提取原有副本生成、共享组隔离、统一引用切换和失败恢复逻辑，
  继续保留压缩原行为。JPG通过同一操作器的JPEG模式调用，不额外增加注册中心依赖。
- `_jpeg_copy()` 读取当前像素（包括未保存的绘制），只在副本中把Alpha设为1，
  用 Blender `Image.save(quality=95)` 编码真实JPEG，再重新读取/打包真实RGB图。
  保留原尺寸/色彩空间；原PNG/EXR和磁盘源文件不覆盖。临时编码目录自动清理。
- 弹窗明确说明JPG为8位有损、不支持透明，法线/遮罩等数据图慎用。格式转换不会
  自动缩分辨率。影片、序列、UDIM、多视图仍按既有范围跳过，已是JPEG的图片不重复转。
- 原图若仍有假用户或其他保留引用，会继续保留，未自动清理用户数据。

## 调试过程

- Blender无缓冲的生成图在指定JPEG格式后首次保存仍可能得到PNG。先建立副本缓冲，
  再设置格式，且检查输出魔数；不把改扩展名当成格式转换。
- FLOAT/RGBA编码时会按Alpha反预乘，导致RGB变亮。只在工作副本中将Alpha置1，
  再编码，源像素保持原样。
- FILE图片改变alpha_mode会使缓冲失效，因此先设Alpha模式再写入当前像素，避免
  丢失用户尚未保存的绘制；打包PNG脏像素回归验证覆盖此顺序。
- 后台新建SpaceNodeEditor即使有edit_tree，id仍可能为None，无法冒充真实编辑器。
  后台执行函数使用明确目标快照；真实poll/invoke/上下文另在隔离GUI覆盖。

## 验证

- `tools/test_texture_resolution.py`：5.2.5/5.3通过分档边界、非方图、世界/共享组去重、
  只读跳过、保留原Frame/连线/选择/位置、重复更新、空框清理、压缩全局变色及保存重开。
- `tools/test_image_jpeg.py`：两版通过JPEG魔数/打包重开、尺寸/色彩空间及近似RGB保留、
  sRGB与Non-Color、浮点和Alpha转RGB、PNG未保存修改、引用范围、失败恢复、原磁盘
  文件哈希不变、执行后的全局色框刷新。
- `tools/test_texture_tools_ui.py`：两版独立隐藏GUI真实调用检查/压缩/JPG，五档色框
  截图无标题，节点不移动；默认ALL共享引用更新，Undo/Redo恢复尺寸和色框颜色。
  JPG真实确认弹窗已截图，警告和默认ALL可见；确认通过调用已打开弹窗的execute验证，
  未宣称模拟鼠标点击原生OK按钮。
- `tools/test_shader_downscale.py` 原有两版后台回归通过；
  `tools/test_shader_downscale_ui.py` 两版原GUI流程回归，包括共享组路径、取消、
  Undo/Redo和默认ALL确认。
- `tools/test_fab_material.py` 的面板断言更新；5.2.5回归通过。
- 证据位于 `temp/texture-resolution-{2,3}/`、`temp/image-jpeg-{2,3}/`、
  `temp/texture-tools-ui-{2,3}/`、`temp/shader-downscale-ui-{2,3}/` 及对应测试日志。
  已查看五色框和JPG警告弹窗截图；相关静态编译与diff检查通过。

## TODO

无阻塞项。用户重载插件后使用；当前工程未改动，尚未 commit/push。
