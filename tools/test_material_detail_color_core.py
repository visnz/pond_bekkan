"""Behavior checks in an isolated factory-startup Blender process.

Run with Blender's --background --factory-startup --python-exit-code 1.
The module is resolved relative to this file, or from MATERIAL_DETAIL_MODULE.
All materials and images used here are synthetic; no user scene is opened.
"""

import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import bpy


MODULE_PATH = Path(os.environ.get(
    "MATERIAL_DETAIL_MODULE",
    str(Path(__file__).resolve().parents[1] / "core" / "material_detail_lib" / "color.py"),
))
spec = importlib.util.spec_from_file_location("material_detail_under_test", MODULE_PATH)
prototype = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prototype)


def socket_value(socket):
    value = getattr(socket, "default_value", None)
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    try:
        return list(value)
    except TypeError:
        return str(value)


def snapshot(material):
    """Primitive values only; never retain deleted Blender RNA references."""
    tree = material.node_tree
    return {
        "nodes": sorted((node.name, node.bl_idname, node.label,
                         tuple(round(v, 5) for v in node.location),
                         tuple(json.dumps(socket_value(s), sort_keys=True)
                               for s in node.inputs)) for node in tree.nodes),
        "links": sorted((link.from_node.name, link.from_socket.identifier,
                         link.to_node.name, link.to_socket.identifier)
                        for link in tree.links),
    }


def incoming(socket):
    return [(link.from_node.name, link.from_socket.identifier)
            for link in socket.links]


class MaterialDetailTests(unittest.TestCase):
    def setUp(self):
        self.material = bpy.data.materials.new("Prototype_Test_Surface")
        self.material.use_nodes = True
        self.tree = self.material.node_tree
        self.shader = next(n for n in self.tree.nodes if n.type == "BSDF_PRINCIPLED")
        self.image_a = bpy.data.images.new("Prototype_Test_Detail_A", 8, 8)
        self.image_b = bpy.data.images.new("Prototype_Test_Detail_B", 8, 8)
        mesh = bpy.data.meshes.new("Prototype_Test_Mesh")
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        mesh.uv_layers.new(name="DetailUV")
        self.obj = bpy.data.objects.new("Prototype_Test_Object", mesh)
        bpy.context.scene.collection.objects.link(self.obj)
        mesh.materials.append(self.material)
        self.config = {
            "operation_id": "test-detail-stack",
            "target_node": self.shader.name,
            "target_socket": "Base Color",
            "layers": [
                {"image_name": self.image_a.name, "uv_map": "DetailUV",
                 "label": "Broad variation", "scale": [2, 2, 1],
                 "blend_type": "MULTIPLY", "factor": 0.15},
                {"image_name": self.image_b.name, "uv_map": "DetailUV",
                 "label": "Fine variation", "scale": [12, 12, 1],
                 "blend_type": "MULTIPLY", "factor": 0.1},
            ],
        }

    def tearDown(self):
        # Remove only synthetic test data; the runner is factory-startup.
        for obj in list(bpy.data.objects):
            if obj.name.startswith("Prototype_Test_"):
                mesh = obj.data if obj.type == "MESH" else None
                bpy.data.objects.remove(obj, do_unlink=True)
                if mesh is not None and mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
        for material in list(bpy.data.materials):
            if material.name.startswith("Prototype_Test_"):
                bpy.data.materials.remove(material, do_unlink=True)
        for image in list(bpy.data.images):
            if image.name.startswith("Prototype_Test_"):
                bpy.data.images.remove(image, do_unlink=True)
        for group in list(bpy.data.node_groups):
            if group.name.startswith("Prototype_Test_") and group.users == 0:
                bpy.data.node_groups.remove(group)

    def assert_rejected_unchanged(self, call):
        before = snapshot(self.material)
        with self.assertRaises(Exception):
            call()
        self.assertEqual(before, snapshot(self.material))

    def install_existing_channels(self):
        group = bpy.data.node_groups.new("Prototype_Test_Existing_Group", "ShaderNodeTree")
        group.interface.new_socket(name="Color", in_out="OUTPUT", socket_type="NodeSocketColor")
        output = group.nodes.new("NodeGroupOutput")
        rgb = group.nodes.new("ShaderNodeRGB")
        group.links.new(rgb.outputs[0], output.inputs["Color"])
        group_node = self.tree.nodes.new("ShaderNodeGroup")
        group_node.node_tree = group
        reroute = self.tree.nodes.new("NodeReroute")
        self.tree.links.new(group_node.outputs[0], reroute.inputs[0])
        self.tree.links.new(reroute.outputs[0], self.shader.inputs["Base Color"])
        self.tree.links.new(reroute.outputs[0], self.shader.inputs["Subsurface Radius"])
        roughness = self.tree.nodes.new("ShaderNodeValue")
        self.tree.links.new(roughness.outputs[0], self.shader.inputs["Roughness"])
        normal = self.tree.nodes.new("ShaderNodeNormalMap")
        self.tree.links.new(normal.outputs[0], self.shader.inputs["Normal"])
        return group_node.name, reroute.name, group.as_pointer()

    def test_plan_and_inspect_are_read_only(self):
        self.install_existing_channels()
        before = snapshot(self.material)
        for result in (prototype.inspect_material(self.material),
                       prototype.plan_layers(self.material, self.config)):
            json.dumps(result)
        self.assertEqual(before, snapshot(self.material))

    def test_sequential_layers_preserve_other_channels_and_remove(self):
        group_name, reroute_name, group_pointer = self.install_existing_channels()
        before = snapshot(self.material)
        unaffected = {name: incoming(self.shader.inputs[name])
                      for name in ("Roughness", "Normal", "Subsurface Radius")}
        result = prototype.apply_layers(self.material, self.config)
        json.dumps(result)
        json.dumps(prototype.verify_layers(self.material, self.config["operation_id"]))
        self.assertEqual(self.tree.nodes[group_name].node_tree.as_pointer(), group_pointer)
        for name, connection in unaffected.items():
            self.assertEqual(incoming(self.shader.inputs[name]), connection)
        # Follow the color backbone from the shader back to the old reroute.
        current = self.shader.inputs["Base Color"].links[0].from_node
        mixes = []
        while current.type in {"MIX_RGB", "MIX"}:
            mixes.append(current)
            color_inputs = [s for s in current.inputs
                            if s.type == "RGBA" and s.enabled]
            self.assertEqual(len(color_inputs), 2)
            detail = color_inputs[1].links[0].from_node
            self.assertEqual(detail.type, "TEX_IMAGE")
            self.assertEqual(detail.image.name,
                             self.image_b.name if len(mixes) == 1 else self.image_a.name)
            mapping = detail.inputs["Vector"].links[0].from_node
            self.assertEqual(mapping.type, "MAPPING")
            uv = mapping.inputs["Vector"].links[0].from_node
            self.assertEqual(uv.type, "UVMAP")
            self.assertEqual(uv.uv_map, "DetailUV")
            self.assertEqual(detail.parent.type, "FRAME")
            self.assertEqual(mapping.parent, detail.parent)
            self.assertEqual(uv.parent, detail.parent)
            current = color_inputs[0].links[0].from_node
        self.assertEqual(len(mixes), 2)
        self.assertEqual(current.name, reroute_name)
        self.assertNotEqual(mixes[0].parent, mixes[1].parent)
        prototype.remove_layers(self.material, self.config["operation_id"])
        self.assertEqual(before, snapshot(self.material))

    def test_unspecified_blend_and_factor_default_to_neutral_mix(self):
        config = copy.deepcopy(self.config)
        for layer in config["layers"]:
            layer.pop("blend_type")
            layer.pop("factor")
        before = snapshot(self.material)
        prototype.apply_layers(self.material, config)
        mixes = [n for n in self.tree.nodes if n.type == "MIX_RGB"]
        self.assertEqual(len(mixes), 2)
        self.assertTrue(all(n.blend_type == "MIX" and n.inputs[0].default_value == 0
                            and not n.use_clamp for n in mixes))
        prototype.remove_layers(self.material, config["operation_id"])
        self.assertEqual(before, snapshot(self.material))

    def test_default_color_restored_after_remove(self):
        self.shader.inputs["Base Color"].default_value = [0.1, 0.2, 0.3, 1]
        before = snapshot(self.material)
        prototype.apply_layers(self.material, self.config)
        prototype.remove_layers(self.material, self.config["operation_id"])
        self.assertEqual(before, snapshot(self.material))

    def test_repeated_apply_is_idempotent_and_changed_config_rejected(self):
        prototype.apply_layers(self.material, self.config)
        applied = snapshot(self.material)
        result = prototype.apply_layers(self.material, copy.deepcopy(self.config))
        self.assertIn("already", json.dumps(result).lower())
        self.assertEqual(applied, snapshot(self.material))
        changed = copy.deepcopy(self.config)
        changed["layers"][0]["factor"] = 0.5
        self.assert_rejected_unchanged(lambda: prototype.apply_layers(self.material, changed))

    def test_missing_images_and_uv_rejected_before_mutation(self):
        for field, value in (("image_name", "Missing_Test_Image"),
                             ("uv_map", "Missing_Test_UV")):
            config = copy.deepcopy(self.config)
            config["layers"][1][field] = value
            self.assert_rejected_unchanged(lambda: prototype.apply_layers(self.material, config))

    def test_shader_ambiguity_requires_explicit_target(self):
        self.tree.nodes.new("ShaderNodeBsdfPrincipled")
        config = copy.deepcopy(self.config)
        del config["target_node"]
        self.assert_rejected_unchanged(lambda: prototype.apply_layers(self.material, config))
        prototype.apply_layers(self.material, self.config)

    def test_shared_material_requires_opt_in(self):
        mesh = self.obj.data.copy()
        second = bpy.data.objects.new("Prototype_Test_Second_Object", mesh)
        bpy.context.scene.collection.objects.link(second)
        self.assertGreaterEqual(self.material.users, 2)
        self.assert_rejected_unchanged(lambda: prototype.apply_layers(self.material, self.config))
        config = copy.deepcopy(self.config)
        config["allow_shared"] = True
        prototype.apply_layers(self.material, config)

    def test_user_rewire_prevents_remove(self):
        prototype.apply_layers(self.material, self.config)
        override = self.tree.nodes.new("ShaderNodeRGB")
        self.tree.links.new(override.outputs[0], self.shader.inputs["Base Color"])
        self.assert_rejected_unchanged(lambda: prototype.remove_layers(
            self.material, self.config["operation_id"]))

    def test_changed_hidden_default_prevents_remove(self):
        self.assertFalse(self.shader.inputs["Base Color"].is_linked)
        prototype.apply_layers(self.material, self.config)
        self.shader.inputs["Base Color"].default_value = [0.15, 0.35, 0.65, 1]
        self.assert_rejected_unchanged(lambda: prototype.remove_layers(
            self.material, self.config["operation_id"]))

    def test_unlinked_driven_default_rejected(self):
        fcurve = self.shader.inputs["Base Color"].driver_add("default_value", 0)
        fcurve.driver.expression = "0.3"
        self.assert_rejected_unchanged(lambda: prototype.apply_layers(self.material, self.config))
        self.assertEqual(fcurve.driver.expression, "0.3")

    def test_linked_duplicate_objects_require_shared_opt_in(self):
        second = bpy.data.objects.new("Prototype_Test_Linked_Object", self.obj.data)
        bpy.context.scene.collection.objects.link(second)
        self.assertEqual(self.material.users, 1)
        self.assert_rejected_unchanged(lambda: prototype.apply_layers(self.material, self.config))
        config = copy.deepcopy(self.config)
        config["allow_shared"] = True
        prototype.apply_layers(self.material, config)

    def test_user_node_parented_to_owned_frame_prevents_remove(self):
        prototype.apply_layers(self.material, self.config)
        frame = next(n for n in self.tree.nodes
                     if n.type == "FRAME" and
                     n.get("_visn_detail_owner") == self.config["operation_id"])
        original_node = next(n for n in self.tree.nodes if n.type == "OUTPUT_MATERIAL")
        original_node.parent = frame
        parent_pointer = original_node.parent.as_pointer()
        self.assert_rejected_unchanged(lambda: prototype.remove_layers(
            self.material, self.config["operation_id"]))
        self.assertEqual(original_node.parent.as_pointer(), parent_pointer)

    def test_external_use_of_owned_output_prevents_remove(self):
        prototype.apply_layers(self.material, self.config)
        last = self.shader.inputs["Base Color"].links[0].from_socket
        consumer = self.tree.nodes.new("ShaderNodeRGBToBW")
        self.tree.links.new(last, consumer.inputs[0])
        self.assert_rejected_unchanged(lambda: prototype.remove_layers(
            self.material, self.config["operation_id"]))

    def test_renaming_owned_nodes_does_not_lose_identity(self):
        before_names = {n.name for n in self.tree.nodes}
        before = snapshot(self.material)
        prototype.apply_layers(self.material, self.config)
        for index, name in enumerate([n.name for n in self.tree.nodes
                                      if n.name not in before_names]):
            node = self.tree.nodes[name]
            node.name = "Renamed_User_Node_" + str(index)
            node.label = "User's own note"
        prototype.verify_layers(self.material, self.config["operation_id"])
        prototype.remove_layers(self.material, self.config["operation_id"])
        self.assertEqual(before, snapshot(self.material))

    def test_linked_material_rejected(self):
        with tempfile.TemporaryDirectory(prefix="material-detail-test-") as directory:
            path = str(Path(directory) / "linked_material.blend")
            local = bpy.data.materials.new("Prototype_Test_Linked_Source")
            local.use_nodes = True
            bpy.data.libraries.write(path, {local})
            bpy.data.materials.remove(local)
            with bpy.data.libraries.load(path, link=True) as (source, target):
                target.materials = ["Prototype_Test_Linked_Source"]
            linked = target.materials[0]
            self.assertIsNotNone(linked.library)
            before = snapshot(linked)
            with self.assertRaises(Exception):
                prototype.apply_layers(linked, self.config)
            self.assertEqual(before, snapshot(linked))
            bpy.data.materials.remove(linked)

    def test_mid_build_failure_restores_original_graph(self):
        self.install_existing_channels()
        before = snapshot(self.material)
        image_names = sorted(image.name for image in bpy.data.images)
        build_layer = prototype._build_layer

        def build_then_fail(*args, **kwargs):
            result = build_layer(*args, **kwargs)
            if args[2] == 1:
                raise RuntimeError("Synthetic failure after second layer creation")
            return result

        with tempfile.TemporaryDirectory(prefix="material-detail-test-") as directory:
            path = Path(directory) / "Prototype_Test_Loaded_Detail.png"
            self.image_b.save_render(str(path))
            config = copy.deepcopy(self.config)
            del config["layers"][1]["image_name"]
            config["layers"][1]["image_path"] = str(path)
            with mock.patch.object(prototype, "_build_layer", side_effect=build_then_fail):
                with self.assertRaisesRegex(RuntimeError, "Synthetic failure"):
                    prototype.apply_layers(self.material, config)
        self.assertEqual(before, snapshot(self.material))
        self.assertEqual(image_names, sorted(image.name for image in bpy.data.images))

    def test_successfully_loaded_image_is_kept_after_remove(self):
        before = snapshot(self.material)
        with tempfile.TemporaryDirectory(prefix="material-detail-test-") as directory:
            path = Path(directory) / "Prototype_Test_Loaded_Detail.png"
            self.image_b.save_render(str(path))
            config = copy.deepcopy(self.config)
            del config["layers"][1]["image_name"]
            config["layers"][1]["image_path"] = str(path)
            result = prototype.apply_layers(self.material, config)
            self.assertEqual(len(result["loaded_images"]), 1)
            loaded_name = result["loaded_images"][0]
            loaded = bpy.data.images[loaded_name]
            loaded_pointer = loaded.as_pointer()
            self.assertEqual(Path(bpy.path.abspath(loaded.filepath)).resolve(), path.resolve())
            self.assertEqual(loaded.source, "FILE")
            self.assertEqual(tuple(loaded.size), (8, 8))
            prototype.remove_layers(self.material, config["operation_id"])
            self.assertEqual(before, snapshot(self.material))
            self.assertEqual(bpy.data.images[loaded_name].as_pointer(), loaded_pointer)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(MaterialDetailTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print("MATERIAL_DETAIL_TEST_RESULT=" + json.dumps({
        "blender": bpy.app.version_string,
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "success": result.wasSuccessful(),
    }, sort_keys=True))
    if not result.wasSuccessful():
        raise RuntimeError("Material detail prototype behavior tests failed")
