"""隔离后台构建候选模板；验证后再替换插件资源，不保存用户工程。"""
import importlib
from pathlib import Path
import sys

import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
trace=importlib.import_module(ROOT.name+'.core.decal_trace')
source=ROOT/'core'/'decal_base.blend'
with bpy.data.libraries.load(str(source)) as (_,dst):
    dst.materials=['Decal · 基础']
material=dst.materials[0]
projection=next(n.node_tree for n in material.node_tree.nodes
                if n.type=='GROUP' and n.node_tree and n.node_tree.get('bekkan_decal_dual_projection'))
route=trace.ensure_trace_routes(projection)
for node in material.node_tree.nodes:
    if node.type=='GROUP' and node.node_tree==projection:
        node.inputs[trace.ANGLE_SOCKET].default_value = projection.interface.items_tree[trace.ANGLE_SOCKET].default_value
target=ROOT/'temp'/'decal_base_trace_candidate.blend'
bpy.data.libraries.write(str(target),{material,*route['options'].values()},compress=True)
print('BUILT_TRACE_ASSET',target,[(count,len(tree.nodes)) for count,tree in route['options'].items()])
