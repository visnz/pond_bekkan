# 来源

用户提供的 `material_detail_integration_2026-12-02.zip`，交接版本 2026-12-02.1。
color.py 对应 material_detail_prototype.py，channels.py 对应 material_channel_staging.py。
两份运行库最初原样收录，保留现有 owner/role/manifest 键及 version=1，均不自行注册。

2026-12-02 按用户新要求扩展：可显式创建空候选图片槽；数据通道通过可选的
allow_untextured 接受未连接常数或现有标量信号，并支持恢复原默认值。新字段仅在启用
时写入规范化配置，旧配置及哈希保持兼容。原值 Value/RGB 与缩放控制仍由适配器添加。

2026-12-03 channels.py新增显式normal_group/VECTOR路线：在BSDF Normal前使用用户
资产「法线叠加 · 表面偏移相加」，原法线接A，候选贴图经Normal Map解码后接B。
仅新路线按此处理，原RGB法线层和v1记录继续兼容；节点资产按需从用户库追加，不复制
或改写该库的运算代码。两路向量为共同着色空间中的表面偏移相加，不称作RNM。

2026-12-03 后续调整：两份运行库可显式选择 coordinates=OBJECT/GENERATED/TEXCOORD_UV，创建
Texture Coordinate；未提供该字段的旧配置仍使用 UV Map，规范化配置和旧哈希不变。
插件新增层最终统一用 Texture Coordinate → UV → Mapping，法线解码仍借用现有 UV
作为切线基准。TEXCOORD_UV区分原型的命名UV Map节点，旧配置仍兼容。适配器在
执行添加时将所有候选图片（包括 Base Color）直接改为 Non-Color，共享引用一起生效；
plan 阶段保持只读，后续添加失败恢复原色彩空间。此策略只处理本次候选，不扫描全部图片。
节点摆放改由 material_detail_layout 在源和 BSDF 之间沿 X 轴开槽，Frame 整体移动；
原生撤销同时恢复图和旧节点位置。随后按用户要求移除定位按钮、循环与自动跳转；
添加只选中新层。旧层手动修改后仍可基于当前输入新增，旧记录不重新认领用户节点，
自动删除的结构/依赖保护继续有效。
插件入口与依赖保护在 core/material_detail.py，界面在 ui/bekkan/material_detail_panel.py。
交接中的 AI 提示词、资产分析模板和未实现的自动选图/UV 修改不进入插件。
