# 渲染预设：创建/应用渲染预设空物体、场景间同步渲染设置、打开各类文件夹
# （合并自 Bekkan/STOOL_part/RenderOps.py，纯平移；面板在 ui/bekkan/panels.py）
import os
from bpy.props import (StringProperty, IntProperty, PointerProperty,  # type: ignore
                       BoolProperty)
from bpy.types import Operator, PropertyGroup  # type: ignore
import re
import bpy  # type: ignore
import platform
import subprocess
from .empty_cleanup import mark_control_empty
from .unselectable import _has_collection_path, _has_selectable_collection_path, locate_in_outliner

# 插件根目录（core/render_preset.py 上两级 = 包根）
_ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# --------------------------
# 工具函数
# --------------------------


class RenderPresetSettings(PropertyGroup):
    resolution_x: IntProperty(
        name="Resolution X", default=1920, min=4)  # type: ignore
    resolution_y: IntProperty(
        name="Resolution Y", default=1080, min=4)  # type: ignore
    samples: IntProperty(name="Samples", default=1536, min=1)  # type: ignore
    frame_start: IntProperty(
        name="Frame Start", default=0, min=0)  # type: ignore
    frame_end: IntProperty(name="Frame End", default=100,
                           min=0)  # type: ignore
    frame_step: IntProperty(name="Frame Step", default=1,
                            min=1)  # type: ignore
    relative_path: StringProperty(  # type: ignore
        name="Relative Path", subtype='DIR_PATH', default="//__Cache__\\")
    absolute_path: StringProperty(  # type: ignore
        name="Absolute Path", subtype='DIR_PATH', default="F:\\__Cache__\\")
    use_absolute_path: BoolProperty(  # type: ignore
        name="Use Absolute Path",
        description="Toggle between absolute and relative paths",
        default=False
    )


class RENDER_OT_open_output_folder(Operator):
    """打开渲染输出文件夹"""
    bl_idname = "render.open_output_folder"
    bl_label = "打开输出文件夹"
    bl_options = {'REGISTER'}

    def execute(self, context):
        filepath = context.scene.render.filepath

        if not filepath:
            self.report({'ERROR'}, "没有设置输出路径")
            return {'CANCELLED'}

        # 处理Blender相对路径(//)
        if filepath.startswith("//"):
            # 转换为绝对路径
            abs_path = bpy.path.abspath(filepath)
            output_dir = os.path.dirname(abs_path)
        else:
            # 已经是绝对路径
            output_dir = os.path.dirname(filepath)

        # 确保路径存在
        if not os.path.exists(output_dir):
            self.report({'WARNING'}, f"文件夹不存在: {output_dir}")
            try:
                os.makedirs(output_dir)
                self.report({'INFO'}, f"已创建文件夹: {output_dir}")
            except Exception as e:
                self.report({'ERROR'}, f"无法创建文件夹: {str(e)}")
                return {'CANCELLED'}

        # 打开文件夹
        try:
            if platform.system() == 'Windows':
                subprocess.Popen(['explorer', output_dir.replace('/', '\\')])
            elif platform.system() == 'Darwin':  # macOS
                subprocess.Popen(['open', output_dir])
            else:  # Linux and other OS
                subprocess.Popen(['xdg-open', output_dir])
        except Exception as e:
            self.report({'ERROR'}, f"无法打开文件夹: {str(e)}")
            return {'CANCELLED'}

        return {'FINISHED'}


class RENDER_OT_open_addon_folder(Operator):
    """打开插件所在文件夹"""
    bl_idname = "render.open_addon_folder"
    bl_label = "打开插件所在文件夹"
    bl_options = {'REGISTER'}

    def execute(self, context):
        try:
            if platform.system() == 'Windows':
                subprocess.Popen(['explorer', _ADDON_DIR.replace('/', '\\')])
            elif platform.system() == 'Darwin':
                subprocess.Popen(['open', _ADDON_DIR])
            else:
                subprocess.Popen(['xdg-open', _ADDON_DIR])
        except Exception as e:
            self.report({'ERROR'}, f"无法打开文件夹: {str(e)}")
            return {'CANCELLED'}
        return {'FINISHED'}


class RENDER_OT_create_presets(Operator):
    """创建预设对象"""
    bl_idname = "render.create_presets"
    bl_label = "创建预设"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        cam = context.scene.camera
        if not cam:
            self.report({'ERROR'}, "不存在活跃摄像机")
            return {'CANCELLED'}

        # 获取摄像机所在的集合
        cam_coll = None
        for collection in bpy.data.collections:
            if cam.name in collection.objects:
                cam_coll = collection
                break

        if not cam_coll:
            cam_coll = context.scene.collection  # 如果摄像机不在任何集合中，使用主场景集合

        # 删除旧的预设对象
        for child in cam.children:
            if re.match(r'^\d+\..+', child.name) or child.name == "Current":
                # 从所有集合中移除对象
                for coll in bpy.data.collections:
                    if child.name in coll.objects:
                        coll.objects.unlink(child)
                bpy.data.objects.remove(child, do_unlink=True)

        # 获取当前设置
        props = context.scene.render_preset_settings
        render = context.scene.render

        # Create preset objects with frame step support
        # Rng 与 HD 保持一致；xy/sp 允许百分比（相对 HD 的值），方便随时调整
        rng_str = f"Rng={props.frame_start}-{props.frame_end}@{props.frame_step}"
        presets = [
            ('1. HD    ', f"[xy={props.resolution_x}x{props.resolution_y}, sp={props.samples}, {rng_str}]"),
            ('2. Style ', f"[xy=100%, sp=100%, Rng={context.scene.frame_current}]"),
            ('3. prev  ', f"[xy=100%, sp=10%, {rng_str}]"),
            ('4. demo  ', f"[xy=50%, sp=30%, {rng_str}]"),
            ('5. folder',
             f"[\"{props.relative_path}\",\"{props.absolute_path}\"]")
        ]

        for preset_name, params in presets:
            empty = bpy.data.objects.new(preset_name, None)
            mark_control_empty(empty, 'render_preset')
            cam_coll.objects.link(empty)
            if empty != cam:
                empty.parent = cam
            empty.name = f"{preset_name}:{params}"

        # Create current settings display
        current_empty = bpy.data.objects.new("Current", None)
        mark_control_empty(current_empty, 'render_preset_display')
        cam_coll.objects.link(current_empty)
        if current_empty != cam:
            current_empty.parent = cam

        # Apply HD preset by default
        bpy.ops.render.apply_preset(preset_type='HD')
        update_current_settings_display(cam, context.scene)

        self.report({'INFO'}, "预设对象已创建")
        return {'FINISHED'}

    def invoke(self, context, event):
        cam = context.scene.camera
        if not cam:
            self.report({'ERROR'}, "不存在活跃摄像机")
            return {'CANCELLED'}

        # 初始化设置
        props = context.scene.render_preset_settings
        render = context.scene.render

        props.resolution_x = render.resolution_x
        props.resolution_y = render.resolution_y

        # 采样数设置在 scene.cycles / scene.eevee 上，而非 RenderSettings。
        # scene.cycles / scene.eevee 是常驻 PointerProperty，永不为 None，
        # 判断引擎必须看 render.engine（旧写法用 hasattr，EEVEE 下也会先命中
        # cycles 分支、读错采样值）。
        engine = (getattr(render, 'engine', None) or '').upper()
        if engine.endswith('CYCLES'):
            props.samples = context.scene.cycles.samples
        elif 'EEVEE' in engine:
            props.samples = context.scene.eevee.taa_render_samples

        props.frame_start = context.scene.frame_start
        props.frame_end = context.scene.frame_end
        props.frame_step = context.scene.frame_step

        # Ensure relative path starts with //
        if not props.relative_path.startswith("//"):
            props.relative_path = "//" + props.relative_path.lstrip("/\\")

        return context.window_manager.invoke_props_dialog(self, width=400)

    def draw(self, context):
        layout = self.layout
        props = context.scene.render_preset_settings

        # 分辨率/采样数/帧范围/步长全部自动读取当前场景值（见 invoke），
        # 不在这里展示为可编辑项；弹窗只需要选缓存路径。
        layout.prop(props, "absolute_path", text="绝对路径")
        layout.prop(props, "relative_path",
                    text="相对路径 (必须以 // 开头)")


class RENDER_OT_apply_preset(Operator):
    """应用预设设置"""
    bl_idname = "render.apply_preset"
    bl_label = "应用预设"
    bl_options = {'REGISTER', 'UNDO'}

    preset_type: StringProperty(  # type: ignore
        name="Preset Type",
        description="Type of preset to apply",
        default="Style"
    )

    def update_current_settings_display(self, cam, scene):
        """现在调用独立函数"""
        update_current_settings_display(cam, scene)

    def execute(self, context):
        cam = context.scene.camera
        if not cam:
            self.report({'ERROR'}, "不存在活跃摄像机")
            return {'CANCELLED'}

        # 获取所有预设
        presets = {}
        hd_params = {}
        folder_params = {}

        for child in cam.children:
            if ':' in child.name:
                preset_name = re.sub(
                    r'^\d+\.\s*', '', child.name.split(':', 1)[0].strip().lower())
                params = self.parse_preset_params(child.name.split(':', 1)[1])

                if preset_name == 'folder':
                    folder_params = params
                elif preset_name == 'hd':
                    hd_params = params
                else:
                    presets[preset_name] = params

        if self.preset_type.lower() not in presets and self.preset_type.lower() != 'hd':
            self.report({'ERROR'}, f"找不到 {self.preset_type} 预设")
            return {'CANCELLED'}

        render = context.scene.render
        cycles = context.scene.cycles if hasattr(
            context.scene, 'cycles') else None
        eevee = context.scene.eevee if hasattr(
            context.scene, 'eevee') else None

        # Update output path
        if folder_params:
            self.update_output_path(
                render, context.scene, folder_params, self.preset_type.lower())

        # Apply settings
        if self.preset_type.lower() == 'hd':
            self.apply_hd_settings(render, context.scene,
                                   cycles, eevee, hd_params)
        else:
            self.apply_preset_settings(
                render, context.scene, cycles, eevee, presets[self.preset_type.lower()], hd_params)

        # Update display
        update_current_settings_display(
            cam, context.scene, self.preset_type.lower())

        self.report({'INFO'}, f"已应用 {self.preset_type} 预设")
        return {'FINISHED'}

    def update_output_path(self, render, scene, folder_params, preset_type):
        """更新输出路径"""
        props = scene.render_preset_settings
        path_key = "absolute" if props.use_absolute_path else "relative"
        base_path = folder_params.get(path_key, "").strip(
            '"').replace('\\', '/').rstrip('/')

        if not base_path:
            return

        render_dir = f"Render_{preset_type}"
        scene_dir = f"{scene.name}_{preset_type}"
        filename = f"{scene.name}_{preset_type}_"  # Added trailing underscore

        render.filepath = f"{base_path}/{render_dir}/{scene_dir}/{filename}".replace(
            '//', '/')

        # Ensure relative paths start with //
        if path_key == "relative" and not render.filepath.startswith("//"):
            render.filepath = "//" + render.filepath.lstrip("/\\")

    def apply_hd_settings(self, render, scene, cycles, eevee, params):
        """应用HD预设设置"""
        if 'xy' in params:
            size = params['xy'].lower()
            if 'x' in size:
                try:
                    w, h = size.split('x')
                    render.resolution_x = int(w)
                    render.resolution_y = int(h)
                    render.resolution_percentage = 100
                except ValueError:
                    pass

        if 'sp' in params:
            try:
                samples = int(params['sp'])
                if cycles:
                    cycles.samples = samples
                if eevee:
                    eevee.taa_render_samples = samples
            except ValueError:
                pass

        if 'rng' in params:
            range_str = params['rng']
            # Handle frame step (format: start-end@step or single@step)
            if '@' in range_str:
                range_part, step_part = range_str.split('@', 1)
                try:
                    scene.frame_step = int(step_part)
                except ValueError:
                    scene.frame_step = 1
            else:
                range_part = range_str
                scene.frame_step = 1

            # Handle range
            if '-' in range_part:
                try:
                    start, end = map(int, range_part.split('-'))
                    scene.frame_start = start
                    scene.frame_end = end
                except ValueError:
                    pass
            else:  # Single frame
                try:
                    frame = int(range_part)
                    scene.frame_start = frame
                    scene.frame_end = frame
                except ValueError:
                    pass

    def apply_preset_settings(self, render, scene, cycles, eevee, params, hd_params):
        """应用其他预设设置"""
        # 分辨率设置
        if 'xy' in params:
            size = params['xy'].lower()
            if '%' in size:
                try:
                    percent = int(size.replace('%', ''))
                    render.resolution_percentage = percent
                except ValueError:
                    pass

        # 采样设置
        if 'sp' in params:
            sample = params['sp'].lower()
            try:
                if '%' in sample:
                    percent = float(sample.replace('%', '')) / 100.0
                    base_samples = int(hd_params.get('sp', 1536))
                    samples = int(base_samples * percent)
                else:
                    samples = int(sample)

                if cycles:
                    cycles.samples = samples
                if eevee:
                    eevee.taa_render_samples = samples
            except ValueError:
                pass

        # 帧范围设置
        if 'rng' in params:
            range_val = params['rng']

            # Handle frame step
            if '@' in range_val:
                range_part, step_part = range_val.split('@', 1)
                try:
                    scene.frame_step = int(step_part)
                except ValueError:
                    scene.frame_step = 1
            else:
                range_part = range_val
                scene.frame_step = 1

            # Handle range（Rng 不再支持 100% 这种百分比写法）
            if '-' in range_part:  # Custom range
                try:
                    start, end = map(int, range_part.split('-'))
                    scene.frame_start = start
                    scene.frame_end = end
                except ValueError:
                    pass
            else:  # Single frame
                try:
                    frame = int(range_part)
                    scene.frame_start = frame
                    scene.frame_end = frame
                except ValueError:
                    pass

    def parse_preset_params(self, param_str):
        """解析预设参数"""
        params = {}
        bracket_content = param_str.split(']')[0].split('[')[-1].strip()

        if '"' in bracket_content:  # Path format
            paths = [p.strip().strip('"') for p in bracket_content.split(',')]
            if len(paths) >= 2:
                params["relative"] = paths[0]
                params["absolute"] = paths[1]
                return params

        # 普通参数解析
        for param in bracket_content.split(','):
            param = param.strip()
            if '=' in param:
                key, value = param.split('=', 1)
                params[key.strip().lower()] = value.strip().strip('"')

        return params


# --- 从其他 Scene 同步渲染设置 ---

def _scene_items(self, context):
    """枚举除当前场景外的所有场景"""
    items = []
    for s in bpy.data.scenes:
        if s != context.scene:
            items.append((s.name, s.name, ""))
    return items


class RENDER_OT_sync_from_scene(Operator):
    """从指定的其他场景同步全部渲染设置"""
    bl_idname = "render.sync_from_scene"
    bl_label = "从其他 Scene 同步渲染设置"
    bl_description = "从选定场景复制渲染引擎、采样、光追、运动模糊等全部参数到当前场景"
    bl_options = {'REGISTER', 'UNDO'}

    source_scene: StringProperty(name="源场景", description="要从中同步渲染设置的场景")  # type: ignore

    def invoke(self, context, event):
        self.source_scene = ""
        return context.window_manager.invoke_props_dialog(self, width=350)

    def draw(self, context):
        self.layout.prop_search(self, "source_scene", bpy.data, "scenes", text="源场景")

    def execute(self, context):
        if not self.source_scene:
            self.report({'ERROR'}, "请选择一个源场景")
            return {'CANCELLED'}
        src = bpy.data.scenes.get(self.source_scene)
        if not src:
            self.report({'ERROR'}, f"场景 '{self.source_scene}' 不存在")
            return {'CANCELLED'}
        if src == context.scene:
            self.report({'WARNING'}, "不能从自身同步")
            return {'CANCELLED'}

        dst = context.scene
        self._copy_render_settings(src, dst)
        self._copy_cycles(src, dst)
        self._copy_eevee(src, dst)

        self.report({'INFO'}, f"已从场景 '{src.name}' 同步全部渲染设置")
        return {'FINISHED'}

    def _copy_rna_props(self, src_obj, dst_obj, _seen=None):
        """通用 RNA 属性复制：递归复制源对象上所有可写的基本类型/枚举/嵌套属性组
        自动跳过只读属性、集合属性、以及内部 RNA 指针，保证 4.0-5.x 全版本覆盖。
        """
        if src_obj is None or dst_obj is None:
            return
        if _seen is None:
            _seen = set()
        # 防止 POINTER 子对象循环引用
        obj_id = id(src_obj)
        if obj_id in _seen:
            return
        _seen.add(obj_id)

        if not hasattr(src_obj, 'bl_rna') or not hasattr(dst_obj, 'bl_rna'):
            return

        for prop in src_obj.bl_rna.properties:
            name = prop.identifier
            # 跳过只读、集合、以及内部 RNA 指针
            if prop.is_readonly or prop.type == 'COLLECTION' or name in {'bl_rna', 'rna_type'}:
                continue
            if prop.type in {'BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'}:
                try:
                    setattr(dst_obj, name, getattr(src_obj, name))
                except (AttributeError, TypeError):
                    pass
            elif prop.type == 'POINTER':
                src_sub = getattr(src_obj, name, None)
                dst_sub = getattr(dst_obj, name, None)
                if src_sub is not None and dst_sub is not None:
                    self._copy_rna_props(src_sub, dst_sub, _seen)

    def _copy_render_settings(self, src, dst):
        # RenderSettings + 嵌套 image_settings / views 等
        self._copy_rna_props(src.render, dst.render)
        # Scene 级渲染相关属性
        self._copy_rna_props(src.view_settings, dst.view_settings)
        self._copy_rna_props(src.display_settings, dst.display_settings)
        if hasattr(src, 'sequencer_colorspace_settings') and hasattr(dst, 'sequencer_colorspace_settings'):
            self._copy_rna_props(src.sequencer_colorspace_settings, dst.sequencer_colorspace_settings)
        # 帧范围是 Scene 属性
        dst.frame_start = src.frame_start
        dst.frame_end = src.frame_end
        dst.frame_step = src.frame_step

    def _copy_cycles(self, src, dst):
        if not hasattr(src, 'cycles') or not hasattr(dst, 'cycles'):
            return
        self._copy_rna_props(src.cycles, dst.cycles)

    def _copy_eevee(self, src, dst):
        if not hasattr(src, 'eevee') or not hasattr(dst, 'eevee'):
            return
        self._copy_rna_props(src.eevee, dst.eevee)


def get_camera_collection(camera_obj):
    """获取摄像机所在的第一个集合"""
    for coll in bpy.data.collections:
        if camera_obj.name in coll.objects:
            return coll
    return None


def update_current_settings_display(cam, scene, preset_name="HD"):
    """更新当前设置显示对象"""
    # 获取摄像机所在的集合
    cam_coll = None
    for collection in bpy.data.collections:
        if cam.name in collection.objects:
            cam_coll = collection
            break

    if not cam_coll:
        cam_coll = scene.collection

    render = scene.render
    cycles = scene.cycles if hasattr(scene, 'cycles') else None
    eevee = scene.eevee if hasattr(scene, 'eevee') else None

    # 获取当前采样值
    current_samples = 0
    if cycles:
        current_samples = cycles.samples
    elif eevee:
        current_samples = eevee.taa_render_samples

    # 获取路径类型
    props = scene.render_preset_settings
    path_type = "Abs" if props.use_absolute_path else "Rel"

    # 查找现有的当前设置对象
    current_obj = None
    for child in cam.children:
        if child.name.startswith("Current"):
            current_obj = child
            break

    # 如果不存在则创建
    if not current_obj:
        current_obj = bpy.data.objects.new("Current", None)
        cam_coll.objects.link(current_obj)
        if current_obj != cam:
            current_obj.parent = cam
    elif sum(1 for child in cam.children if child.name.startswith("Current")) > 1:
        to_delete = [
            child for child in cam.children if child.name.startswith("Current")][1:]
        for obj in to_delete:
            for coll in bpy.data.collections:
                if obj.name in coll.objects:
                    coll.objects.unlink(obj)
            bpy.data.objects.remove(obj, do_unlink=True)

    # 更新对象名称显示当前设置
    mark_control_empty(current_obj, 'render_preset_display')
    current_obj.name = f"Current: {preset_name} [xy={render.resolution_x}x{render.resolution_y}@{render.resolution_percentage}%, sp={current_samples}, Rng={scene.frame_start}-{scene.frame_end}@{scene.frame_step}, {path_type}]"


class RENDER_OT_open_properties_visn(Operator):
    bl_idname = 'render.open_properties_visn'
    bl_label = '打开渲染属性'
    bl_description = '在当前工作区的属性编辑器中打开渲染页，查看动态模糊等渲染设置'

    def execute(self, context):
        areas = [area for area in context.screen.areas if area.type == 'PROPERTIES'] if context.screen else []
        for area in areas:
            space = area.spaces.active
            if space.use_pin_id and space.pin_id != context.scene:
                continue
            space.context = 'RENDER'
            area.tag_redraw()
            return {'FINISHED'}
        self.report({'WARNING'}, '请在当前工作区打开未锁定到其他数据的属性编辑器')
        return {'CANCELLED'}


class RENDER_OT_locate_active_camera_visn(Operator):
    bl_idname = 'render.locate_active_camera_visn'
    bl_label = '定位渲染相机'
    bl_description = '选中场景当前的渲染相机，并在大纲视图中展开其所在层级'
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.scene is None or context.scene.camera is None:
            cls.poll_message_set('当前场景没有渲染相机')
            return False
        if context.mode != 'OBJECT':
            cls.poll_message_set('请在物体模式定位渲染相机')
            return False
        return True

    def execute(self, context):
        camera = context.scene.camera
        layer = context.view_layer
        # 大纲定位取决于视图层，发起操作的 3D 视口可能处于局部视图。
        if camera.name not in layer.objects:
            self.report({'WARNING'}, '渲染相机所在集合已从当前视图层排除')
            return {'CANCELLED'}
        if camera.hide_viewport or camera.hide_get(view_layer=layer) or not _has_collection_path(camera, layer):
            self.report({'WARNING'}, '渲染相机或其所在集合在当前视图层已隐藏')
            return {'CANCELLED'}
        if camera.hide_select or not _has_selectable_collection_path(camera, layer):
            self.report({'WARNING'}, '渲染相机或其所在集合已禁选')
            return {'CANCELLED'}

        selected = tuple(obj for obj in layer.objects if obj.select_get(view_layer=layer))
        active = layer.objects.active
        was_selected = camera.select_get(view_layer=layer)
        try:
            camera.select_set(True, view_layer=layer)
            if not camera.select_get(view_layer=layer):
                raise ValueError('当前无法选中渲染相机，请检查集合的选择限制')
            for obj in selected:
                if obj != camera:
                    obj.select_set(False, view_layer=layer)
            layer.objects.active = camera
            if not locate_in_outliner(context, camera):
                raise ValueError('未找到可定位的大纲视图，请打开一个大纲视图后重试')
        except (ValueError, RuntimeError) as error:
            camera.select_set(was_selected, view_layer=layer)
            for obj in selected:
                obj.select_set(True, view_layer=layer)
            layer.objects.active = active
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


_classes = (
    RenderPresetSettings,
    RENDER_OT_create_presets,
    RENDER_OT_apply_preset,
    RENDER_OT_open_output_folder,
    RENDER_OT_open_addon_folder,
    RENDER_OT_sync_from_scene,
    RENDER_OT_open_properties_visn,
    RENDER_OT_locate_active_camera_visn,
)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.render_preset_settings = PointerProperty(type=RenderPresetSettings)


def unregister():
    del bpy.types.Scene.render_preset_settings
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
