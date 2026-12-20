"""Wire fixtures independent of the generated EFX schema and serializer."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest

from file_handlers.efx.ascendance_assets import EffectPaths, convert_tex, convert_uvs
from file_handlers.efx.ascendance_conversion import Converter, remap_bones
from file_handlers.efx.ascendance_mesh import validate_rise_buffers
from file_handlers.efx.efx_file import EfxFile
from file_handlers.efx.sunbreak_validation import audit_sunbreak, payload_size
from file_handlers.mesh.mesh_file import MeshMainVersion
from file_handlers.tex.tex_file import TEX_MAGIC
from file_handlers.uvs.uvs_file import UvsFile, UvsTexture, UvsSequence, UvsPattern
from tools.cli.main import main


def effect(*attributes, beta=False):
    header = struct.pack('<4s11i', b'efxr', 1, 1, 6, *([0] * 8))
    data = header + b'flare\0' + struct.pack('<iIii', 0, 13, 1, len(attributes))
    for uid, (tag, body) in enumerate(attributes, 1):
        data += struct.pack('<i', tag)
        if beta:
            data += struct.pack('<I', len(body) + 4)
        data += struct.pack('<i', uid) + body
    return data + bytes(8)


def depth(mode, extra=0):
    return effect((192, struct.pack('<I14f', mode, 1, 2, 3, .5, 45, 6, 7, 8, 9, 10,
                                    extra, 0, 13, 14)), beta=True)


def ribbon(capacity, interval):
    return effect((3, struct.pack('<II', capacity, interval) + bytes(52)), (29, bytes(132)))


def behavior(script, params, *, beta=False, binding=-1):
    name = script.encode() + b'\0'
    body = struct.pack('<Ii', 2, len(name))
    count = struct.pack('<i', len(params))
    body += name + count if beta else count + name
    for index, (key, value) in enumerate(params):
        variable = struct.pack('<iii', 9, 1, 4)
        if beta:
            variable += struct.pack('<hhfI', binding, index, value, 0x12345678)
        else:
            variable += struct.pack('<f', value)
        variable += key.encode() + b'\0'
        body += struct.pack('<i', len(variable)) + variable
    return effect((137 if beta else 121, body), beta=beta)


class SunbreakWireTests(unittest.TestCase):
    def test_behavior_requires_native_script_and_compatible_unbound_variable(self):
        native = EfxFile.from_bytes(behavior('fx.A', [('Scale', 1)]), version=2818730)
        exact = Converter([native])
        original = behavior('fx.A', [('Scale', 4.25)], beta=True)
        src = EfxFile.from_bytes(original, version=6227468)
        self.assertEqual(exact.document(src).build_validated(), behavior('fx.A', [('Scale', 4.25)]))
        self.assertEqual(src.build_validated(), original)
        for script, key, binding in [('fx.B', 'Scale', -1), ('fx.A', 'Scale', 0), ('fx.A', 'New', -1)]:
            raw = behavior(script, [(key, 3.5)], beta=True, binding=binding)
            with self.subTest(script=script, key=key, binding=binding), self.assertRaisesRegex(ValueError, 'PtBehavior'):
                exact.document(EfxFile.from_bytes(raw, version=6227468))

    def test_gpu_mesh_controls_and_properties_have_separate_roles(self):
        from file_handlers.efx.ascendance_materials import gpu_controls, gpu_properties
        prop = struct.pack('<IiHhI4f', 1234, 2, 1, 2, 0, 0., 0., .25, .75)
        body = (struct.pack('<4I', 1, 1, 64, 80) + bytes(112) + bytes(12) +
                struct.pack('<I', len(prop)) + prop + bytes(4))
        doc = EfxFile.from_bytes(effect((229, body)), version=2818730)
        native = doc.entries[0].attributes[0].body
        source = dict(uknWilds1=30, BufferNum=0, ParticleNum=0)
        self.assertEqual(gpu_controls(source, native, 80), dict(ParticleNum=1, cbSize=30, unkn3=80))
        with self.assertRaisesRegex(ValueError, 'capacity or material'):
            gpu_controls(source, native, 64)
        with self.assertRaisesRegex(ValueError, 'capacity or material'):
            gpu_controls(dict(source, uknWilds1=0), native, 80)
        self.assertEqual(gpu_properties(native)[0]['PropertyNameUTF8Hash'], 1234)
        native['unknData'] = list(prop[:-1])
        native['unknDataSize'] = 31
        with self.assertRaisesRegex(ValueError, 'property block'):
            gpu_properties(native)

    def test_material_clip_reindexes_override_without_changing_frames(self):
        from file_handlers.efx.ascendance_materials import MeshPort
        header = struct.pack('<if6I', 2, 13., 1, 3, 0, 8, 36, 0)
        curves = (struct.pack('<II', 3, 5) +
                  b''.join(struct.pack('<fIf', t, 2, v) for t, v in [(0, 900), (7, 800), (13, 20)]))
        src = struct.pack('<II', 1, 0) + header + struct.pack('<II', 1, 1) + curves + struct.pack('<5I', 75, 0, 0, 5, 1)
        dst = struct.pack('<II', 0, 2) + header + struct.pack('<I', 1) + curves + struct.pack('<5I', 77, 0, 0, 5, 0)
        clip = EfxFile.from_bytes(effect((31, src), beta=True), version=6227468).entries[0].attributes[0].body
        template = EfxFile.from_bytes(effect((27, dst)), version=2818730)
        converter = Converter([template], allow_approximations=True, experimental_vfx=True)
        mesh = {'properties': [{}, {'PropertyNameUTF8Hash': 75}]}
        mapped = {1: (0, {'PropertyNameUTF8Hash': 81})}
        converted = MeshPort.clip(converter, mesh, mapped, clip, 'effect')
        template.entries[0].attributes[0].body = converted
        raw = template.build_validated()
        audit_sunbreak(raw)
        self.assertEqual(raw, effect((27, dst[:-20] + struct.pack('<5I', 81, 0, 0, 5, 0))))
        self.assertIsNone(MeshPort.clip(converter, mesh, {}, clip, 'effect'))
        self.assertEqual(converter.issues[-1]['feature'], 'TypeMeshClip')

    def test_obt_ribbons_use_source_ranges_and_divisions(self):
        for tag, size, flag, count_key, range_key in (
                (34, 164, 0x442, 'ShapeDivision', 'Length'),
                (33, 140, 0x95, 'Unkn', 'StretchDistance')):
            with self.subTest(tag=tag):
                payload = bytearray(size)
                struct.pack_into('<4fI3fI2f', payload, 32, .5, .1, .25, .125, 6, .375, 1., -1., flag, 2.5, .75)
                if tag == 34:
                    struct.pack_into('<2f', payload, 76, .3, .5)
                    struct.pack_into('<6f', payload, 92, -1., .125, 0., 0., 0., 0.)
                raw = effect((tag, payload), beta=True)
                source = EfxFile.from_bytes(raw, version=6227468)
                with self.assertRaisesRegex(ValueError, 'OBT geometry'):
                    Converter([]).document(source)
                result = Converter([], allow_approximations=True).document(source)
                body = result.entries[0].attributes[0].body
                self.assertEqual(body[count_key], 6)
                self.assertEqual(body[range_key], (2.5, .75))
                self.assertEqual(body['TextureRepeatNum'], .375)
                self.assertEqual(body['Width'], (.25, .125))
                if tag == 34:
                    self.assertEqual(body['LengthFlags'], 0x42)
                    self.assertEqual(body['DirectionX'], (-1., .125))
                    self.assertAlmostEqual(body['BasingPoint'][0], .3)
                else:
                    self.assertEqual(body['FollowFlags'], 0x15)
                self.assertEqual(source.build_validated(), raw)
                struct.pack_into('<f', payload, 68, float('inf'))
                bad = EfxFile.from_bytes(effect((tag, payload), beta=True), version=6227468)
                with self.assertRaisesRegex(ValueError, 'Invalid Ascendance ribbon geometry'):
                    Converter([], allow_approximations=True).document(bad)

    def test_rgb_lifecycle_preserves_unaligned_second_channel(self):
        life = struct.pack('<B6iBiB6iBi', 1, 2, 1, 40, 2, 20, 3, 0, 1, 1, 0, 0, 15, 8, 11, 5, 1, 0)
        beta = struct.pack('<III3fII3f', 4, 0xff001122, 0xffffffff, 3., 2., .5,
                           0xff773311, 0xffffffff, 1., 2., .875) + life
        source = EfxFile.from_bytes(effect((242, beta), beta=True), version=6227468)
        result = Converter([], allow_approximations=True).document(source)
        expected = struct.pack('<I3fI3f', 0xff001122, 3., 2., .5, 0xff773311, 1., 2., .875) + life
        self.assertEqual(result.write(), effect((208, expected)))

    def test_gpu_follow_keeps_capacity_and_segments(self):
        beta = struct.pack('<III4f4I4f', 0, 0xffffffff, 0xff000000, 4., 1., 0., 0.,
                           0, 64, 2, 3, .25, .125, .75, .5)
        source = EfxFile.from_bytes(effect((262, beta), beta=True), version=6227468)
        native = EfxFile.from_bytes(effect((225, struct.pack('<5I', 4, 1, 32, 1, 2) + bytes(40))), version=2818730)
        result = Converter([native], allow_approximations=True).document(source)
        self.assertEqual(result.write(), effect((225, struct.pack('<5I', 4, 1, 64, 2, 3) + beta[4:28] + beta[44:])))

    def test_trail_keeps_its_geometry_with_single_color_shader(self):
        path = 'vfx/effect_shader/PolygonStrip.vsdf\0'.encode('utf-16le')
        native = effect((2, struct.pack('<4I', 13, 7, 0, len(path)) + path), (66, bytes(84)))
        trail = bytearray(88)
        struct.pack_into('<3f', trail, 40, .875, .125, 3.75)
        rgb = bytearray(104)
        struct.pack_into('<I', rgb, 24, 0xffccbbaa)
        raw = effect((3, bytes(108)), (73, trail), (242, rgb), beta=True)
        donor = EfxFile.from_bytes(native, version=2818730)
        source = EfxFile.from_bytes(raw, version=6227468)
        converter = Converter([donor], allow_approximations=True)
        doc = converter.document(source)
        layer = {a.name: a.body for a in doc.entries[0].attributes}
        self.assertEqual(set(layer), {'EffectShader', 'TypePolygonTrail'})
        self.assertEqual(layer['TypePolygonTrail']['Length'], (.875, .125))
        self.assertEqual(layer['TypePolygonTrail']['StretchDistance'], 3.75)
        self.assertEqual(layer['TypePolygonTrail']['Color'], 0xffccbbaa)
        self.assertEqual(source.write(), raw)
        self.assertTrue(any('single-color' in x['handling'] for x in converter.issues))

    def test_report_keeps_source_parameters_for_excluded_layers(self):
        raw = effect((3, bytes(108)), (73, bytes(88)), beta=True)
        source = EfxFile.from_bytes(raw, version=6227468)
        converter = Converter([], allow_approximations=True)
        with self.assertRaisesRegex(ValueError, 'No convertible entries'):
            converter.document(source)
        row = converter.issues[-1]
        self.assertEqual(row['entry'], 'flare')
        self.assertEqual(row['source_attributes'][1]['type'], 'TypePolygonTrail')
        self.assertIn('StretchDistance', row['source_attributes'][1]['fields'])
        json.dumps(row)

    def test_depth_union_and_target_layout(self):
        for mode, values in enumerate(((.5, 2**-.5, 0), (1, 2, 3), (1, 2, 0))):
            source = EfxFile.from_bytes(depth(mode), version=6227468)
            target = Converter([]).document(source)
            expected = struct.pack('<I10f', mode, *values, 7, 8, 9, 10, 13, 14, 6)
            self.assertEqual(target.build_validated(), effect((169, expected)))
        with self.assertRaisesRegex(ValueError, 'mode 4'):
            Converter([], allow_approximations=True).document(EfxFile.from_bytes(depth(4), version=6227468))

    def test_rotate_animation_expression_boundaries(self):
        # Particle age remapped over frames 2..3, applied to X and Z speed.
        age = 2589222962
        step = struct.pack('<III fI II', 1, 6, age, 0., 2, 4, age)
        step += b''.join(struct.pack('<If', 0, x) for x in (2., 3., 0., 1.))
        step += struct.pack('<II', 3, 21)
        body = struct.pack('<I12iI', 0x11, *([2] * 12), len(step) * 2) + step * 2
        raw = effect((80, body), (82, bytes(64)))
        self.assertEqual(audit_sunbreak(raw)['types'], {80: 1, 82: 1})
        attrs = EfxFile.from_bytes(raw, version=2818730).entries[0].attributes
        self.assertEqual([a.name for a in attrs], ['RotateAnimExpression', 'ScaleAnim'])
        self.assertEqual(len(attrs[0].body['expressions']['expressions']), 2)
        self.assertEqual(payload_size(80, bytes(4) + body), len(body) + 4)
        with self.assertRaisesRegex(ValueError, 'truncated length'):
            payload_size(80, bytes(59))

    def test_delays_select_only_nonzero_rates_and_keep_the_original(self):
        from file_handlers.efx.inspection import record_data
        rotation = struct.pack('<I12f2i', 0, 1, .5, 0, 0, 3, 0, 1, 0, 1, 0, 1, 0, 3, 0)
        scale = struct.pack('<16f2i', .1, .2, 1, 0, 3, 0, 1, 0, 0, 0, 1, 0, 0, .25, 1, 0, 5, 0)
        raw = effect((87, rotation), (90, scale), beta=True)
        source = EfxFile.from_bytes(raw, version=6227468)
        result = Converter([], delay_expressions=True).document(source)
        self.assertEqual(source.build_validated(), raw)
        attrs = result.entries[0].attributes
        self.assertEqual([(a.type_id, a.unique_id) for a in attrs], [(79, 1), (80, 3), (82, 2), (83, 4)])
        for expr, mask, frame in [(attrs[1], 0x13, 3), (attrs[3], 0x87, 5)]:
            body = record_data(expr.body)
            self.assertEqual(body['expressionBits'], [mask])
            curves = body['expressions']['expressions']
            self.assertEqual(len(curves), mask.bit_count())
            for curve in curves:
                self.assertEqual(curve['parameters'][0]['parameterNameHash'], 2589222962)
                self.assertEqual(curve['parameters'][0]['source'], 2)
                self.assertEqual([c['data']['value'] for c in curve['components'][1:]],
                                 [frame - 1, frame, 0, 1, 21])
        self.assertEqual(result.build_validated(), EfxFile.from_bytes(
            result.build_validated(), version=2818730).build_validated())

    def test_variable_delay_requires_visible_approximation(self):
        raw = effect((87, bytes(52) + struct.pack('<2i', 4, 2)), beta=True)
        source = EfxFile.from_bytes(raw, version=6227468)
        with self.assertRaisesRegex(ValueError, 'RotationDelayFrame'):
            Converter([], delay_expressions=True).document(source)
        converter = Converter([], delay_expressions=True, allow_approximations=True)
        attrs = converter.document(source).entries[0].attributes
        self.assertEqual([a.name for a in attrs], ['RotateAnim'])
        self.assertEqual(converter.issues[0]['spread'], 2)

    def test_expression_id_168_is_not_depth(self):
        raw = effect((168, struct.pack('<I12iI', 0, *([2] * 12), 0)), (169, bytes(44)))
        self.assertEqual(audit_sunbreak(raw)['types'], {168: 1, 169: 1})
        doc = EfxFile.from_bytes(raw, version=2818730)
        self.assertEqual(doc.entries[0].attributes[0].name, 'DirectionalFieldParameterExpression')
        with self.assertRaises(ValueError):
            audit_sunbreak(effect((168, bytes(16)), (169, bytes(44))))
        doc.entries[0].attributes[1].type_id = 168
        with self.assertRaisesRegex(ValueError, 'does not match'):
            doc.build_validated()

    def test_gpu_billboard_semantic_offsets(self):
        raw = effect((221, bytes(32) + struct.pack('<5f', 1, 2, 3, 4, 5) + bytes(24)))
        doc = EfxFile.from_bytes(raw, version=2818730)
        body = doc.entries[0].attributes[0].body
        self.assertEqual((body['Rotation'], body['SizeScalar'], body['AlphaRate']), ((1, 2), (3, 4), 5))
        body['AlphaRate'] = .25
        expected = bytearray(raw)
        struct.pack_into('<f', expected, 48 + 6 + 16 + 8 + 48, .25)
        self.assertEqual(doc.build_validated(), expected)

    def test_gpu_mesh_playback_and_texture_lengths(self):
        texture = 'mask.tex\0'.encode('utf-16le')
        body = (bytes(32) + struct.pack('<2i4f3i', 1, 2, 3, 4, 5, 6, 7, 8, 9) + bytes(56)
                + struct.pack('<i', 1) + bytes(12)
                + struct.pack('<II', 0, len(texture)) + texture)
        raw = effect((229, body), (169, bytes(44)))
        self.assertEqual(audit_sunbreak(raw)['attributes'], 2)
        doc = EfxFile.from_bytes(raw, version=2818730)
        mesh = doc.entries[0].attributes[0].body
        self.assertEqual((mesh['PartsStartNo'], mesh['PlaySpeed'], mesh['RotationOrder']), ((1, 2), (3, 4), 9))
        mesh['texturePaths'] = ['longer_mask.tex']
        result = doc.build_validated()
        self.assertEqual(audit_sunbreak(result)['attributes'], 2)
        self.assertEqual(mesh['texBlockLength'], len('longer_mask.tex\0'.encode('utf-16le')))

    def test_zero_group_in_nested_effect_is_blocked_even_when_it_roundtrips(self):
        inner = ribbon(3, 10)
        raw = effect((141, struct.pack('<I', len(inner)) + inner))
        self.assertEqual(EfxFile.from_bytes(raw, version=2818730).write(), raw)
        with self.assertRaisesRegex(ValueError, '3 // 10'):
            audit_sunbreak(raw)
        for valid in (ribbon(30, 10), ribbon(3, 0)):
            self.assertEqual(audit_sunbreak(valid)['attributes'], 2)

    def test_refuse_unverified_and_malformed_boundaries(self):
        for tag, payload in [(999, bytes(4)), (121, bytes(16)), (168, bytes(20)),
                             (13, bytes(20) + struct.pack('<I', 4) + bytes(20))]:
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                payload_size(tag, payload)
        with self.assertRaisesRegex(ValueError, 'misaligned ribbon'):
            raw = bytearray(ribbon(30, 10))
            doc = EfxFile.from_bytes(raw, version=2818730)
            doc.entries[0].attributes[1].body['FollowFlags'] = 0xbf800000
            audit_sunbreak(doc.write())


class ShaderSelectionTests(unittest.TestCase):
    @staticmethod
    def native(name, crc, *features, primitive=(21, bytes(76))):
        path = ('vfx/effect_shader/' + name + '.vsdf\0').encode('utf-16le')
        shader = struct.pack('<4I', crc, 15, 0, len(path)) + path
        return EfxFile.from_bytes(effect((2, shader), primitive, *features), version=2818730)

    @staticmethod
    def source(*features, crc=5, primitive=None):
        if primitive is None:
            primitive = (25, struct.pack('<IIIf', 0, 0xffffffff, 0xffffffff, 1.) + bytes(60))
        return EfxFile.from_bytes(effect((3, struct.pack('<I', crc) + bytes(104)), primitive,
                                         *features, beta=True), version=6227468)

    def convert(self, source, templates):
        original = source.build_validated()
        outputs = []
        for order in (templates, reversed(templates)):
            converter = Converter(order, allow_approximations=True)
            result = converter.document(source)
            outputs.append((result.build_validated(), converter.issues))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(source.build_validated(), original)
        return {a.name: a.body for a in result.entries[0].attributes}, converter.issues

    def test_prefer_matching_features_and_break_ties_deterministically(self):
        source = self.source((107, bytes(16)))
        plain = self.native('A', 1)
        graded = self.native('B', 2, (99, bytes(16)), (101, bytes(24)))
        first = self.native('C', 3, (99, bytes(16)))
        second = self.native('D', 4, (99, bytes(16)))
        attrs, _ = self.convert(source, [plain, second, graded, first])
        self.assertEqual(attrs['EffectShader']['shaderCRCHash0'], 3)
        attrs, _ = self.convert(self.source((107, bytes(16)), crc=4), [plain, first, second])
        self.assertEqual(attrs['EffectShader']['shaderCRCHash0'], 4)

    def test_crc_does_not_override_distortion_or_missing_texture_inputs(self):
        source = self.source()
        wrong = self.native('Distort', 5, (115, bytes(20)))
        extra = self.native('Channels', 5, (105, bytes(68)))
        attrs, _ = self.convert(source, [wrong, extra, self.native('Plain', 7)])
        self.assertEqual(attrs['EffectShader']['shaderCRCHash0'], 7)
        with self.assertRaisesRegex(ValueError, 'No convertible entries.*TypeBillboard3D'):
            Converter([wrong, extra], allow_approximations=True).document(source)

    def test_rgb_renderer_precedes_explicit_single_color_approximation(self):
        rgb = bytearray(104)
        struct.pack_into('<IIf', rgb, 4, 0xff2255ee, 0xff5577ff, 3.)
        source = self.source((242, rgb))
        split = self.native('Split', 8, (208, bytes(92)))
        plain = self.native('Plain', 5)
        attrs, _ = self.convert(source, [plain, split])
        self.assertEqual(attrs['EffectShader']['shaderCRCHash0'], 8)
        self.assertEqual(attrs['RgbCommon']['Color'], 0xff2255ee)
        with self.assertRaisesRegex(ValueError, 'single-color shader'):
            Converter([plain]).document(source)
        attrs, issues = self.convert(source, [plain])
        self.assertNotIn('RgbCommon', attrs)
        body = attrs['TypeBillboard3D']
        self.assertEqual((body['Color'], body['ColorRange'], body['ColorRate']),
                         (0xff2255ee, 0xff5577ff, 3.))
        self.assertEqual(issues[0]['tint'], 'GreenCh')
        self.assertEqual(issues[0]['source_rgb']['GreenChIntensity'], 3.)

    def test_cpu_ribbon_keeps_geometry_paired_with_shader_without_path_convention(self):
        source = self.source(primitive=(38, bytes(136)))

        def ribbon_shader(name, crc, flags):
            geometry = bytearray(132)
            struct.pack_into('<I', geometry, 52, flags)
            return self.native(name, crc, primitive=(29, geometry))

        attrs, issues = self.convert(source, [ribbon_shader('Alt', 4, 7), ribbon_shader('Other', 6, 8)])
        self.assertEqual(attrs['EffectShader']['shaderCRCHash0'], 4)
        self.assertEqual(attrs['TypeRibbonFollow']['FollowFlags'], 7)
        self.assertTrue(issues[0]['shader'].endswith('Alt.vsdf'))


class ConversionCliTests(unittest.TestCase):
    def run_cli(self, *args):
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = main(['efx', *map(str, args), '--json'])
        return status, json.loads(stream.getvalue())

    def test_behavior_registry_only_enables_declared_scalars_with_native_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src, dst = root/'input.efx.6227468', root/'output.efx.2818730'
            native = root/'native.efx.2818730'
            native.write_bytes(behavior('fx.A', [('Scale', 1)]))
            src.write_bytes(behavior('fx.A', [('Scale', .5), ('WidthFactor', 3), ('Count', 2)], beta=True))
            registry = root/'target.json'
            fields = [{'name': 'WidthFactor', 'type': 'F32'}, {'name': 'Count', 'type': 'S32'}]
            registry.write_text(json.dumps({'00000001': {'name': 'fx.A', 'crc': '1', 'fields': fields}}))
            cmd = ['convert-sunbreak', src, '--template', native, '--behavior-registry', registry, '-o', dst]
            self.assertEqual(self.run_cli(*cmd)[0], 2)
            self.assertFalse(dst.exists())
            status, report = self.run_cli(*cmd, '--allow-approximations')
            self.assertEqual(status, 0, report)
            self.assertEqual([x['parameter'] for x in report['details']['issues']], ['Count'])
            self.assertEqual(dst.read_bytes(), behavior('fx.A', [('Scale', .5), ('WidthFactor', 3)]))

    def test_wilds_retail_requires_sized_layout_and_known_resource_version(self):
        raw = depth(2)
        retail = EfxFile.from_bytes(raw, version=5571972, game='MHWilds')
        self.assertEqual((retail.resource_version, retail.version), (5571972, 6227468))
        self.assertEqual(retail.build_validated(), raw)
        expected = Converter([]).document(EfxFile.from_bytes(raw, version=6227468)).build_validated()
        self.assertEqual(Converter([]).document(retail).build_validated(), expected)
        for tag in (None, 9999999):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'inferred'):
                Converter([]).document(EfxFile.from_bytes(raw, version=tag, game='MHWilds'))
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / 'retail.efx.5571972'
            dst = Path(directory) / 'rise.efx.2818730'
            src.write_bytes(raw)
            cmd = ['convert-sunbreak', src, '-o', dst]
            status, report = self.run_cli(*cmd)
            self.assertEqual(status, 0, report)
            self.assertEqual(dst.read_bytes(), expected)
            for invalid in (raw[:-1], raw + b'\0', expected):
                src.write_bytes(invalid)
                self.assertEqual(self.run_cli(*cmd)[0], 2)
                self.assertEqual(dst.read_bytes(), expected)

    def test_strict_conversion_dry_run_and_verified_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / 'beta.efx.6227468'
            dst = Path(directory) / 'rise.efx.2818730'
            src.write_bytes(depth(0, extra=1))
            cmd = ['convert-sunbreak', src, '-o', dst]
            status, error = self.run_cli(*cmd)
            self.assertEqual(status, 2)
            self.assertIn('DepthOperator', error['error'])
            self.assertFalse(dst.exists())
            status, report = self.run_cli(*cmd, '--allow-approximations', '--dry-run')
            self.assertEqual(status, 0, report)
            self.assertTrue(report['details']['issues'])
            self.assertFalse(dst.exists())
            src.write_bytes(depth(2))
            status, report = self.run_cli(*cmd)
            self.assertEqual(status, 0, report)
            self.assertFalse(report['details']['issues'])
            self.assertEqual(src.read_bytes(), depth(2))
            status, result = self.run_cli('audit-sunbreak', dst)
            self.assertEqual(status, 0, result)
            self.assertEqual(result['types'], {'169': 1})
            saved = dst.read_bytes()
            src.write_bytes(depth(4))
            self.assertEqual(self.run_cli(*cmd, '--allow-approximations')[0], 2)
            self.assertEqual(dst.read_bytes(), saved)

    def test_experimental_vfx_requires_opt_in_and_marks_the_report(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / 'source.efx.6227468'
            dst = Path(directory) / 'output.efx.2818730'
            src.write_bytes(depth(2))
            cmd = ('convert-sunbreak', src, '-o', dst, '--dry-run')
            self.assertNotIn('warning', self.run_cli(*cmd)[1]['details'])
            self.assertEqual(self.run_cli(*cmd, '--experimental-vfx')[0], 2)
            status, report = self.run_cli(*cmd, '--experimental-vfx', '--allow-approximations')
            self.assertEqual(status, 0)
            self.assertIn('may not work', report['details']['warning'])
            self.assertFalse(dst.exists())

    def test_protect_template_and_reject_wrong_suffix(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / 'beta.efx.6227468'
            donor = Path(directory) / 'native.efx.2818730'
            src.write_bytes(depth(1))
            donor.write_bytes(ribbon(30, 10))
            self.assertEqual(self.run_cli('convert-sunbreak', src, '--template', donor, '-o', donor)[0], 2)
            self.assertEqual(donor.read_bytes(), ribbon(30, 10))
            self.assertEqual(self.run_cli('convert-sunbreak', src, '-o', src.with_suffix('.99'))[0], 2)

    def test_effect_uvar_v3_keeps_bytes_and_rejects_wrong_version(self):
        from file_handlers.uvar.uvar_file import UVarFile
        group = UVarFile()
        group.header.version = 3
        group.header.name = 'VFX_group'
        raw = group.write()
        with tempfile.TemporaryDirectory() as directory:
            src, dst = (Path(directory) / (name + '.uvar.3') for name in ('wilds', 'rise'))
            src.write_bytes(raw)
            args = ('convert-sunbreak', src, '-o', dst)
            self.assertEqual(self.run_cli(*args)[0], 0)
            self.assertEqual(dst.read_bytes(), raw)
            src.write_bytes(struct.pack('<I', 2) + raw[4:])
            self.assertEqual(self.run_cli(*args)[0], 2)
            self.assertEqual(dst.read_bytes(), raw)

    def test_linked_audit_rejects_missing_and_truncated_texture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            assets = root / 'natives/STM/vfx'
            assets.mkdir(parents=True)
            source = assets / 'test.efx.2818730'
            path = 'vfx/test.uvs\0'
            body = struct.pack('<4i2fII', 0, 1, 0, 1, 1, 1, 0, len(path))
            source.write_bytes(effect((88, body + path.encode('utf-16le'))))
            atlas = UvsFile()
            atlas.version = 7
            atlas.textures = [UvsTexture(path='vfx/test.tex')]
            atlas.sequences = [UvsSequence(patterns=[UvsPattern()])]
            (assets / 'test.uvs.7').write_bytes(atlas.write())
            cmd = ('audit-sunbreak', source, '--game-dir', root)
            status, report = self.run_cli(*cmd)
            self.assertEqual(status, 2)
            self.assertIn('test.tex.28', report['error'])
            tex = assets / 'test.tex.28'
            raw = (struct.pack('<IihhhBBiiIi', TEX_MAGIC, 28, 4, 4, 1, 1, 16, 99, -1, 0, 256)
                   + bytes(8) + struct.pack('<qii', 56, 16, 16) + bytes(range(16)))
            tex.write_bytes(raw[:-1])
            self.assertEqual(self.run_cli(*cmd)[0], 2)
            tex.write_bytes(raw)
            status, report = self.run_cli(*cmd)
            self.assertEqual(status, 0, report)
            self.assertEqual(report['render_assets']['tex'], 1)


class EffectAssetTests(unittest.TestCase):
    def test_streaming_lod_keeps_its_own_vertex_count_when_made_resident(self):
        from file_handlers.efx.ascendance_mesh import select_lod
        from file_handlers.mesh.mesh_file import MeshBuffer, MeshBufferItemHeader, MeshBufferPayload, VertexBufferType
        buffer = MeshBuffer(MeshMainVersion.MHWILDS)
        headers = [MeshBufferItemHeader(VertexBufferType(tag), size, offset)
                   for tag, size, offset in ((0, 12, 0), (1, 8, 36), (2, 4, 60))]
        payload = MeshBufferPayload(vertex_bytes=bytes(72), face_bytes=struct.pack('<3H', 0, 1, 2),
                                    buffer_headers=headers)
        buffer.vertex_counts_by_buffer = {0: 1, 1: 3}
        buffer.buffer_payloads = {1: payload}
        buffer.finalize_payloads()
        draw = SimpleNamespace(buffer_index=1)
        lod = SimpleNamespace(mesh_groups=[SimpleNamespace(submeshes=[draw])])
        select_lod(buffer, SimpleNamespace(lods=[lod]), 0)
        self.assertEqual(draw.buffer_index, 0)
        self.assertEqual(buffer.vertex_counts_by_buffer, {0: 3})
        self.assertEqual(len(buffer.buffer_payloads[0].positions), 9)
        self.assertEqual(list(buffer.buffer_payloads[0].colors), [255] * 12)

    def test_joint_exception_changes_only_binding_and_bone_table(self):
        from tests.test_efx import golden
        for target in ('R_Wrist_00', None):
            doc = EfxFile.from_bytes(golden(), version=2818730)
            original = doc.bones[0].name
            pos = doc.entries[0].attributes[1].body['LocalPosition']
            remap_bones(doc, {original: target})
            check = EfxFile.from_bytes(doc.build_validated(), version=2818730)
            self.assertEqual(check.entries[0].attributes[-1].body['BoneName'], target or '')
            self.assertEqual([b.name for b in check.bones], [target] if target else [])
            self.assertEqual(check.entries[0].attributes[1].body['LocalPosition'], pos)
        with self.assertRaisesRegex(ValueError, 'No source joints'):
            remap_bones(doc, {'typo': 'Base'})

    def test_rebase_atlas_and_effect_paths_together(self):
        paths = EffectPaths('vfx/custom')
        atlas = UvsFile()
        atlas.version = 8
        atlas.textures = [UvsTexture(path='Art/VFX/T.tex', normal_path='@Art/VFX/N.tex',
                                    alpha_path='native/alpha.tex')]
        atlas.sequences = [UvsSequence(patterns=[UvsPattern()])]
        out = UvsFile()
        out.read(convert_uvs(atlas.write(), paths), 7)
        self.assertEqual(out.textures[0].path, 'vfx/custom/t.tex')
        self.assertEqual(out.textures[0].normal_path, 'vfx/custom/n.tex')
        self.assertEqual(out.textures[0].alpha_path, 'native/alpha.tex')
        uv = 'Art/VFX/T.uvs\0'
        body = struct.pack('<4i2fII', 0, 1, 0, 1, 1, 1, 0, len(uv)) + uv.encode('utf-16le')
        doc = EfxFile.from_bytes(effect((88, body)), version=2818730)
        paths.rebase(doc)
        reopened = EfxFile.from_bytes(doc.build_validated(), version=2818730)
        self.assertEqual(reopened.entries[0].attributes[0].body['UVSPath'], 'vfx/custom/t.uvs')
        with self.assertRaises(ValueError):
            paths('Art/VFX/../escape.tex')

    def test_index_allocation_cannot_be_inferred_from_draws(self):
        # Complete draw data can coexist with a zero GPU allocation.
        header = SimpleNamespace(format_version=MeshMainVersion.RE_RT, mesh_offset=128)
        buffer = SimpleNamespace(vertex_buffer_size=89520, vertex_buffer_offset=256,
                                 index_buffer_offset=89776, has_32bit_indices=False,
                                 buffer_payloads={0: SimpleNamespace(face_bytes=bytes(30644))})
        doc = SimpleNamespace(header=header, mesh_buffer=buffer)
        raw = bytearray(89776 + 30644)
        for size in (0, 30642, 30645, 30646):
            struct.pack_into('<2I', raw, 128 + 0x20, 89520, size)
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, 'index'):
                validate_rise_buffers(raw, doc)
        struct.pack_into('<2I', raw, 128 + 0x20, 89520, 30644)
        self.assertEqual(validate_rise_buffers(raw, doc), (89520, 30644))

    def test_atlas_preserves_cutouts_and_rejects_dangling_texture(self):
        atlas = UvsFile()
        atlas.version = 8
        atlas.textures = [UvsTexture(path='art/vfx/test.tex')]
        p = UvsPattern(cutout_uvs=[(0, 0), (.5, .25), (1, 1)], cutout_uv_count=3)
        atlas.sequences = [UvsSequence(patterns=[p])]
        result = UvsFile()
        result.read(convert_uvs(atlas.write()), 7)
        self.assertEqual(result.sequences[0].patterns, [p])
        p.texture_index = 2
        with self.assertRaisesRegex(ValueError, 'texture index'):
            convert_uvs(atlas.write())

    def test_mip_bytes_and_truncation(self):
        raw = (struct.pack('<IihhhBBiiIi', TEX_MAGIC, 241106027, 4, 4, 1, 1, 16, 99, -1, 0, 256)
               + bytes(8) + struct.pack('<qii', 56, 16, 16) + bytes(range(16)))
        result = convert_tex(raw)
        self.assertEqual(struct.unpack_from('<I', result, 4)[0], 28)
        self.assertEqual(result[40:], raw[40:])
        with self.assertRaises(ValueError):
            convert_tex(raw[:-1])
