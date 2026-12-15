"""隔离 UV 烘焙验收：颜色/遮罩、两个下游、分支保护和故障恢复。"""
import importlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
bake = importlib.import_module(ROOT.name + '.core.shader_bake')
analysis = importlib.import_module(ROOT.name + '.core.shader_bake_analysis')
OUT = ROOT / 'temp' / ('shader-bake-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)


def fixture():
    mesh = bpy.data.meshes.new('Source mesh')
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    mesh.uv_layers.new(name='TestUV').active_render = True
    obj = bpy.data.objects.new('Source object', mesh)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    mat = bpy.data.materials.new('Bake acceptance')
    mesh.materials.append(mat)
    tree = mat.node_tree
    tree.nodes.clear()
    uv = tree.nodes.new('ShaderNodeUVMap')
    uv.uv_map = 'TestUV'
    uv.location = (-800, 0)
    mapping = tree.nodes.new('ShaderNodeMapping')
    mapping.inputs['Scale'].default_value = (1.3, .7, 1)
    mapping.inputs['Location'].default_value = (.12, -.09, 0)
    tree.links.new(uv.outputs['UV'], mapping.inputs['Vector'])
    mapping.location = (-600, 0)
    images = []
    for index in range(2):
        pixels = np.zeros((64, 64, 4), dtype=np.float32)
        yy, xx = np.mgrid[:64, :64] / 63
        if index == 0:
            pixels[:, :, :3] = np.stack((.15 + xx * .2, .12 + yy * .3, .3 + xx * yy * .1), axis=-1)
        else:
            pixels[:, :, :3] = np.stack((.5 - yy * .2, .2 + xx * .2, .1 + yy * .2), axis=-1)
        pixels[:, :, 3] = 1
        image = bpy.data.images.new('Source texture', width=64, height=64, float_buffer=True)
        image.colorspace_settings.name = 'scene_linear'
        image.pixels.foreach_set(pixels.ravel())
        node = tree.nodes.new('ShaderNodeTexImage')
        node.image = image
        node.location = (-350, 120 - index * 340)
        tree.links.new(mapping.outputs['Vector'], node.inputs['Vector'])
        images.append(node)
    mix = tree.nodes.new('ShaderNodeMixRGB')
    mix.inputs[0].default_value = .37
    tree.links.new(images[0].outputs['Color'], mix.inputs[1])
    tree.links.new(images[1].outputs['Color'], mix.inputs[2])
    mix.location = (0, 40)
    shader = tree.nodes.new('ShaderNodeBsdfPrincipled')
    shader.location = (450, 40)
    tree.links.new(mix.outputs[0], shader.inputs['Base Color'])
    tree.links.new(mix.outputs[0], shader.inputs['Emission Color'])
    tree.links.new(images[0].outputs['Alpha'], shader.inputs['Alpha'])
    output = tree.nodes.new('ShaderNodeOutputMaterial')
    output.location = (800, 40)
    tree.links.new(shader.outputs[0], output.inputs['Surface'])
    for node in tree.nodes:
        node.select = node == mix
    tree.nodes.active = mix
    return mat, mix, shader, images, obj


def links(tree):
    return {(l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier)
            for l in tree.links}


def state():
    s = bpy.context.scene
    return (s.session_uid, s.render.engine, s.render.filepath, s.render.image_settings.file_format,
            s.render.image_settings.color_depth, s.cycles.device, s.cycles.samples,
            s.view_settings.view_transform, s.view_settings.exposure, bpy.data.colorspace.working_space,
            tuple(o.session_uid for o in s.objects), tuple(bpy.context.selected_objects),
            bpy.context.view_layer.objects.active,
            tuple(len(c) for c in (bpy.data.scenes, bpy.data.objects, bpy.data.meshes, bpy.data.materials)))


def pixels(image):
    values = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(values)
    return values.reshape(-1, 4)


def rejects(function, needle):
    try:
        function()
    except analysis.BakeInputError as error:
        assert needle in str(error), (needle, str(error))
    else:
        raise AssertionError('应拒绝：' + needle)


def run():
    addon.register()
    errors = {}
    try:
        # 另开进程参数可在任何图片创建前切换真实工作空间。
        if '--aces' in sys.argv:
            assert bpy.ops.wm.set_working_color_space(working_space='ACEScg', convert_colors=True) == {'FINISHED'}
        mat, mix, shader, sources, obj = fixture()
        tree = mat.node_tree
        for n in tree.nodes:
            n.select = n.type not in {'BSDF_PRINCIPLED', 'OUTPUT_MATERIAL'}
        tree.nodes.active = sources[0]
        candidates = bake.selection.selected_outputs(tree)
        assert len(candidates) == 1 and candidates[0][0] == mix
        extra = tree.nodes.new('ShaderNodeValue')
        tree.links.new(extra.outputs[0], shader.inputs['Roughness'])
        extra.select = True
        assert len(bake.selection.selected_outputs(tree)) == 2
        tree.nodes.remove(extra)
        for n in tree.nodes:
            n.select = n == mix
        tree.nodes.active = mix
        print('PASS box_selection_final_output_and_independent_output_choices')
        before_state, before_links = state(), links(tree)
        source_names = [n.name for n in tree.nodes]
        uv = analysis.analyze_output(tree, mix.outputs[0], obj)
        assert uv == 'TestUV'
        color_path = OUT / ('color-' + str(bpy.data.colorspace.working_space) + '.png')
        color_path.unlink(missing_ok=True)
        raw = []
        original_save = bake._save_png
        def capture(image, *args):
            raw.append(pixels(image).copy())
            return original_save(image, *args)
        bake._save_png = capture
        try:
            original, reference_path = bake.bake_uv_image(bpy.context, mat, mix, 0, uv, 128, 'COLOR', str(color_path))
        finally:
            bake._save_png = original_save
        original_shader_values = raw[0]
        reference = pixels(original).copy()
        assert state() == before_state and links(tree) == before_links
        replacement_path = OUT / ('replaced-' + str(bpy.data.colorspace.working_space) + '.png')
        replacement_path.unlink(missing_ok=True)
        texture, count = bake.bake_and_replace(bpy.context, mat, mix, 0, 128, 'COLOR', str(replacement_path))
        assert state() == before_state and count == 2
        assert all(shader.inputs[name].links[0].from_node == texture for name in ('Base Color', 'Emission Color'))
        assert shader.inputs['Alpha'].links[0].from_node == sources[0]
        assert all(name in tree.nodes for name in source_names)
        assert texture.image.colorspace_settings.name == 'sRGB'
        assert texture.inputs['Vector'].links[0].from_node.uv_map == 'TestUV'
        error = float(np.max(np.abs(reference - pixels(texture.image))))
        assert error < .0002, error
        errors['color_readback'] = error
        # 重新通过 Cycles 读取新图，验证“重新接回 shader”的实际数值而非仅文件存在。
        rebake_path = OUT / 'rebake.png'
        rebake_path.unlink(missing_ok=True)
        bake._save_png = capture
        try:
            evaluated, _ = bake.bake_uv_image(bpy.context, mat, texture, 0, uv, 128, 'COLOR', str(rebake_path))
        finally:
            bake._save_png = original_save
        shader_error = float(np.max(np.abs(original_shader_values - raw[-1])))
        assert shader_error < .001, shader_error
        errors['linear_shader_roundtrip'] = shader_error
        error = float(np.max(np.abs(reference - pixels(evaluated))))
        assert error < .001, error
        errors['color_shader_rebake'] = error
        mix.name = 'Renamed original result'
        shader.name = 'Renamed consumer'
        assert bake.restore_baked_output(tree, texture) == 2
        assert all(shader.inputs[name].links[0].from_node == mix for name in ('Base Color', 'Emission Color'))
        print('PASS color_two_consumers_roundtrip_branch_and_named_uv', errors)

        # 灰度必须保留数值，不经过 sRGB gamma；RGBA 到 float 的隐式转换也参与测试。
        scalar = tree.nodes.new('ShaderNodeMath')
        scalar.operation = 'MULTIPLY'
        scalar.inputs[1].default_value = .4
        tree.links.new(mix.outputs[0], scalar.inputs[0])
        tree.links.new(scalar.outputs[0], shader.inputs['Roughness'])
        mask_path = OUT / 'mask.png'
        mask_path.unlink(missing_ok=True)
        mask, count = bake.bake_and_replace(bpy.context, mat, scalar, 0, 128, 'MASK', str(mask_path))
        assert mask.image.colorspace_settings.name == 'Non-Color' and count == 1
        values = pixels(mask.image)
        assert np.max(np.abs(values[:, 0] - values[:, 1])) < .00002
        assert .02 < float(values[:, 0].mean()) < .3
        print('PASS mask_non_color')
        value = tree.nodes.new('ShaderNodeValue')
        value.outputs[0].default_value = .375
        tree.links.new(value.outputs[0], shader.inputs['Metallic'])
        constant_path = OUT / 'mask-constant.png'
        constant_path.unlink(missing_ok=True)
        constant, _ = bake.bake_and_replace(bpy.context, mat, value, 0, 64, 'MASK', str(constant_path))
        assert float(np.max(np.abs(pixels(constant.image)[:, :3] - .375))) < .00002
        print('PASS mask_numeric_identity_without_gamma_or_working_space_conversion')

        vector = sources[0].inputs['Vector']
        original_vector = vector.links[0].from_socket
        coords = tree.nodes.new('ShaderNodeTexCoord')
        tree.links.new(coords.outputs['Object'], vector)
        rejects(lambda: analysis.analyze_output(tree, mix.outputs[0], obj), '物体烘焙')
        tree.links.new(original_vector, vector)
        other = tree.nodes.new('ShaderNodeUVMap')
        obj.data.uv_layers.new(name='OtherUV')
        other.uv_map = 'OtherUV'
        tree.links.new(other.outputs[0], vector)
        rejects(lambda: analysis.analyze_output(tree, mix.outputs[0], obj), '不同 UV')
        tree.links.new(original_vector, vector)
        geometry = tree.nodes.new('ShaderNodeNewGeometry')
        tree.links.new(geometry.outputs['Normal'], mix.inputs[0])
        rejects(lambda: analysis.analyze_output(tree, mix.outputs[0], obj), '物体烘焙')
        tree.links.remove(mix.inputs[0].links[0])
        print('PASS reject_object_normal_and_mixed_uv')

        # 写盘失败：原图/选择/引擎/场景都不动；清理本次临时数据。
        before_links, before_state = links(tree), state()
        image_count, node_count = len(bpy.data.images), len(tree.nodes)
        path = OUT / 'injected-failure.png'
        path.unlink(missing_ok=True)
        original_save = bake._save_png
        def fail(*args):
            raise RuntimeError('Injected write failure')
        bake._save_png = fail
        try:
            try:
                bake.bake_and_replace(bpy.context, mat, mix, 0, 64, 'COLOR', str(path))
            except RuntimeError as error:
                assert 'Injected' in str(error)
            else:
                raise AssertionError('应失败')
        finally:
            bake._save_png = original_save
        assert links(tree) == before_links and state() == before_state
        assert len(bpy.data.images) == image_count and len(tree.nodes) == node_count and not path.exists()
        # 现存文件不能被覆盖。
        path.write_bytes(b'keep existing file')
        rejects(lambda: bake.bake_and_replace(bpy.context, mat, mix, 0, 64, 'COLOR', str(path)), '不存在')
        assert path.read_bytes() == b'keep existing file'
        print('PASS write_failure_no_rewire_no_leaks_and_no_overwrite')
        path.unlink()
        old_connect = bake._connect
        calls = [0]
        def fail_second(*args, **kwargs):
            calls[0] += 1
            if calls[0] == 2:
                raise RuntimeError('Injected second link failure')
            return old_connect(*args, **kwargs)
        bake._connect = fail_second
        before_properties = {n.name: dict(n.items()) for n in tree.nodes}
        try:
            try:
                bake.bake_and_replace(bpy.context, mat, mix, 0, 64, 'COLOR', str(path))
            except RuntimeError as error:
                assert 'second link' in str(error)
            else:
                raise AssertionError('第二条接线应失败')
        finally:
            bake._connect = old_connect
        assert links(tree) == before_links and state() == before_state
        assert len(bpy.data.images) == image_count and len(tree.nodes) == node_count and not path.exists()
        assert {n.name: dict(n.items()) for n in tree.nodes} == before_properties
        print('PASS partial_rewire_failure_restores_links_metadata_and_removes_file')

        # 活动渲染 UV、隐式图片 UV 与显式同名 UV 是同一套来源。
        tree.links.remove(vector.links[0])
        assert analysis.analyze_output(tree, mix.outputs[0], obj) == 'TestUV'
        tree.links.new(coords.outputs['UV'], vector)
        assert analysis.analyze_output(tree, mix.outputs[0], obj) == 'TestUV'
        tree.links.new(original_vector, vector)
        # 节点组只追踪实际使用的输出；未使用的物体法线输出不能误拦截。
        group = bpy.data.node_groups.new('UV Safe Group', 'ShaderNodeTree')
        group.interface.new_socket(name='Vector', in_out='INPUT', socket_type='NodeSocketVector')
        group.interface.new_socket(name='Color', in_out='OUTPUT', socket_type='NodeSocketColor')
        group.interface.new_socket(name='Unused Normal', in_out='OUTPUT', socket_type='NodeSocketVector')
        start, end = group.nodes.new('NodeGroupInput'), group.nodes.new('NodeGroupOutput')
        image = group.nodes.new('ShaderNodeTexImage')
        image.image = sources[0].image
        group.links.new(start.outputs[0], image.inputs['Vector'])
        group.links.new(image.outputs[0], end.inputs[0])
        geo = group.nodes.new('ShaderNodeNewGeometry')
        group.links.new(geo.outputs['Normal'], end.inputs[1])
        instance = tree.nodes.new('ShaderNodeGroup')
        instance.node_tree = group
        tree.links.new(original_vector, instance.inputs[0])
        assert analysis.analyze_output(tree, instance.outputs[0], obj) == 'TestUV'
        group_path = OUT / 'group.png'
        group_path.unlink(missing_ok=True)
        image, _ = bake.bake_uv_image(bpy.context, mat, instance, 0, 'TestUV', 64, 'COLOR', str(group_path))
        assert float(pixels(image)[:, :3].mean()) > .05
        assert instance.node_tree == group and len(group.nodes) == 4
        print('PASS_active_implicit_uv_and_group_output_path')
        if '--4k' in sys.argv:
            full_path = OUT / 'full-4096.png'
            full_path.unlink(missing_ok=True)
            expected_count = len(mix.outputs[0].links)
            texture, count = bake.bake_and_replace(bpy.context, mat, mix, 0, 4096, 'COLOR', str(full_path))
            assert tuple(texture.image.size) == (4096, 4096) and count == expected_count
            bake._png_header(full_path, 4096)
            print('PASS actual_4096_16bit_png')
        (OUT / ('result-aces.json' if '--aces' in sys.argv else 'result.json')).write_text(
            json.dumps({'ok': True, 'version': bpy.app.version_string, 'errors': errors}), encoding='utf-8')
    finally:
        addon.unregister()


if __name__ == '__main__':
    run()
