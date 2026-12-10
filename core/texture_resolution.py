"""按像素量给全文件Shader图片节点套无标题色框，用于查找高消耗贴图。"""
import bpy

FRAME = '_bekkan_texture_resolution_frame'
# sRGB界面颜色；档位按像素总量，不按最长边，3000×5000属于4K。
BANDS = (
    ('1K', 1024**2, (.10, .30, .80)),
    ('2K', 2048**2, (.12, .55, .16)),
    ('4K', 4096**2, (.80, .58, .08)),
    ('8K', 8192**2, (.75, .10, .08)),
    ('>8K', None, (.48, .12, .72)),
)


def band_for_size(width, height):
    pixels = int(width) * int(height)
    if width <= 0 or height <= 0:
        return None
    return next(band for band in BANDS if band[1] is None or pixels <= band[1])


def shader_trees():
    """包含未使用的本地Shader组，组只处理一次；不触碰几何/合成节点。"""
    seen = set()
    for owner in (*bpy.data.materials, *bpy.data.worlds, *bpy.data.lights, *bpy.data.node_groups):
        tree = owner if isinstance(owner, bpy.types.NodeTree) else getattr(owner, 'node_tree', None)
        if tree and tree.bl_idname == 'ShaderNodeTree' and tree not in seen:
            seen.add(tree)
            yield tree


def _absolute(node):
    point = node.location.copy()
    parent = node.parent
    while parent:
        point += parent.location
        parent = parent.parent
    return point


def _own_frame(tree, node):
    frame = node.parent
    return frame if (frame and frame.type == 'FRAME' and frame.get(FRAME)
                     and all(child == node for child in tree.nodes if child.parent == frame)) else None


def _clear_frame(tree, node, frame):
    position = _absolute(node)
    parent = frame.parent
    origin = _absolute(parent) if parent else None
    node.parent = parent
    node.location = position - origin if parent else position
    tree.nodes.remove(frame)


def annotate_all():
    """只查尺寸，不读取像素数组/修改图片；已标记Frame更新颜色，普通Frame保留。"""
    result = {'nodes': 0, 'images': 0, 'readonly': 0, 'unknown': 0,
              'bands': {band[0]: 0 for band in BANDS}}
    sizes, images = {}, set()
    for tree in shader_trees():
        nodes = [n for n in tree.nodes if n.type in {'TEX_IMAGE', 'TEX_ENVIRONMENT'}]
        if not tree.is_editable:
            result['readonly'] += sum(n.image is not None for n in nodes)
            continue
        active_name = tree.nodes.active.name if tree.nodes.active else None
        parents = {n.parent for n in tree.nodes if n.parent}
        for frame in [n for n in tree.nodes if n.type == 'FRAME' and n.get(FRAME) and n not in parents]:
            tree.nodes.remove(frame)
        for node in nodes:
            frame = _own_frame(tree, node)
            image = node.image
            band = None
            if image:
                if image not in sizes:
                    try:
                        sizes[image] = band_for_size(*image.size)
                    except (RuntimeError, ReferenceError):
                        sizes[image] = None
                band = sizes[image]
            if band is None:
                if frame:
                    _clear_frame(tree, node, frame)
                result['unknown'] += image is not None
                continue
            if frame is None:
                position = node.location.copy()
                frame = tree.nodes.new('NodeFrame')
                frame.name = 'Texture Resolution'
                frame[FRAME] = True
                frame.parent = node.parent
                frame.location = (position.x - 30, position.y + 30)
                node.parent = frame
                node.location = (30, -30)
                frame.select = False
            frame.label = ''
            frame.use_custom_color = True
            frame.color = band[2]
            frame.shrink = True
            result['nodes'] += 1
            result['bands'][band[0]] += 1
            images.add(image)
        tree.nodes.active = tree.nodes.get(active_name) if active_name else None
    result['images'] = len(images)
    return result


class NODE_OT_mark_texture_resolution_visn(bpy.types.Operator):
    bl_idname = 'node.mark_texture_resolution_visn'
    bl_label = '全局贴图尺寸标色'
    bl_description = ('按总像素量检查全文件Shader图片节点并添加无标题色框：'
                      '≤1K蓝、≤2K绿、≤4K黄、≤8K红、>8K紫；'
                      '3000×5000归4K。用于筛查大贴图，不修改图片；重复运行更新颜色')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space is not None and space.type == 'NODE_EDITOR' and space.tree_type == 'ShaderNodeTree'

    def execute(self, context):
        result = annotate_all()
        bands = ' · '.join(f'{name} {count}' for name, count in result['bands'].items())
        skipped = result['readonly'] + result['unknown']
        self.report({'INFO'}, f'已标色 {result["images"]} 张图片 / {result["nodes"]} 个节点：{bands}'
                    + (f'；跳过 {skipped} 个只读或尺寸未知节点' if skipped else ''))
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'NODE_EDITOR':
                    area.tag_redraw()
        return {'FINISHED'}


def register():
    bpy.utils.register_class(NODE_OT_mark_texture_resolution_visn)


def unregister():
    bpy.utils.unregister_class(NODE_OT_mark_texture_resolution_visn)
