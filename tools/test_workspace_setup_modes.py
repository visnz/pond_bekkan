"""隔离实例验证 setup 模式：仅视窗、保留渲染、完整搭建与失败恢复。"""
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_workspace_setup import (addon, setup, assert_bootstrap, assert_settings,
                                  mesh_object, new_scene)


def custom_render_settings(scene):
    scene.render.engine = 'CYCLES'
    scene.eevee.use_raytracing = False
    scene.eevee.use_shadow_jitter_viewport = False
    scene.eevee.use_overscan = False
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 73
    scene.cycles.preview_adaptive_threshold = 0.125
    scene.cycles.use_denoising = False
    scene.cycles.use_preview_denoising = False
    scene.cycles.denoiser = 'OPTIX'
    scene.cycles.denoising_use_gpu = False
    scene.cycles.preview_denoising_use_gpu = False
    scene.render.use_motion_blur = False
    scene.render.compositor_device = 'CPU'
    scene.render.use_persistent_data = False
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.exposure = 1.25
    scene.render.fps = 24
    scene.render.fps_base = 1.001
    scene.render.filepath = '//artist/custom.jpg'
    scene.render.image_settings.file_format = 'JPEG'
    scene.render.image_settings.quality = 87
    scene.render.resolution_x = 1234
    scene.render.resolution_y = 567
    scene.render.resolution_percentage = 67


def render_snapshot(scene):
    """核对各设置容器全部可读基础字段，而非只比较 setup 的目标值。"""
    owners = (scene.render, scene.render.image_settings, scene.eevee,
              scene.eevee.ray_tracing_options, scene.cycles,
              scene.view_settings, scene.display_settings, scene.sequencer_colorspace_settings)
    values = []
    for owner in owners:
        values.append({p.identifier: (tuple(getattr(owner, p.identifier)) if getattr(p, 'is_array', False)
                                     else getattr(owner, p.identifier))
                       for p in owner.bl_rna.properties
                       if p.type in {'BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'}})
    return values, bpy.data.colorspace.working_space


def without_render_plan(function):
    original = setup.render_settings_plan
    def unexpected(*args):
        raise AssertionError('保留模式不应访问或验证渲染设置计划')
    setup.render_settings_plan = unexpected
    try:
        return function()
    finally:
        setup.render_settings_plan = original


def test_viewport_only(area):
    scene = bpy.context.scene
    scene.lock_frame_selection_to_range = False
    bpy.data.use_autopack = False
    fields = [f for f in ('show_overlays', 'show_stats', 'show_performance',
                          'show_wireframes', 'show_face_orientation')
              if hasattr(area.spaces.active.overlay, f)]
    def snapshot():
        return (render_snapshot(scene), scene.camera, scene.world,
                tuple(o.session_uid for o in scene.objects),
                tuple(c.session_uid for c in scene.collection.children),
                tuple(len(c) for c in (bpy.data.objects, bpy.data.collections, bpy.data.worlds)),
                tuple(bpy.context.selected_objects), bpy.context.active_object,
                scene.lock_frame_selection_to_range, bpy.data.use_autopack,
                tuple(bpy.context.preferences.addons.keys()), bpy.context.mode)
    def unexpected(*args):
        raise AssertionError('仅视窗不应检测/搭建场景、启用 Rigify 或访问设置计划')
    names = ('scene_setup_mode', '_ensure_rigify', 'render_settings_plan',
             'workspace_settings_plan', 'create_setup_objects', 'create_sky_world')
    original = {name: getattr(setup, name) for name in names}
    try:
        for name in names:
            setattr(setup, name, unexpected)
        for mode in ('OBJECT', 'EDIT'):
            if mode != bpy.context.object.mode:
                bpy.ops.object.mode_set(mode=mode)
            for field in fields:
                setattr(area.spaces.active.overlay, field, False)
            before = snapshot()
            assert bpy.ops.view3d.setup_workspace_visn(setup_mode='VIEWPORT_ONLY') == {'FINISHED'}
            assert snapshot() == before
            assert all(getattr(area.spaces.active.overlay, field) for field in fields)
            report = setup.last_setup_report(scene)
            assert report['setup_mode'] == 'VIEWPORT_ONLY'
            assert not report['changed'] and not report['unchanged'] and not report['scene_actions']
            if mode == 'EDIT':
                assert bpy.ops.view3d.setup_workspace_visn(setup_mode='FULL') == {'CANCELLED'}
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.view3d.localview(frame_selected=False)
        before = snapshot()
        assert bpy.ops.view3d.setup_workspace_visn(setup_mode='VIEWPORT_ONLY') == {'FINISHED'}
        assert snapshot() == before and area.spaces.active.local_view
        assert bpy.ops.view3d.setup_workspace_visn(setup_mode='PRESERVE_RENDER') == {'CANCELLED'}
        bpy.ops.view3d.localview(frame_selected=False)
    finally:
        for name, function in original.items():
            setattr(setup, name, function)
    print('PASS viewport_only_scene_untouched_object_edit_local_view')


def run():
    addon.register()
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    try:
        with bpy.context.temp_override(area=area, region=region):
            test_viewport_only(area)
            scene = bpy.context.scene
            # 新版本的出厂内容不一定符合 5.2 的严格三件套签名；此时用空场景测搭建。
            expected_mode = 'DEFAULT'
            if setup.scene_setup_mode(scene) != 'DEFAULT':
                scene = new_scene('Empty preserve bootstrap')
                expected_mode = 'EMPTY'
            custom_render_settings(scene)
            # 渲染设置改变不影响严格三件套判定。
            assert setup.scene_setup_mode(scene) == expected_mode
            before = render_snapshot(scene)
            original_camera = scene.camera
            scene.lock_frame_selection_to_range = False
            bpy.data.use_autopack = False
            report = without_render_plan(lambda: setup.setup_workspace(
                bpy.context, 'PRESERVE_RENDER'))
            assert render_snapshot(scene) == before
            assert report['setup_mode'] == 'PRESERVE_RENDER'
            assert {e['label'] for e in report['changed']} == {'限制到帧范围', '自动打包资源'}
            assert scene.lock_frame_selection_to_range and bpy.data.use_autopack
            assert scene.camera != original_camera
            assert_bootstrap(scene)
            for field in ('show_overlays', 'show_stats', 'show_wireframes', 'show_face_orientation'):
                assert getattr(area.spaces.active.overlay, field)
            objects, world, camera = set(scene.objects), scene.world, scene.camera
            # 同一入口的第二种模式，可反复运行且不会补建重复内容。
            for engine in ('BLENDER_EEVEE', 'CYCLES', 'BLENDER_WORKBENCH'):
                scene.render.engine = engine
                before = render_snapshot(scene)
                assert bpy.ops.view3d.setup_workspace_visn(
                    setup_mode='PRESERVE_RENDER') == {'FINISHED'}
                assert render_snapshot(scene) == before
                assert (set(scene.objects), scene.world, scene.camera) == (objects, world, camera)
                assert not setup.last_setup_report(scene)['changed']
            print('PASS preserve_default_bootstrap_repeat_three_engines_and_operator')

            scene = new_scene('Existing preserve')
            model = mesh_object(scene)
            custom_render_settings(scene)
            before = render_snapshot(scene)
            without_render_plan(lambda: setup.setup_workspace(bpy.context, 'PRESERVE_RENDER'))
            assert render_snapshot(scene) == before
            assert model in list(scene.objects) and scene.camera and setup._has_sky(scene.world)
            assert any(o.type == 'LIGHT' and o.data.type == 'SUN' for o in scene.objects)
            assert not any(o.type == 'ARMATURE' for o in scene.objects)
            print('PASS existing_content_missing_assets_and_color_space_preserved')

            scene = new_scene('Preserve rollback')
            model = mesh_object(scene)
            custom_render_settings(scene)
            before = render_snapshot(scene)
            scene.lock_frame_selection_to_range = False
            bpy.data.use_autopack = False
            count = tuple(len(c) for c in (bpy.data.objects, bpy.data.worlds, bpy.data.collections))
            original = setup.create_sky_world
            def fail(*args):
                original(*args)
                raise RuntimeError('Injected preserve failure')
            setup.create_sky_world = fail
            try:
                try:
                    setup.setup_workspace(bpy.context, 'PRESERVE_RENDER')
                except RuntimeError as error:
                    assert 'Injected preserve failure' in str(error)
                else:
                    raise AssertionError('应触发失败恢复')
            finally:
                setup.create_sky_world = original
            assert render_snapshot(scene) == before
            assert set(scene.objects) == {model} and scene.camera is None and scene.world is None
            assert not scene.lock_frame_selection_to_range and not bpy.data.use_autopack
            assert tuple(len(c) for c in (bpy.data.objects, bpy.data.worlds, bpy.data.collections)) == count
            print('PASS preserve_failure_rollback')

            # 省略参数仍沿用原来的全部设置，且两种模式可以相互切换。
            setup.setup_workspace(bpy.context)
            assert_settings(scene, 'CYCLES')
            assert setup.last_setup_report(scene)['setup_mode'] == 'FULL'
            print('PASS full_default_backwards_compatible')
        print('PASS_WORKSPACE_SETUP_MODES', bpy.app.version_string)
    finally:
        addon.unregister()


if __name__ == '__main__':
    run()
