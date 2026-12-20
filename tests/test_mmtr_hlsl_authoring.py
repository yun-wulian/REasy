"""Small DXC shaders, independent of the game corpus."""
from dataclasses import replace
import unittest

from file_handlers.mmtr.hlsl_authoring import pixel_source
from file_handlers.mmtr.material_implementation import (
    MaterialProgramImplementation, compile_implementation, implementation_contract, implementation_execution,
)
from file_handlers.sdf.dxbc import parse_dxbc
from file_handlers.sdf.dxc import compile_hlsl_dxc, enrich_dxil_shader
from file_handlers.sdf.shader_graph import (
    ShaderContract, ShaderGraphError, new_shader_graph, validate_shader_contract,
)


SHADER = """Texture2D<float4> ColorMap : register(t3);
struct Output { float4 color : SV_Target; float alpha : SV_Target1; };
Output main(float4 p : SV_Position)
{
    Output result;
    result.color = ColorMap.Load(int3(p.xy, 0));
    result.alpha = result.color.a;
    return result;
}
"""


class SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = compile_hlsl_dxc(SHADER, entry_point="main", target="ps_6_2").bytecode
        cls.contract = implementation_contract(ShaderContract.from_shader(enrich_dxil_shader(parse_dxbc(raw), raw)), raw)

    def body(self, source=SHADER, **options):
        return MaterialProgramImplementation("test", ((0, 0, "pixel"),), self.contract,
                                             new_shader_graph(self.contract), source, **options)

    def compile(self, item):
        return compile_implementation(item.generate(self.contract), self.contract, "dxbc-container")

    def test_full_source_does_not_depend_on_output_connections(self):
        body = self.body(SHADER.replace("main(", "Shade("), entry_point="Shade")
        self.assertEqual(body.mode, "hlsl")
        self.assertEqual(body.diagnostics(), ())
        reopened = MaterialProgramImplementation.from_dict(body.to_dict())
        self.assertEqual(reopened.entry_point, "Shade")
        self.assertEqual(reopened.source, body.source)
        self.assertTrue(validate_shader_contract(self.contract, self.compile(reopened).semantic_contract).compatible)
        with self.assertRaisesRegex(ShaderGraphError, "ABI changed"):
            body.generate(replace(self.contract, model_minor=6))

    def test_old_projects_choose_their_original_body(self):
        stored = self.body().to_dict()
        del stored["mode"], stored["entry_point"]
        legacy = MaterialProgramImplementation.from_dict(stored)
        self.assertEqual(legacy.generate(self.contract).source, SHADER)
        del stored["source"]
        graph = MaterialProgramImplementation.from_dict(stored)
        self.assertEqual(graph.mode, "graph")
        self.assertTrue(any("SV_Target" in d.message for d in graph.diagnostics() if d.severity == "error"))
        with self.assertRaises(ShaderGraphError):
            graph.generate(self.contract)

    def test_blank_source_stays_in_source_mode(self):
        item = self.body("", mode="hlsl")
        self.assertEqual(item.diagnostics()[0].severity, "error")
        with self.assertRaisesRegex(ShaderGraphError, "HLSL"):
            item.generate(self.contract)
        with self.assertRaisesRegex(ShaderGraphError, "entry point"):
            self.body(entry_point="bad name")

    def test_shader_diagnostics_and_contract_rejections(self):
        with self.assertRaisesRegex(ShaderGraphError, "error:"):
            self.compile(self.body("invalid hlsl"))
        for source, substring in ((SHADER.replace("t3)", "t37)"), "t37"),
                                  (SHADER.replace("float alpha", "float4 alpha"), "SV_Target1")):
            with self.subTest(case=substring):
                result = self.compile(self.body(source))
                report = validate_shader_contract(self.contract, result.semantic_contract)
                self.assertFalse(report.compatible)
                self.assertIn(substring, " ".join(x.message for x in report.errors))

    def test_generated_starter_and_early_depth(self):
        source = pixel_source(self.contract, early_depth_stencil=True)
        result = self.compile(self.body(source))
        self.assertTrue(implementation_execution(result.bytecode).early_depth_stencil)
        self.assertTrue(validate_shader_contract(self.contract, result.semantic_contract).compatible)
