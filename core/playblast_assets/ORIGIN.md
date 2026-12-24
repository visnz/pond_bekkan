# Playblast 来源

来源：用户提供的本地 Playblast 1.3.0；原作者 carlosmu。
原插件信息：https://blendermarket.com/products/playblast
许可：GNU GPL version 3 or later；完整条款见 COPYING。

本次保留原设置字段、默认值、命名/版本/缩放/覆盖显示和播放操作思路，分离为
PondBekkan core 逻辑与独立别馆 UI。设置放入独立场景 PropertyGroup，不创建第二个
AddonPreferences；操作器使用独立 _visn 标识，避免与原插件冲突。
兼容改动：先切换 Media Type 再设 FFmpeg；完整临时设置恢复；移除5.x已删除的
AVI_RAW/AVI_JPEG文件格式（仍支持AVI容器，旧AVI设置导入时转换）；旋转相机按
分段Action API写入。原本独立插件目录未改写。
