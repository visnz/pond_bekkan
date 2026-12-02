"""Behavior tests for neutral channel staging in factory-startup Blender.

The module is resolved beside this test directory unless CHANNEL_STAGING_MODULE
is set. Only synthetic materials, geometry and images are used.
"""

import copy
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import bpy


MODULE_PATH = Path(os.environ.get(
    "CHANNEL_STAGING_MODULE",
    str(Path(__file__).resolve().parents[1] / "core" / "material_detail_lib" / "channels.py"),
))
spec = importlib.util.spec_from_file_location("channel_staging_under_test", MODULE_PATH)
staging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(staging)


def value(socket):
    item = getattr(socket, "default_value", None)
    if item is None or isinstance(item, (str, bool, int, float)):
        return item
    return list(item)


def snapshot(material):
    tree = material.node_tree
    return {
        "nodes": sorted((n.name, n.bl_idname, n.label,
                         tuple(round(v, 5) for v in n.location),
                         n.parent.name if n.parent else None,
                         getattr(n, "blend_type", None),
                         n.image.name if n.type == "TEX_IMAGE" and n.image else None,
                         tuple(json.dumps(value(s), sort_keys=True) for s in n.inputs))
                        for n in tree.nodes),
        "links": sorted((l.from_node.name, l.from_socket.identifier,
                         l.to_node.name, l.to_socket.identifier) for l in tree.links),
    }


def incoming(socket):
    return [(l.from_node.name, l.from_socket.identifier) for l in socket.links]


def original_at_zero(socket):
    """Resolve the exact identity endpoint for neutral MIX nodes, not a render."""
    source = socket.links[0].from_socket
    while source.node.type == "MIX_RGB":
        mix = source.node
        if mix.blend_type != "MIX" or mix.inputs[0].default_value != 0:
            raise AssertionError("Chain is not at its neutral MIX endpoint")
        if mix.use_clamp:
            raise AssertionError("Neutral staging unexpectedly clamps the source")
        source = mix.inputs[1].links[0].from_socket
    return source.node.name, source.identifier


class ChannelStagingTests(unittest.TestCase):
    def setUp(self):
        self.material = bpy.data.materials.new("Channel_Test_Surface")
        self.material.use_nodes = True
        self.tree = self.material.node_tree
        self.shader = next(n for n in self.tree.nodes if n.type == "BSDF_PRINCIPLED")
        mesh = bpy.data.meshes.new("Channel_Test_Mesh")
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        mesh.uv_layers.new(name="DetailUV")
        self.obj = bpy.data.objects.new("Channel_Test_Object", mesh)
        bpy.context.scene.collection.objects.link(self.obj)
        mesh.materials.append(self.material)
        self.images = {}
        for name in ("Rough_Source", "Spec_Source", "Normal_Source", "Detail_A", "Detail_B", "Normal_A", "Normal_B"):
            image = bpy.data.images.new("Channel_Test_" + name, 8, 8)
            image.colorspace_settings.name = "Non-Color"
            self.images[name] = image
        self.rough = self.image_node("Rough_Source")
        self.specular = self.image_node("Spec_Source")
        self.normal_image = self.image_node("Normal_Source")
        self.normal = self.tree.nodes.new("ShaderNodeNormalMap")
        self.normal.name = "Channel_Test_Existing_Normal_Decode"
        self.normal.uv_map = "DetailUV"
        self.normal.inputs["Strength"].default_value = 0.37
        self.tree.links.new(self.rough.outputs["Color"], self.shader.inputs["Roughness"])
        self.tree.links.new(self.specular.outputs["Color"], self.shader.inputs["Specular IOR Level"])
        self.tree.links.new(self.normal_image.outputs["Color"], self.normal.inputs["Color"])
        self.tree.links.new(self.normal.outputs["Normal"], self.shader.inputs["Normal"])
        authored = self.tree.nodes.new("ShaderNodeRGB")
        authored.label = "Existing authored colour"
        self.tree.links.new(authored.outputs[0], self.shader.inputs["Base Color"])
        self.config = {
            "operation_id": "channel-test-v1",
            "channels": [
                self.channel("Roughness", self.shader.name, "Roughness", [100, 0]),
                self.channel("Specular", self.shader.name, "Specular IOR Level", [100, -1200]),
                self.channel("Normal", self.normal.name, "Color", [100, -2400]),
                {"channel": "Metallic", "label": "Metallic",
                 "target_node": self.shader.name, "target_socket": "Metallic",
                 "data_type": "RGBA", "layers": []},
            ],
        }

    def channel(self, channel, node, socket, origin):
        normal = channel == "Normal"
        return {
            "channel": channel, "label": channel,
            "target_node": node, "target_socket": socket, "data_type": "RGBA",
            "origin": origin,
            "layers": [
                {"label": "Layer one", "image_name": self.images["Normal_A" if normal else "Detail_A"].name,
                 "uv_map": "DetailUV", "scale": [2, 2, 1] if normal else [-1.2, 1.2, 1],
                 "rotation": [0, 0, 0] if normal else [0, 0, 0.4]},
                {"label": "Layer two", "image_name": self.images["Normal_B" if normal else "Detail_B"].name,
                 "uv_map": "DetailUV", "scale": [5, 5, 1] if normal else [0.7, -0.7, 1],
                 "rotation": [0, 0, 0] if normal else [0, 0, -0.7]},
            ],
        }

    def image_node(self, name):
        node = self.tree.nodes.new("ShaderNodeTexImage")
        node.name = "Channel_Test_" + name
        node.image = self.images[name]
        return node

    def tearDown(self):
        for obj in list(bpy.data.objects):
            if obj.name.startswith("Channel_Test_"):
                mesh = obj.data if obj.type == "MESH" else None
                bpy.data.objects.remove(obj, do_unlink=True)
                if mesh is not None and mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
        for material in list(bpy.data.materials):
            if material.name.startswith("Channel_Test_"):
                bpy.data.materials.remove(material, do_unlink=True)
        for image in list(bpy.data.images):
            if image.name.startswith("Channel_Test_"):
                bpy.data.images.remove(image, do_unlink=True)

    def reject_unchanged(self, call):
        before = snapshot(self.material)
        with self.assertRaises(Exception):
            call()
        self.assertEqual(before, snapshot(self.material))

    def test_plan_is_read_only_and_missing_metal_is_skipped(self):
        before = snapshot(self.material)
        result = staging.plan_channel_staging(self.material, self.config)
        self.assertIn("Metallic", json.dumps(result))
        self.assertEqual(before, snapshot(self.material))
        staging.apply_channel_staging(self.material, self.config)
        self.assertFalse(self.shader.inputs["Metallic"].is_linked)
        self.assertEqual(len([n for n in self.tree.nodes if n.type == "MIX_RGB"]), 6)

    def test_neutral_chains_keep_original_signals_and_normal_decode(self):
        before = snapshot(self.material)
        original = {
            "Roughness": incoming(self.shader.inputs["Roughness"])[0],
            "Specular": incoming(self.shader.inputs["Specular IOR Level"])[0],
            "Normal": incoming(self.normal.inputs["Color"])[0],
        }
        decode_pointer = self.normal.as_pointer()
        normal_output = incoming(self.shader.inputs["Normal"])
        colour = incoming(self.shader.inputs["Base Color"])
        staging.apply_channel_staging(self.material, self.config)
        for channel, socket in (("Roughness", self.shader.inputs["Roughness"]),
                                ("Specular", self.shader.inputs["Specular IOR Level"]),
                                ("Normal", self.normal.inputs["Color"])):
            self.assertEqual(original_at_zero(socket), original[channel])
            last = socket.links[0].from_node
            for expected in (1, 0):
                self.assertEqual(last.type, "MIX_RGB")
                self.assertEqual(last.blend_type, "MIX")
                self.assertEqual(last.inputs[0].default_value, 0)
                detail = last.inputs[2].links[0].from_node
                self.assertEqual(detail.type, "TEX_IMAGE")
                image_key = ("Normal_B" if expected else "Normal_A") if channel == "Normal" else ("Detail_B" if expected else "Detail_A")
                self.assertEqual(detail.image, self.images[image_key])
                mapping = detail.inputs["Vector"].links[0].from_node
                uv = mapping.inputs["Vector"].links[0].from_node
                self.assertEqual(mapping.type, "MAPPING")
                self.assertEqual(uv.uv_map, "DetailUV")
                self.assertEqual(last.parent, detail.parent)
                self.assertEqual(last.parent.type, "FRAME")
                last = last.inputs[1].links[0].from_node
        self.assertEqual(self.normal.as_pointer(), decode_pointer)
        self.assertAlmostEqual(self.normal.inputs["Strength"].default_value, 0.37, places=5)
        self.assertEqual(incoming(self.shader.inputs["Normal"]), normal_output)
        self.assertEqual(incoming(self.shader.inputs["Base Color"]), colour)
        report = staging.verify_channel_staging(self.material, self.config["operation_id"], require_neutral=True)
        self.assertTrue(report["valid"])
        staging.remove_channel_staging(self.material, self.config["operation_id"])
        self.assertEqual(before, snapshot(self.material))

    def test_user_can_change_mode_and_factor_after_staging(self):
        staging.apply_channel_staging(self.material, self.config)
        mix = self.shader.inputs["Roughness"].links[0].from_node
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = 0.42
        report = staging.verify_channel_staging(self.material, self.config["operation_id"])
        self.assertTrue(report["valid"])
        neutral = staging.verify_channel_staging(self.material, self.config["operation_id"], require_neutral=True)
        self.assertFalse(neutral["valid"])
        self.assertEqual(mix.blend_type, "MULTIPLY")
        self.assertAlmostEqual(mix.inputs[0].default_value, 0.42, places=5)

    def test_mapping_rotation_and_signed_scales_are_preserved(self):
        staging.apply_channel_staging(self.material, self.config)
        mix = self.shader.inputs["Roughness"].links[0].from_node
        for layer in reversed(self.config["channels"][0]["layers"]):
            mapping = mix.inputs[2].links[0].from_node.inputs["Vector"].links[0].from_node
            for actual, expected in zip(mapping.inputs["Scale"].default_value, layer["scale"]):
                self.assertAlmostEqual(actual, expected, places=5)
            for actual, expected in zip(mapping.inputs["Rotation"].default_value, layer["rotation"]):
                self.assertAlmostEqual(actual, expected, places=5)
            mix = mix.inputs[1].links[0].from_node

    def test_unsafe_normal_transforms_are_rejected_before_mutation(self):
        for field, val in (("rotation", [0, 0, 0.3]), ("scale", [-2, 2, 1]), ("scale", [2, 3, 1])):
            config = copy.deepcopy(self.config)
            config["channels"][2]["layers"][0][field] = val
            self.reject_unchanged(lambda: staging.apply_channel_staging(self.material, config))

    def test_noncolor_dependency_guard_does_not_reinterpret_shared_images(self):
        image = self.images["Detail_B"]
        image.colorspace_settings.name = "sRGB"
        self.reject_unchanged(lambda: staging.apply_channel_staging(self.material, self.config))
        self.assertEqual(image.colorspace_settings.name, "sRGB")

    def test_missing_late_dependency_does_not_partly_change_earlier_channels(self):
        for field, val in (("image_name", "Channel_Test_Missing_Image"), ("uv_map", "MissingUV")):
            config = copy.deepcopy(self.config)
            config["channels"][2]["layers"][1][field] = val
            self.reject_unchanged(lambda: staging.apply_channel_staging(self.material, config))

    def test_shared_mesh_objects_require_explicit_opt_in(self):
        obj = bpy.data.objects.new("Channel_Test_Shared_Object", self.obj.data)
        bpy.context.scene.collection.objects.link(obj)
        self.assertEqual(self.material.users, 1)
        self.reject_unchanged(lambda: staging.apply_channel_staging(self.material, self.config))
        config = copy.deepcopy(self.config)
        config["allow_shared"] = True
        staging.apply_channel_staging(self.material, config)

    def test_repeated_apply_is_idempotent_and_changed_config_rejected(self):
        staging.apply_channel_staging(self.material, self.config)
        before = snapshot(self.material)
        report = staging.apply_channel_staging(self.material, copy.deepcopy(self.config))
        self.assertIn("already", json.dumps(report).lower())
        self.assertEqual(before, snapshot(self.material))
        config = copy.deepcopy(self.config)
        config["channels"][0]["layers"][0]["scale"] = [4, 4, 1]
        self.reject_unchanged(lambda: staging.apply_channel_staging(self.material, config))

    def test_rewiring_a_target_blocks_removal(self):
        staging.apply_channel_staging(self.material, self.config)
        self.tree.links.new(self.rough.outputs["Color"], self.shader.inputs["Roughness"])
        self.reject_unchanged(lambda: staging.remove_channel_staging(self.material, self.config["operation_id"]))

    def test_external_use_of_an_owned_output_blocks_removal(self):
        staging.apply_channel_staging(self.material, self.config)
        source = self.shader.inputs["Roughness"].links[0].from_socket
        consumer = self.tree.nodes.new("ShaderNodeRGBToBW")
        self.tree.links.new(source, consumer.inputs[0])
        self.reject_unchanged(lambda: staging.remove_channel_staging(self.material, self.config["operation_id"]))

    def test_renamed_added_nodes_keep_identity(self):
        before = snapshot(self.material)
        old_names = {n.name for n in self.tree.nodes}
        staging.apply_channel_staging(self.material, self.config)
        names = [n.name for n in self.tree.nodes if n.name not in old_names]
        for index, name in enumerate(names):
            self.tree.nodes[name].name = "Channel_Test_User_Name_%02d" % index
        self.assertTrue(staging.verify_channel_staging(self.material, self.config["operation_id"])["valid"])
        staging.remove_channel_staging(self.material, self.config["operation_id"])
        self.assertEqual(before, snapshot(self.material))

    def test_original_node_parented_to_added_frame_blocks_removal(self):
        old_names = {n.name for n in self.tree.nodes}
        staging.apply_channel_staging(self.material, self.config)
        frame = next(n for n in self.tree.nodes if n.type == "FRAME" and n.name not in old_names)
        self.shader.parent = frame
        self.reject_unchanged(lambda: staging.remove_channel_staging(self.material, self.config["operation_id"]))

    def test_scalar_source_is_not_silently_converted_to_rgba(self):
        convert = self.tree.nodes.new("ShaderNodeRGBToBW")
        self.tree.links.new(self.rough.outputs["Color"], convert.inputs[0])
        self.tree.links.new(convert.outputs[0], self.shader.inputs["Roughness"])
        self.reject_unchanged(lambda: staging.apply_channel_staging(self.material, self.config))

    def test_mid_build_exception_rolls_back_every_channel(self):
        before = snapshot(self.material)
        original = staging._build_layer
        def fail_after_creation(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[2] == 1 and args[3] == 1:
                raise RuntimeError("Synthetic channel build failure")
            return result
        with mock.patch.object(staging, "_build_layer", side_effect=fail_after_creation):
            with self.assertRaisesRegex(RuntimeError, "Synthetic channel build failure"):
                staging.apply_channel_staging(self.material, self.config)
        self.assertEqual(before, snapshot(self.material))


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ChannelStagingTests))
    print("CHANNEL_STAGING_TEST_RESULT=" + json.dumps({
        "blender": bpy.app.version_string, "tests": result.testsRun,
        "failures": len(result.failures), "errors": len(result.errors),
        "success": result.wasSuccessful(),
    }, sort_keys=True))
    if not result.wasSuccessful():
        raise RuntimeError("Channel staging behavior tests failed")
