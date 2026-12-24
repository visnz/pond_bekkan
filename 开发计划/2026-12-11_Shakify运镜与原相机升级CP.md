# Shakify运镜与原相机升级C-P

## 用户目标与授权

1. 原Camera已有Camera Shakify，仍能通过「所选物体 到上级」添加运镜控制。
2. C-P在选中Camera时复用同一个对象，保留镜头参数、子级及预设；从旧父级脱离，
   不删除旧保护对象。未选Camera仍沿用旧新建路径，C-SP-ZT暂不改。

分别按AGENTS.md取得明确同意：Mixed `core/hierarchy.py` 仅P2E.execute/说明接入；
Mixed `core/stage.py` 仅FastCentreCamera.execute/说明接入。逻辑放New/Bekkan辅助文件。
未修改Pond、共享中心函数、其他分组/迁移动画工具或注册顺序，已更新共同维护清单。

## 修改与关键决策

- `core/hierarchy_shakify.py` 识别单选Camera.camera_shakes，无需先删除/重新添加Shakify。
  不更改第三方插件文件、摇晃列表、约束/驱动身份、参数、时序或原mute开关。
- 实测Blender LOCAL约束在无父级时与有父级时的参考系不同：仅保留matrix_basis、
  补偿matrix_parent_inverse甚至使用恒等父级，都不能保证原摇晃一致。
  原本无父级：由新父级承接静态基准，Camera中性；已有PSR动画时加独立基准动画层，
  原生复制并按当前Action Slot拆分Action，变换曲线交给基准层，非变换参数动画留原Camera。
  外层运镜控制可以另加动画，不覆盖既有运动。
  原本有普通对象父级：在新控制器下加空间桥接Empty，保持旧父级坐标空间和原Camera通道。
- 原对象及子树世界矩阵验证失败时回退层级、父逆、全部PSR/delta、Action/Slot、集合和选择，
  清理本次新Empty与Action副本；不会为通过验证而移除未知约束/驱动。
- `core/camera_rig.py` 复用原Camera和Camera数据（不copy/new相机），子树仍挂原Camera。
  镜头、shift、DOF/焦点、共享Camera数据、自定义预设及数据动画继续引用原数据。
  新Central放在镜头原朝向前方，Protection放在原基准姿态并用原生Damped Track指向Central，
  避免把Camera原点当目标导致构图跳变。按旧C-P规则锁相机位置/旋转通道，选中新Central。
  从旧父级断开，旧父级对象/兄弟对象保留；旧父级本身的未来运动不迁移到新C-P。
- 兼容已有Shakify；必要的空间桥/基准动画层属于内部辅助。普通Camera保持原通道并通过
  父逆补偿保位。新控制Empty均mark_control_empty，包含旧版新建C-P路径的两个Empty。
- Camera的DOF焦点作为其子级时，与Shakify的Camera属性驱动可能形成已有依赖环。
  同帧刷新子树后留快照，避免用落后缓存误判保位失败；不删除焦点或改其父级。

## 测试与试错

- 真实本机Camera Shakify扩展0.5.1源码在独立用户资源目录中加载；未修改扩展目录。
- `tools/test_parent_shakify.py` 在5.2.5 LTS/5.3.0通过：无父级、已有变换/动画父级、
  原mute开关、多摇晃项、参数动画、Camera原位移动画，7个整数/亚帧的Camera及子级矩阵保留；
  在新外层添加推移关键帧后，摇晃和既有运动按上级增量组合；原Shakify换预设重建仍可用；
  注入早期/Action拆分后的晚期失败均回退；保存重开保留原生约束和驱动。
- `tools/test_cp_camera_upgrade.py` 两版本通过：普通/旧保护层/已有动画/Shakify及其组合，
  同Camera UID、同Camera数据（包括另一Camera共享数据）、lens85、shift、DOF、预设子级、
  自定义元数据、约束身份及当前构图保持；多帧相机动画/摇晃保留；前后期故障回退；
  未选Camera时旧版从视图新建路径仍工作。
- Shakify+PSR动画+相机子级DOF焦点的夹具存在原生依赖环，换帧缓存不稳定；动画精确多帧
  比较改用独立焦点夹具，同时静态Shakify仍覆盖子级DOF焦点。此功能不修复任意既有依赖环。
- `tools/test_camera_shakify_rig_ui.py` 两版本独立GUI真实操作器调用P2E/C-P、各自Undo/Redo，
  验证原Camera UID/镜头/子级及世界矩阵。截图确认同相机的85mm、Shift、DOF及原Shakify面板参数。
- 原 `tools/test_parent_to_empty.py` 两版本通过普通单选归零、多选差值、Pond行为、
  子树/集合/剪切、约束与父级驱动取消恢复、骨骼/顶点父级回归。
- 证据：`temp/parent-shakify-{2,3}/result.json`、`temp/cp-camera-upgrade-{2,3}/result.json`、
  `temp/camera-shakify-rig-ui-{2,3}/result.json`及对应日志/截图。

## 边界与现场

原无父级的Shakify相机若含负/非均匀缩放、缩放动画、直接PSR驱动或PSR的NLA动画，
暂不自动迁移；Shakify骨骼/顶点父级也不强制改写，明确提示并停止。未知约束若阻止保位则回退。
Camera本身的普通位置/旋转Action可拆分保留；不承诺迁移旧保护层的动画。

已只读检查9876连接的 `D:/2611 冬活/SVN/Blender/C20.blend`（5.2.5，有未保存改动）：
当前Camera无父级/Action，有Shakify且两个约束当前均mute。未在用户工程分组、重载、保存或改变开关。
无阻塞TODO；源码完成后由用户重载验收，尚未commit/push。
