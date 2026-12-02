# 来源

用户提供的 `material_detail_integration_2026-12-02.zip`，交接版本 2026-12-02.1。
color.py 对应 material_detail_prototype.py，channels.py 对应 material_channel_staging.py。
两份运行库最初原样收录，保留现有 owner/role/manifest 键及 version=1，均不自行注册。

2026-12-02 按用户新要求扩展：可显式创建空候选图片槽；数据通道通过可选的
allow_untextured 接受未连接常数或现有标量信号，并支持恢复原默认值。新字段仅在启用
时写入规范化配置，旧配置及哈希保持兼容。原值 Value/RGB 与缩放控制仍由适配器添加。
插件入口与依赖保护在 core/material_detail.py，界面在 ui/bekkan/material_detail_panel.py。
交接中的 AI 提示词、资产分析模板和未实现的自动选图/UV 修改不进入插件。
