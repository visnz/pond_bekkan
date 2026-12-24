"""隔离后台：真实JPEG编码、共享引用、未保存像素、透明移除及原文件保护。"""
from array import array
import hashlib
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
assert addon_utils.enable(ROOT.name, default_set=True)
core = importlib.import_module(ROOT.name + '.core.image_downscale')
OUT = ROOT/'temp'/('image-jpeg-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
source = bpy.data.images.new('Unsaved source', width=128, height=64, alpha=True, float_buffer=True)
source.colorspace_settings.name = 'Non-Color'
source.pixels.foreach_set(array('f', [.2, .4, .6, .3])*(128*64))
a, b = [bpy.data.materials.new(name) for name in ('JPEG A', 'JPEG B')]
for mat in (a,b):
    mat.use_fake_user = True
nodes = []
for mat in (a,b):
    n = mat.node_tree.nodes.new('ShaderNodeTexImage')
    n.image = source
    nodes.append(n)
env = bpy.context.scene.world.node_tree.nodes.new('ShaderNodeTexEnvironment')
env.image = source


def target(node, mat):
    return {'material':mat.session_uid, 'tree':mat.node_tree.session_uid, 'path':[],
            'nodes':[(node.name,node.image.session_uid)]}


result = core.convert_to_jpeg(target(nodes[0],a), 'SELECTED')
jpeg = nodes[0].image
assert result['images'] == 1 and nodes[1].image == env.image == source
assert tuple(jpeg.size) == (128,64) and jpeg.file_format == 'JPEG'
assert jpeg.packed_file and bytes(jpeg.packed_file.data).startswith(b'\xff\xd8\xff')
assert not jpeg.is_float and jpeg.alpha_mode == 'NONE'
assert max(abs(x-y) for x,y in zip(jpeg.pixels[:3],(.2,.4,.6))) < .025, list(jpeg.pixels[:4])
assert abs(jpeg.pixels[3]-1)<1e-5 and abs(source.pixels[3]-.3)<1e-5
assert jpeg.colorspace_settings.name == source.colorspace_settings.name
assert core.convert_to_jpeg(target(nodes[0],a), 'ALL')['images'] == 0

# 色彩图也保留原色彩空间和近似RGB，不经场景的视图变换。
color_source = bpy.data.images.new('Color source',width=16,height=16,alpha=True)
color_source.colorspace_settings.name = 'sRGB'
color_source.pixels.foreach_set(array('f',[.2,.4,.6,1])*(16*16))
color_jpeg = core._jpeg_copy(color_source)
assert color_jpeg.colorspace_settings.name == 'sRGB'
assert max(abs(x-y) for x,y in zip(color_jpeg.pixels[:3],color_source.pixels[:3])) < .025

# PNG打包后的未保存修改被复制；全局替换原图引用，磁盘PNG内容不变。
source.file_format = 'PNG'
source.filepath_raw = str(OUT/'source.png')
source.save()
disk = Path(source.filepath)
digest = hashlib.sha256(disk.read_bytes()).hexdigest()
packed = bpy.data.images.load(str(disk),check_existing=False)
packed.colorspace_settings.name = 'Non-Color'
packed.pack()
packed.pixels.foreach_set(array('f',[.1,.25,.5,.4])*(128*64))
packed.update()
nodes[0].image = nodes[1].image = env.image = packed
result = core.convert_to_jpeg(target(nodes[0],a), 'ALL')
jpeg = nodes[0].image
assert result['images'] == 1 and jpeg == nodes[1].image == env.image
assert max(abs(x-y) for x,y in zip(jpeg.pixels[:3],(.1,.25,.5))) < .025, list(jpeg.pixels[:4])
assert abs(jpeg.pixels[3]-1)<1e-5
assert hashlib.sha256(disk.read_bytes()).hexdigest() == digest

# 批次失败恢复全部引用并删除编码中间图。
nodes[0].image, nodes[1].image = source, source
count = len(bpy.data.images)
with patch.object(core, '_jpeg_copy', side_effect=RuntimeError('injected JPEG failure')):
    try:
        core.convert_to_jpeg(target(nodes[0],a), 'ALL')
        raise AssertionError('must fail')
    except ValueError:
        pass
assert len(bpy.data.images) == count and nodes[0].image == nodes[1].image == source

# 新按钮的真实execute分支：默认全部引用，并刷新全局尺寸色框。
bpy.context.object.active_material = a
for n in a.node_tree.nodes:
    n.select = n == nodes[0]
area = next(ar for ar in bpy.context.screen.areas if ar.type=='VIEW_3D')
area.type = 'NODE_EDITOR'
area.spaces.active.tree_type = 'ShaderNodeTree'
area.spaces.active.shader_type = 'OBJECT'
area.spaces.active.path.start(a.node_tree)
with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
    op = SimpleNamespace(targets=json.dumps(target(nodes[0],a)), references='', size='2048', scope='ALL',
        operation='JPEG', report=lambda *args:None)
    assert core.NODE_OT_downscale_selected_images_visn.execute(op,bpy.context) == {'FINISHED'}
assert nodes[0].image == nodes[1].image
assert bytes(nodes[0].image.packed_file.data).startswith(b'\xff\xd8\xff')
assert nodes[0].parent.get('_bekkan_texture_resolution_frame')
name = nodes[0].image.name
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'converted.blend'))
bpy.ops.wm.open_mainfile(filepath=str(OUT/'converted.blend'))
assert bytes(bpy.data.images[name].packed_file.data).startswith(b'\xff\xd8\xff')
assert abs(bpy.data.images[name].pixels[3]-1)<1e-5
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
print('PASS_IMAGE_JPEG',bpy.app.version_string)
