"""Optional real-template integration tests. Set REASY_RISE_DIR to the Rise installation."""
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog

from file_handlers.mdf.mdf_file import MdfFile
from file_handlers.mmtr.implementation_editor import MaterialImplementationDialog
from file_handlers.mmtr.material_editor import MmtrMaterialEditor
from file_handlers.mmtr.material_implementation import implementation_routes
from file_handlers.mmtr.material_project import (
    MaterialBuildError, MmtrMaterialProject, build_material_project, material_authoring_coverage,
    material_program_contract, new_material_project,
)
from file_handlers.mmtr.material_variant import (
    MaterialVariantError, create_material_variant_artifacts, write_material_variant,
)
from file_handlers.mmtr.mmtr_file import MmtrFile
from file_handlers.mmtr.rise_water import DEFAULT_SOURCE, TEMPLATE, water_passes, water_project
from file_handlers.mmtr.surface_meaning import shader_bytes
from file_handlers.mmtr.water_editor import WaterFunctionDialog
from file_handlers.pak.reader import CachedPakReader
from file_handlers.sdf.shader_graph import ShaderGraphError


WATER = "stage/m05/setmodel/sm056/sm056_006/sm056_006_03/sm056_006_03.mdf2.23"
RESOURCE = "MasterMaterial/Master/Vfx/Probe.mmtr"


def parse(raw):
    return MmtrFile.from_bytes(raw, game="MHRise", resource_version=220427553).require_document()


def read_mdf(raw):
    mdf = MdfFile()
    mdf.read(raw, WATER)
    return mdf


@unittest.skipUnless(os.environ.get("REASY_RISE_DIR"), "Set REASY_RISE_DIR to run the Rise PAK tests.")
class WaterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        root = Path(os.environ["REASY_RISE_DIR"])
        reader = CachedPakReader.from_paks([str(root / path) for path in
            ("re_chunk_000.pak", "re_chunk_000.pak.patch_001.pak")], game="MHRise")
        cls.document = parse(reader.get_file("natives/stm/" + TEMPLATE).getvalue())
        cls.mdf = reader.get_file("natives/stm/" + WATER).getvalue()
        cls.index, = [i for i, mat in enumerate(read_mdf(cls.mdf).materials)
                      if mat.header.mmtr_path.casefold() == TEMPLATE.rsplit(".", 1)[0].casefold()]
        cls.project = new_material_project(cls.document, defer_shader_recovery=True)
        cls.rows = water_passes(cls.document, cls.project)

    def export(self, project, build):
        return create_material_variant_artifacts(self.document, build, project, mdf_source_data=self.mdf,
            mdf_source_path=WATER, target_mmtr_path="natives/stm/" + RESOURCE + ".220427553",
            target_mdf_path="natives/stm/test/Probe.mdf2.23", mmtr_resource_path=RESOURCE,
            material_indices=(self.index,))

    def verify_variant(self, project, build, artifacts):
        result = parse(artifacts.mmtr_data)
        self.assertEqual(result.write(), artifacts.mmtr_data)
        self.assertEqual(result.material_interface.parameters, self.document.material_interface.parameters)
        actual = {}
        for target, other in zip(self.document.sdf.targets, result.sdf.targets, strict=True):
            for p, q in zip(target.programs, other.programs, strict=True):
                self.assertEqual(p.name, q.name)
                self.assertEqual(p.depth_stencil_state, q.depth_stencil_state)
                self.assertEqual([t.packed for t in p.blend_state.render_targets],
                                 [t.packed for t in q.blend_state.render_targets])
                self.assertEqual([[x.raw for x in group] for group in p.bindings],
                                 [[x.raw for x in group] for group in q.bindings])
                for old, new in zip(p.shaders, q.shaders, strict=True):
                    self.assertEqual((old.role, old.present), (new.role, new.present))
                    if old.present and shader_bytes(old) != shader_bytes(new):
                        key = target.index, p.program_index, old.role
                        actual[key] = shader_bytes(new)
                        material_program_contract(result, *key)
        self.assertEqual(actual.keys(), implementation_routes(project).keys())
        self.assertEqual(actual, {(r.target_index, r.program_index, r.stage): r.bytecode for r in build.replacements})
        for i, (before, after) in enumerate(zip(read_mdf(self.mdf).materials,
                                                read_mdf(artifacts.mdf_data).materials, strict=True)):
            self.assertEqual(after.header.mmtr_path, RESOURCE if i == self.index else before.header.mmtr_path)
            self.assertEqual([(x.tex_type, x.tex_path) for x in before.textures],
                             [(x.tex_type, x.tex_path) for x in after.textures])
            self.assertEqual([(x.name, x.parameter) for x in before.parameters],
                             [(x.name, x.parameter) for x in after.parameters])
        return result

    def test_water_coverage_build_save_reopen_and_reedit(self):
        self.assertEqual(len(self.rows), 156)
        self.assertFalse([r.error for r in self.rows if r.error])
        self.assertEqual(sum(r.listed for r in self.rows), 78)
        self.assertEqual(sum("Instancing" in r.name for r in self.rows), 78)
        self.assertEqual(sum(bool(r.contract.resource("DynamicTransparentHDR")) for r in self.rows), 144)
        self.assertEqual({r.contract.target for r in self.rows}, {"ps_6_2", "ps_6_6"})
        project = water_project(self.document, self.project)
        coverage = material_authoring_coverage(self.document, project)
        self.assertTrue(coverage.complete)
        self.assertEqual(coverage.rebuildable_records, 156)
        build = build_material_project(project, self.document)
        self.assertEqual(build.compiled_contracts, 56)
        artifacts = self.export(project, build)
        result = self.verify_variant(project, build, artifacts)
        new_material_project(result, defer_shader_recovery=True)
        reopened = MmtrMaterialProject.from_json(artifacts.project_data.decode())
        self.assertEqual(reopened.hlsl_function.source, DEFAULT_SOURCE)
        self.assertEqual(build_material_project(reopened, result).replacements, build.replacements)
        changed = water_project(result, reopened, DEFAULT_SOURCE.replace("0.65", "0.45"))
        with self.assertRaisesRegex(MaterialVariantError, "HLSL has changed"):
            self.export(changed, build)
        edited = build_material_project(changed, result)
        self.assertEqual(len(edited.replacements), 156)
        self.assertTrue(all(x.bytecode != y.bytecode for x, y in zip(build.replacements, edited.replacements, strict=True)))

    def test_full_source_ui_only_replaces_the_selected_group(self):
        dialog = MaterialImplementationDialog(self.project, self.document)
        route = self.rows[0].route
        dialog.routes.setCurrentIndex(next(i for i in range(dialog.routes.count()) if dialog.routes.itemData(i) == route))
        dialog.new_hlsl()
        dialog.only_hlsl.setChecked(True)
        source = dialog.editor.source_text().replace("output.Output_SV_Target_0 = (float4)0;",
            "output.Output_SV_Target_0 = ColorMap.Sample(AutomaticWrap, input.Input_INTERPOLATOR_3) * ColorParam;")
        self.assertIn("ColorMap.Sample", source)
        for bad, error in (("invalid", "error:"), (source.replace("register(t4)", "register(t37)"), "t37"),
                           (source.replace("float Output_SV_Target_1", "float4 Output_SV_Target_1"), "SV_Target1"),
                           (source.replace("Output main", "[earlydepthstencil]\nOutput main"), "execution")):
            dialog.editor.set_source_text(bad)
            dialog.accept()
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertIn(error, dialog.status.text())
        dialog.editor.set_source_text(source)
        dialog.check_hlsl()
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted, dialog.status.text())
        project = MmtrMaterialProject.from_json(dialog.project.to_json())
        build = build_material_project(project, self.document)
        self.assertEqual(len(build.replacements), 4)
        self.verify_variant(project, build, self.export(project, build))

    def test_instance_only_selection_and_diagnostics(self):
        dialog = WaterFunctionDialog(self.project, self.document)
        self.assertEqual(len(dialog.selected()), 156)
        for i in range(dialog.tree.topLevelItemCount()):
            dialog.tree.topLevelItem(i).setCheckState(0, Qt.CheckState.Unchecked)
        row = next(i for i, r in enumerate(dialog.rows) if "InstancingPrecalc" in r.name)
        dialog.items[row].setCheckState(0, Qt.CheckState.Checked)
        dialog.tree.setCurrentItem(dialog.items[row])
        dialog.tabs.setCurrentWidget(dialog.preview)
        preview = dialog.preview.toPlainText()
        self.assertIn("UserMaterialInstances.Load4", preview)
        self.assertNotIn("DynamicTransparentHDR", preview)
        self.assertEqual(dialog.selected(), [dialog.rows[row].route])
        dialog.source.setPlainText(DEFAULT_SOURCE.replace("float wave =", "float wave = wrong +"))
        self.assertIsNone(dialog.check())
        self.assertIn("ShadeColor.hlsl:3:", dialog.status.text())
        self.assertEqual(dialog.source.textCursor().blockNumber(), 2)
        dialog.source.setPlainText(DEFAULT_SOURCE)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted, dialog.status.text())
        project = dialog.project
        build = build_material_project(project, self.document)
        self.assertEqual(build.buffer_layout.byte_size, 144)
        self.assertEqual(len(build.replacements), 1)
        artifacts = self.export(project, build)
        self.verify_variant(project, build, artifacts)
        with TemporaryDirectory() as tmp:
            master = Path(tmp) / "Probe.mmtr.220427553"
            mdf = Path(tmp) / "Probe.mdf2.23"
            sidecar = Path(str(master) + ".reasymaterial.json")
            with self.assertRaises(MaterialVariantError):
                write_material_variant(artifacts, target_mmtr_path=str(master), target_mdf_path=str(mdf),
                                       project_path=str(mdf))
            self.assertFalse(list(Path(tmp).iterdir()))
            write_material_variant(artifacts, target_mmtr_path=str(master), target_mdf_path=str(mdf),
                                   project_path=str(sidecar))
            self.assertEqual(master.read_bytes(), artifacts.mmtr_data)
            self.assertEqual(mdf.read_bytes(), artifacts.mdf_data)
            self.assertEqual(sidecar.read_bytes(), artifacts.project_data)
            editor = MmtrMaterialEditor()
            editor.source_path = str(master)
            editor.set_document(parse(master.read_bytes()))
            self.assertEqual(editor.project.hlsl_function.source, DEFAULT_SOURCE)
            variants = []
            editor.variant_requested.connect(lambda b, p: variants.append(b))
            editor.variant_button.click()
            self.assertEqual(len(variants), 1, editor.status.text())
            self.assertEqual(variants[0].replacements, build.replacements)

    def test_changed_layout_and_incomplete_route_table_fail(self):
        project = water_project(self.document, self.project, selected=[self.rows[0].route, self.rows[2].route])
        changed = replace(project.hlsl_function, color_offset=32)
        with self.assertRaisesRegex(ShaderGraphError, "Rebind"):
            water_project(self.document, replace(project, hlsl_function=changed))
        for invalid in (replace(project, hlsl_function=changed),
                        replace(project, implementations=project.implementations[1:])):
            with self.assertRaises(MaterialBuildError):
                build_material_project(invalid, self.document)

    def test_wrong_mdf_layout_is_rejected_before_writing(self):
        project = water_project(self.document, self.project, selected=[self.rows[0].route])
        build = build_material_project(project, self.document)
        with self.assertRaisesRegex(MaterialVariantError, "does not match the HLSL template"):
            create_material_variant_artifacts(self.document, build, project, mdf_source_data=self.mdf,
                mdf_source_path=WATER, target_mmtr_path="natives/stm/" + RESOURCE + ".220427553",
                target_mdf_path="natives/stm/test/Probe.mdf2.23", mmtr_resource_path=RESOURCE,
                material_indices=(0,))
