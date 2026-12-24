"""Use Blender 5.2 LTS: blender -b --factory-startup -P tools/build_alpha_mask_nodes.py -- core/alpha_mask_nodes.blend"""
from pathlib import Path
import sys
import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root.parent))
from pond_bekkan.core.alpha_mask import ensure_group

dest = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
groups = {ensure_group(kind) for kind in ('ShaderNodeTree', 'CompositorNodeTree')}
bpy.data.libraries.write(str(dest), groups, fake_user=True, compress=True)
with bpy.data.libraries.load(str(dest)) as (data_from, data_to):
    assert set(data_from.node_groups) == {g.name for g in groups}
    assert not data_from.scenes and not data_from.materials
print(f'Wrote {len(groups)} node groups into {dest}')
