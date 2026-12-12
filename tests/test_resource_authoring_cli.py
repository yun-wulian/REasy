"""Resource commands exercised through the public parser with generated assets."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.cli.main import main
from file_handlers.motbank.motbank_file import MotbankFile, MotlistItem
from file_handlers.mcambank.mcambank_file import McambankFile
from file_handlers.uvar.uvar_file import UVarFile
from file_handlers.uvar.uvar_types import TypeKind
from test_motfsm_native_writer import fixture


class ResourceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / 'output'

    def cli(self, *argv, error=False):
        with redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as log:
            code = main([*map(str, argv), '--json'])
        self.assertEqual(code, 2 if error else 0, output.getvalue() + log.getvalue())
        reply = json.loads(output.getvalue())
        self.assertEqual(reply['status'], 'error' if error else 'ok')
        return reply

    def test_catalog_tracks_parser_and_types(self):
        catalog = self.cli('capabilities')
        schema = self.cli('schema')['commands']
        self.assertEqual(catalog['command_count'], len(schema))
        self.assertEqual(set(self.cli('capabilities', '--format', 'mesh')['domains']['efx']), {'convert-sunbreak'})
        self.assertFalse(catalog['formats']['mov']['domains'])
        self.assertEqual(schema['uvar set']['kind'], 'write')
        self.assertEqual(schema['pak pack']['kind'], 'bundle')
        self.assertEqual(set(self.cli('capabilities', '--format', 'PFB')['domains']), {'pfb', 'rsz'})
        self.assertEqual(self.cli('schema', 'rsz', 'copy')['commands'], {'rsz copy': schema['rsz copy']})
        self.cli('schema', 'unknown', error=True)

    def test_rsz_graph_reindex_import_and_invalid_references(self):
        fsm = fixture(self.root, userdata=True)
        src = self.root / 'payload.rsz'
        raw = fsm.rsz_blocks.get_block('actions').file.build_validated()
        src.write_bytes(raw)
        registry = ['--registry', fsm._registry_path]
        edit = [src, *registry, '--instance', '1', '--path', 'Child', '-o', self.out]
        self.cli('rsz', 'validate', src, *registry)
        self.cli('rsz', 'schema', src, *registry)
        deps = ['rsz', 'dependencies', src, *registry, '--root', self.root, '--recursive']
        self.assertEqual(self.cli(*deps)['graph']['edges'][0]['status'], 'missing')
        child = self.root / 'Fixture' / 'shared.user.2'
        child.parent.mkdir()
        child.write_bytes(raw)
        graph = self.cli(*deps)['graph']
        self.assertEqual(graph['files'], 2)
        self.assertEqual([r['status'] for r in graph['edges']], ['resolved', 'resolved'])
        child.with_suffix('.3').write_bytes(raw)
        self.assertEqual(self.cli(*deps)['graph']['edges'][0]['status'], 'ambiguous')
        for command, expected in [(['copy'], 77), (['import', '--donor', src, '--from-instance', '2'], 77),
                                  (['new', '--class', 'Fixture.Child', '--value', '{"Value":22}'], 22)]:
            result = self.cli('rsz', command[0], *edit, *command[1:])['details']
            data = self.cli('rsz', 'dump', self.out, *registry)
            self.assertEqual(data['objects'], [result['instance']])
            fields = data['instances'][str(result['instance'])]['fields']
            self.assertEqual(fields['Child'], result['inserted'])
            self.assertEqual(data['instances'][str(fields['Child'])]['fields']['Value'], expected)
            self.assertEqual(data['userdata'][str(fields['External'])], 'fixture/shared.user')
        previous = self.out.read_bytes()
        for value in ('1', '-1', '99'):
            self.cli('rsz', 'link', *edit, '--value', value, error=True)
        self.cli('rsz', 'set', *edit, '--value', '2', error=True)
        self.cli('rsz', 'new', *edit, '--class', 'Fixture.Action', error=True)
        self.assertEqual(previous, self.out.read_bytes())
        self.assertEqual(src.read_bytes(), raw)

    def _collision(self, version):
        from file_handlers.rcol.rcol_file import RcolFile
        from file_handlers.rcol.rcol_structures import RcolGroup, RcolShape
        from file_handlers.rcol.request_set import RequestSet
        from file_handlers.rcol.shape_types import Sphere, ShapeType
        fsm = fixture(self.root, userdata=True)
        doc = RcolFile()
        doc.file_version = version
        doc.type_registry = fsm.type_registry
        doc.rsz = fsm.rsz_blocks.get_block('actions').file
        doc.rsz.object_table[:] = [1, 2]
        group, shape = RcolGroup(), RcolShape()
        group.info.guid = group.info.layer_guid = shape.info.guid = bytes(16)
        shape.info.user_data_index = 1
        shape.info.shape_type = ShapeType.Sphere
        shape.shape = Sphere()
        group.shapes, doc.groups = [shape], [group]
        request = RequestSet()
        request.info.name = 'template'
        request.info.group_userdata_index_start = 1
        doc.request_sets = [request]
        doc.setup_references(version)
        return fsm, doc

    def test_shape_edit_preserves_request_and_rejects_invalid_geometry(self):
        fsm, doc = self._collision(25)
        src = self.root / 'source.rcol.25'
        src.write_bytes(doc.write(file_version=25))
        dest = self.root / 'edited.rcol.25'
        args = ['rcol', 'shape-edit', src, '--group', '0', '--shape', '0', '-o', dest,
                '--registry', fsm._registry_path, '--value']
        for bad in ('{"radius":-1}', '{"center":[1,2]}', '{"padding":3}'):
            self.cli(*args, bad, error=True)
        self.assertFalse(dest.exists())
        result = self.cli(*args, '{"center":[1,2,3],"joint":"joint_2","radius":0.1}')
        self.assertEqual(result['details']['request_indices'], [0])
        row = self.cli('rcol', 'query', dest, '--registry', fsm._registry_path)['requests'][0]['shapes'][0]
        self.assertAlmostEqual(row['geometry']['radius'], 0.1)
        self.assertEqual(row['joint'], 'joint_2')

    def test_group_detach_shape_topology_and_request_root_mapping(self):
        from file_handlers.rcol.editing import clone_request_set
        for version in (20, 25):
            with self.subTest(version):
                fsm, doc = self._collision(version)
                clone_request_set(doc, 0, 'second')
                src = self.root / f'base.rcol.{version}'
                src.write_bytes(doc.write(file_version=version))

                def call(op, *flags, dest=None):
                    nonlocal src
                    args = ['rcol', op, src, '--registry', fsm._registry_path, *flags]
                    if dest:
                        src = self.root / f'{dest}.rcol.{version}'
                        args += ['-o', src]
                    return self.cli(*args)

                initial = call('query', '--userdata')['requests']
                if version == 25:
                    self.assertNotEqual(initial[1]['slot'], 1)
                call('request-edit', '--index', 1, '--set', 'Frame=0.1', dest='request')
                edited = call('query')['requests']
                self.assertAlmostEqual(edited[1]['fields']['Frame']['value'], 0.1)
                self.assertEqual(initial[0]['fields'], edited[0]['fields'])
                g = call('group-detach', '--index', 0, '--name', 'separate', dest='split')['details']['group']
                call('shape-copy', '--group', g, '--shape', 0, '--name', 'new', dest='copied')
                call('userdata-edit', '--index', 0, '--shape', 1, '--path', 'Value', '--value', '12', dest='value')
                call('shape-move', '--group', g, '--shape', 1, '--to', 0, dest='ordered')
                rows = call('query', '--userdata')['requests']
                self.assertEqual([x['fields']['Value']['value'] for x in rows[0]['shapes']], [12, 77])
                self.assertNotEqual(rows[0]['shapes'][0]['guid'], rows[0]['shapes'][1]['guid'])
                self.assertEqual(rows[1]['shapes'][0]['fields'], initial[1]['shapes'][0]['fields'])
                schema = self.cli('schema', 'rcol', 'userdata-edit', '--source', src, '--registry', fsm._registry_path,
                                  '--fields', '--request-index', 0, '--shape', 0, '--field-path', 'Value', '--examples')
                contract = schema['commands']['rcol userdata-edit']
                self.assertEqual(contract['fields']['Value']['value'], 12)
                self.assertTrue(self.cli(*contract['examples'][0])['dry_run'])
                call('shape-delete', '--group', g, '--shape', 0, dest='removed')
                left = call('query', '--userdata')['requests'][0]['shapes']
                self.assertEqual([x['fields']['Value']['value'] for x in left], [77])
                call('shape-add', '--group', g, '--name', 'Added', '--class', 'Fixture.Child', dest='add')
                call('shape-edit', '--group', g, '--shape', 1, '--value', '{"type":"Capsule","radius":2}', dest='type')
                self.assertEqual(call('query')['requests'][0]['shapes'][1]['type'], 'Capsule')
                if version == 25:
                    call('shape-add', '--group', g, '--mirror', '--name', 'Mirror', dest='mirror')
                    self.assertEqual(call('query')['groups'][g]['mirrors'][0]['name'], 'Mirror')
                call('request-move', '--index', 1, '--to', 0, dest='moved')
                self.assertEqual(call('query')['requests'][0]['id'], initial[1]['id'])
                call('request-info', '--index', 1, '--value', '{"key_name":"NewKey"}', dest='metadata')
                self.assertEqual(call('query')['requests'][1]['key_name'], 'NewKey')
                call('request-delete', '--index', 1, dest='unlinked')
                call('group-delete', '--group', g, dest='smaller')
                self.assertEqual(call('query')['requests'][0]['fields'], edited[1]['fields'])
                self.cli('rcol', 'group-delete', src, '--registry', fsm._registry_path, '--group', 0, '-o',
                         self.root / f'invalid.rcol.{version}', error=True)
                new = call('group-add', '--name', 'Group', dest='empty')['details']['group']
                call('group-edit', '--group', new, '--value', '{"mask_bits":7}', dest='mask')
                self.assertEqual(call('query')['groups'][new]['mask_bits'], 7)
                call('table-edit', '--table', 'joints', '--operation', 'insert', '--index', 0,
                     '--value', '{"name":"Root","position":[2,1,0]}', dest='joint')
                self.assertEqual(call('query')['joints'][0]['position'], [2., 1., 0.])
                call('table-edit', '--table', 'ignore_tags', '--operation', 'insert', '--index', 0,
                     '--value', '"Example"', dest='tag')
                call('shape-edit', '--group', 0, '--shape', 0, '--value', '{"ignore_tag_bits":1}', dest='tagbit')
                call('table-edit', '--table', 'ignore_tags', '--operation', 'insert', '--index', 0,
                     '--value', '"Second"', dest='shift')
                self.assertEqual(call('query')['requests'][0]['shapes'][0]['ignore_tag_bits'], 2)

    def test_transition_maps_and_empty_tables(self):
        from test_motfsm_map_ownership import mapped_fixture
        for constructor in (fixture, mapped_fixture):
            fsm = constructor(self.root)
            source = self.root / 'state.motfsm.43'
            source.write_bytes(fsm.build_validated())
            args = [source, '--registry', fsm._registry_path]
            self.cli('fsm', 'validate', *args)
            report = self.cli('fsm', 'transitions', *args)
            if constructor == fixture:
                self.assertEqual(report['maps'], [])
            else:
                self.assertEqual(report['maps'][0]['fields']['interpolationFrame'], 3.0)
                self.assertEqual(len(report['maps'][0]['owners']), 2)
                self.cli('fsm', 'transitions', *args, '--map-id', '999', error=True)

    def uvar(self):
        src = self.root / 'data.uvar.3'
        doc = UVarFile()
        child = UVarFile(is_embedded=True)
        child.header.name = 'Child'
        child.add_variable('old', TypeKind.Uint8, 23)
        doc.embedded_uvars.append(child)
        doc.add_variable('root', TypeKind.Single, 1.25)
        src.write_bytes(doc.write())
        return src

    def test_uvar_nested_edits_preserve_identities_and_types(self):
        src = self.uvar()
        path = 'embedded/0/variables'
        edit = ['uvar', 'set', src, '--path', path + '/0/value', '-o', self.out]
        for value in ('256', '-1', 'true', 'NaN', '1e500'):
            self.cli(*edit, '--value', value, error=True)
        self.assertFalse(self.out.exists())
        plan = self.root / 'steps.json'
        plan.write_text(json.dumps([
            ['copy', '--path', path, '--from', '0', '--name', 'copy'],
            ['move', '--path', path, '--from', '1', '--index', '0'],
            ['set', '--path', path + '/0/value', '--value', '8'],
            ['insert', '--path', path, '--value', '{"name":"vec","type":"Single","flags":64,"value":[1,2,3]}'],
            ['delete', '--path', path, '--index', '1'],
        ]))
        self.cli('uvar', 'batch', src, '--plan', plan, '-o', self.out)
        data = self.cli('uvar', 'get', self.out, '--path', path)['value']
        self.assertEqual([v['value'] for v in data], [8, [1, 2, 3]])
        old = self.cli('uvar', 'get', src, '--path', path + '/0/guid')['value']
        self.assertNotEqual(old, data[0]['guid'])
        self.cli('uvar', 'validate', self.out)
        self.assertTrue(self.cli('uvar', 'diff', src, '--other', self.out)['changes'])

    def test_expression_header_direction_and_node_remapping(self):
        src = self.uvar()
        root = UVarFile(src.read_bytes())
        inner = UVarFile(is_embedded=True)
        inner.add_variable('result', TypeKind.Boolean, False)
        root.embedded_uvars[0].embedded_uvars.append(inner)
        src.write_bytes(root.write())
        guid = str(root.variables[0].guid)
        graph = dict(output_node_id=0, nodes=[
            dict(name='LogicNode', parameters=[dict(hash=3248822590, type=7, value=1)]),
            dict(name='VariableReferenceNode', parameters=[dict(hash=3595450026, type=20, value=guid),
                                                          dict(hash=1, type=10, value=2.5)])],
            relations=[dict(src_node=1, src_port=0, dst_node=0, dst_port=1)])
        base = 'embedded/0/embedded/0/variables/0/expression'
        self.cli('uvar', 'set', src, '--path', base, '--value', json.dumps(graph), '-o', self.out)
        original = self.out.read_bytes()
        uvar = UVarFile(original)
        child = uvar.embedded_uvars[0]
        var = child.embedded_uvars[0].variables[0]
        expr = var.expression
        group = struct.unpack_from('<Q', original, uvar.header.embeds_info_offset)[0]
        embedded = group + struct.unpack_from('<Q', original, group + child.header.embeds_info_offset)[0]
        self.assertEqual(expr.start_offset, embedded + var.expression_offset)
        self.assertEqual(struct.unpack_from('<3h', original, expr.start_offset + 16), (2, 1, 0))
        self.assertEqual(struct.unpack_from('<4h', original, embedded + expr.relations_offset), (0, 1, 1, 0))
        self.assertEqual(expr.nodes[1].parameters[1].value, 2.5)
        self.assertEqual(uvar.write(), original)
        dest = self.root / 'moved.uvar.3'
        self.cli('uvar', 'move', self.out, '--path', base + '/nodes', '--from', '0', '--index', '1', '-o', dest)
        result = self.cli('uvar', 'get', dest, '--path', base)['value']
        self.assertEqual(result['output_node_id'], 1)
        self.assertEqual(result['relations'], [dict(src_node=0, src_port=0, dst_node=1, dst_port=1)])
        self.cli('uvar', 'delete', dest, '--path', base + '/nodes', '--index', '1', '-o', self.out, error=True)
        self.cli('uvar', 'set', dest, '--path', base + '/relations/0/src_node',
                 '--value', '12', '-o', self.out, error=True)
        self.assertEqual(self.out.read_bytes(), original)
        self.cli('uvar', 'delete', dest, '--path', base + '/nodes', '--index', '0', '-o', self.out)
        result = self.cli('uvar', 'get', self.out, '--path', base)['value']
        self.assertEqual(result['output_node_id'], 0)
        self.assertEqual(result['relations'], [])

    def test_plan_stages_multiple_formats_protects_inputs_and_rejects_bad_jobs(self):
        uvar = self.uvar()
        original = uvar.read_bytes()
        bank = MotbankFile()
        bank.version = 3
        bank.items.append(MotlistItem(bank_id=5, path='old'))
        source = self.root / 'data.motbank.3'
        source.write_bytes(bank.write())
        jobs = [dict(source=source.name, output='dir/output.motbank.3', steps=[
            ['motbank', 'copy', '--path', 'items', '--from', '0'],
            ['motbank', 'set', '--path', 'items/1/path', '--value', '"new"']]),
                dict(source=uvar.name, output='out.uvar.3', steps=[
                    ['uvar', 'set', '--path', 'variables/0/value', '--value', '2.5']])]
        path = self.root / 'plan.json'
        path.write_text(json.dumps(jobs))
        self.cli('plan', path, '-o', self.out, '--dry-run')
        self.assertFalse(self.out.exists())
        for bad in [dict(output='../escape'), dict(output=jobs[0]['output']),
                    dict(steps=[['uvar', 'set', '--path', 'unknown', '--value', '3']]),
                    dict(steps=[['uvar', 'set', '--help']]), dict(steps=[['pak', 'pack']])]:
            path.write_text(json.dumps([jobs[0], jobs[1] | bad]))
            self.cli('plan', path, '-o', self.out, error=True)
            self.assertFalse(self.out.exists())
        path.write_text(json.dumps([jobs[0] | dict(output=uvar.name), jobs[1]]))
        self.cli('plan', path, '-o', self.root, error=True)
        self.assertEqual(uvar.read_bytes(), original)
        path.write_text(json.dumps(jobs))
        self.cli('plan', path, '-o', self.out)
        self.assertEqual(self.cli('motbank', 'get', self.out / jobs[0]['output'], '--path', 'items/1/path')['value'], 'new')
        self.assertEqual(self.cli('uvar', 'get', self.out / jobs[1]['output'], '--path', 'variables/0/value')['value'], 2.5)

    def test_camera_bank_and_unsupported_version_field(self):
        src = self.root / 'camera.mcambank.3'
        src.write_bytes(McambankFile().write())
        self.cli('mcambank', 'insert', src, '--path', 'items', '--value', '{"bank_id":12,"path":"cam"}', '-o', self.out)
        self.assertEqual(self.cli('mcambank', 'get', self.out, '--path', 'items/0/bank_id')['value'], 12)
        doc = MotbankFile()
        doc.version = 2
        doc.items = [MotlistItem(path='a')]
        src.write_bytes(doc.write())
        self.cli('motbank', 'set', src, '--path', 'items/0/bank_type', '--value', '1', '-o', self.out, error=True)

    def test_standalone_clip_edits_use_key_ownership(self):
        from dataclasses import fields
        from file_handlers.clip.graph_operations import ClipGraphOperations, ParsedClip
        from file_handlers.clip.structures import ClipHeader
        from file_handlers.clip.enums import CLIP_MAGIC
        from file_handlers.clip.writer import ClipWriter
        doc = ParsedClip(ClipHeader(magic=CLIP_MAGIC, version=43, total_frame=20.),
                         **{f.name: [] for f in fields(ParsedClip)[1:]})
        ops = ClipGraphOperations(doc)
        node = ops.create_node(20.)
        ops.add_root_node(node)
        ops.add_node_property(node, ops.create_graph_property(20.))
        src = self.root / 'curve.clip.43'
        src.write_bytes(ClipWriter().build(doc))
        path = 'properties/0/keys'
        self.cli('timeline', 'insert', src, '--path', path, '--value', '{"frame":10,"value":1.25}', '-o', self.out)
        self.assertEqual(self.cli('timeline', 'get', self.out, '--path', path + '/1/value')['value'], '1.25')
        self.cli('timeline', 'set', self.out, '--path', path + '/0/frame', '--value', '11',
                 '-o', self.root / 'invalid', error=True)
        self.cli('timeline', 'delete', self.out, '--path', path, '--index', '1', '-o', self.root / 'restored')
        self.assertFalse(self.cli('timeline', 'diff', src, '--other', self.root / 'restored')['changes'])

    def test_timeline_structural_edits_follow_versioned_owners(self):
        from dataclasses import fields
        from file_handlers.clip.graph_operations import ParsedClip
        from file_handlers.clip.structures import ClipHeader
        from file_handlers.clip.enums import CLIP_MAGIC
        from file_handlers.clip.writer import ClipWriter
        for version in (43, 85):
            doc = ParsedClip(ClipHeader(magic=CLIP_MAGIC, version=version, total_frame=20.),
                             **{f.name: [] for f in fields(ParsedClip)[1:]})
            src = self.root / f'curve.clip.{version}'
            src.write_bytes(ClipWriter().build(doc))
            for i, (path, value) in enumerate([
                ('tracks', {'group_name': 'Layer'}),
                ('tracks/0/clips', {'unicode_name': 'Sequence'}),
                ('tracks/0/nodes' if version == 43 else 'clip_infos/0/roots', {'name': 'Root'}),
                ('nodes/0/children', {'name': 'Child'}),
                ('nodes/1/properties', {'type': 'F32', 'name': 'Visibility'}),
                ('properties/0/speed_points', {'frame': 0, 'rate': 2}),
                ('properties/0/last_keys' if version == 43 else 'properties/0/extra_keys',
                 {'frame': 10, 'value': 0.25}),
            ]):
                dest = self.root / f'curve{i}.clip.{version}'
                self.cli('timeline', 'insert', src, '--path', path, '--value', json.dumps(value), '-o', dest)
                src = dest
            self.assertEqual(self.cli('timeline', 'get', src, '--path', path + '/0/value')['value'], '0.25')
            self.cli('timeline', 'copy', src, '--path', 'nodes/0/children', '--from', 0, '-o', self.out)
            restored = self.root / 'original.clip'
            self.cli('timeline', 'delete', self.out, '--path', 'nodes/0/children', '--index', 1, '-o', restored)
            self.assertEqual(src.read_bytes(), restored.read_bytes())
            self.cli('timeline', 'delete', src, '--path', 'roots', '--index', 0, '-o', self.out, error=True)

    def test_message_order_and_translation(self):
        from file_handlers.msg.msg_handler import MsgHandler
        doc = MsgHandler()
        doc.header = {'version': 539100710}
        doc.is_encrypted = True
        doc.raw_data = struct.pack('<I4s', 539100710, b'GMSG') + bytes(64)
        doc.useLanguages = [0, 1]
        doc.add_entry(name='A', contents=['hello', 'text'])
        doc.add_entry(name='B', contents=['two', 'two'])
        src = self.root / 'locale.msg.539100710'
        src.write_bytes(doc.rebuild())
        self.cli('msg', 'set', src, '--path', 'entries/0/name', '--value', '"Z"', '-o', self.out)
        self.assertEqual(self.cli('msg', 'get', self.out, '--path', 'entries/1/content/1')['value'], 'text')
        self.cli('msg', 'move', src, '--path', 'entries', '--from', '0', '--index', '1', '-o', self.out, error=True)
        self.cli('msg', 'set', src, '--path', 'entries/0/content/1', '--value', '"updated"', '-o', self.out)
        self.assertEqual(self.cli('msg', 'get', self.out, '--path', 'entries/0/content')['value'], ['hello', 'updated'])
        self.cli('msg', 'insert', src, '--path', 'user_params', '--value',
                 '{"name":"Count","type":0,"default":17}', '-o', self.out)
        data = self.cli('msg', 'query', self.out)['data']
        self.assertEqual(data['user_params'], [{'name': 'Count', 'type': 0}])
        self.assertEqual([e['attributes'] for e in data['entries']], [[17], [17]])
        self.cli('msg', 'copy', src, '--path', 'languages', '--from', 1, '--code', 2, '--index', 0, '-o', self.out)
        self.assertEqual(self.cli('msg', 'get', self.out, '--path', 'entries/0/content')['value'], ['text', 'hello', 'text'])
        self.cli('msg', 'copy', src, '--path', 'languages', '--from', 1, '--code', 0, '-o', self.out, error=True)
        self.cli('msg', 'copy', src, '--path', 'entries', '--from', 0, '--name', 'C', '-o', self.out)
        entries = self.cli('msg', 'query', self.out)['data']['entries']
        self.assertNotEqual(entries[0]['uuid'], entries[-1]['uuid'])

    def test_material_and_uvs_fields(self):
        from file_handlers.mdf.mdf_file import MdfFile, MatData, ParamHeader, TexHeader
        from file_handlers.uvs.uvs_file import UvsFile, UvsPattern, UvsSequence, UvsTexture
        doc = MdfFile()
        mat = MatData()
        mat.header.mat_name = 'example'
        mat.header.mmtr_path = 'shader.mmtr'
        mat.textures = [TexHeader(tex_type='Main', tex_path='base.tex')]
        mat.parameters = [ParamHeader(name='Alpha', component_count=1, parameter=(1., 0., 0., 0.))]
        doc.materials = [mat]
        source = self.root / 'source.mdf2.13'
        dest = self.root / 'copy.mdf2.13'
        source.write_bytes(doc.write())
        params = ['mdf', 'set', source, '--path', 'materials/0/parameters/0/value', '-o', dest]
        self.cli(*params, '--value', '[1,2]', error=True)
        self.cli(*params, '--value', '[0.3]')
        self.assertEqual(self.cli('mdf', 'get', dest, '--path', 'materials/0/mmtr_path')['value'], 'shader.mmtr')
        self.assertAlmostEqual(self.cli('mdf', 'get', dest, '--path', 'materials/0/parameters/0/value/0')['value'], 0.3)
        uv = UvsFile()
        uv.version = 7
        uv.textures = [UvsTexture(path='a.tex')]
        uv.sequences = [UvsSequence(patterns=[UvsPattern()])]
        source = self.root / 'source.uvs.7'
        dest = self.root / 'copy.uvs.7'
        source.write_bytes(uv.write())
        args = ['uvs', 'insert', source, '--path', 'sequences/0/patterns', '-o', dest]
        self.cli(*args, '--value', '{"texture_index":1}', error=True)
        self.cli(*args, '--value', '{"left":0.5,"cutout_uvs":[[0.1,0.2]]}')
        self.assertEqual(self.cli('uvs', 'get', dest, '--path', 'sequences/0/patterns/1/left')['value'], 0.5)
        pattern = 'sequences/0/patterns/0'
        self.cli('uvs', 'insert', source, '--path', 'textures', '--value', '{"path":"b.tex"}', '--index', 0, '-o', dest)
        self.assertEqual(self.cli('uvs', 'get', dest, '--path', pattern + '/texture_index')['value'], 1)
        self.cli('uvs', 'delete', source, '--path', 'textures', '--index', 0, '-o', dest)
        self.assertEqual(self.cli('uvs', 'get', dest, '--path', pattern + '/texture_index')['value'], -1)
        self.cli('uvs', 'insert', source, '--path', pattern + '/cutout_uvs', '--value', '[0.5,0.25]', '-o', dest)
        self.assertEqual(self.cli('uvs', 'get', dest, '--path', pattern + '/cutout_uvs')['value'], [[0.5, 0.25]])

    def test_material_structure_and_target_template_mapping(self):
        from file_handlers.mdf.mdf_file import MdfFile, MatData, ParamHeader, TexHeader

        def write(path, version, shader, name, value):
            doc = MdfFile()
            doc.file_version = version
            mat = MatData()
            mat.header.mat_name = 'material'
            mat.header.mmtr_path = shader
            mat.textures = [TexHeader(tex_type='Map', tex_path=shader + '.tex')]
            mat.parameters = [ParamHeader(name=name, component_count=1, parameter=(value, 0., 0., 0.))]
            doc.materials = [mat]
            path.write_bytes(doc.write())

        source = self.root / 'base.mdf2.23'
        donor = self.root / 'other.mdf2.13'
        output = self.root / 'adapted.mdf2.23'
        write(source, 23, 'target.mmtr', 'Color', 1.0)
        write(donor, 13, 'source.mmtr', 'Tint', 0.5)
        args = ['mdf', 'adapt', source, '--donor', donor, '--from', 0, '--to', 0, '-o', output]
        self.cli(*args, error=True)
        self.cli(*args, '--map', '{"parameters":{"Tint":"Color"}}')
        row = self.cli('mdf', 'query', output)['data']['materials'][0]
        self.assertEqual(row['mmtr_path'], 'target.mmtr')
        self.assertEqual(row['parameters'][0]['value'], [0.5])
        self.assertEqual(row['textures'][0]['path'], 'source.mmtr.tex')
        self.cli('mdf', 'copy', source, '--path', 'materials', '--from', 0, '--name', 'extra', '-o', output)
        self.assertEqual(self.cli('mdf', 'get', output, '--path', 'materials/1/name')['value'], 'extra')
        self.cli('mdf', 'insert', source, '--path', 'materials/0/parameters', '--value',
                 '{"name":"new","value":[1,2,3]}', '-o', output)
        self.assertEqual(self.cli('mdf', 'get', output, '--path', 'materials/0/parameters/1/value')['value'], [1,2,3])
        self.cli('mdf', 'insert', source, '--path', 'materials/0/gpu_buffers', '--value', '["slot","data"]', '-o', output)
        self.assertEqual(self.cli('mdf', 'get', output, '--path', 'materials/0/gpu_buffers/0')['value'], ['slot','data'])

    def test_shader_program_local_relocation_and_interface_check(self):
        from file_handlers.mmtr.programs import Programs

        def sdf(binding, body):
            start = 16 + 2 * 264
            header = bytearray(start)
            struct.pack_into('<4sHHQ', header, 0, b'SDF\0', 1, 2, start)
            dxbc = bytearray(40)
            dxbc.extend(b'PSV0' + struct.pack('<I', len(binding)) + binding)
            second = len(dxbc)
            dxbc.extend(b'DXIL' + struct.pack('<II', len(body) + 4, 0x10066) + body)
            struct.pack_into('<4s16x5I', dxbc, 0, b'DXBC', 1, len(dxbc), 2, 40, second)
            for row in (16, 280):
                struct.pack_into('<QQ', header, row + 8, start, start)
                struct.pack_into('<II', header, row + 184, len(dxbc), len(dxbc))
            return bytes(header + dxbc)

        src, donor = self.root / 'source.mmtr.220427553', self.root / 'donor.mmtr.220427553'
        src.write_bytes(sdf(b'bindings', b'old'))
        donor.write_bytes(sdf(b'other', b'new'))
        self.assertEqual(self.cli('inspect', src)['format'], 'mmtr')
        args = [src, '--record', 0, '--slot', 1, '--donor', donor, '--from', 1]
        self.assertFalse(self.cli('mmtr', 'compare', *args)['reflection_match'])
        self.cli('mmtr', 'replace', *args, '--experimental', '-o', self.out, error=True)
        donor.write_bytes(sdf(b'bindings', b'new payload'))
        self.cli('mmtr', 'replace', *args, '-o', self.out, error=True)
        self.cli('mmtr', 'replace', *args, '--experimental', '-o', self.out)
        saved = Programs(self.out.read_bytes())
        self.assertEqual(saved.get(0, 0), saved.get(0, 1))
        self.assertEqual(saved.get(0, 0).digest, Programs(donor.read_bytes()).get(1, 1).digest)
        self.assertEqual(saved.get(1, 0).digest, Programs(src.read_bytes()).get(1, 0).digest)
        self.cli('mmtr', 'validate', self.out)

    def test_mesh_writer_edits_selected_buffer_and_keeps_other_lods(self):
        from test_ascendance_mesh import triangle_mesh
        from file_handlers.mesh.authoring import Geometry
        raw, streamed = triangle_mesh()
        src = self.root / 'input.mesh.241111606'
        stream = self.root / 'input.stream'
        src.write_bytes(raw)
        stream.write_bytes(streamed)
        outside = self.root / 'new.stream'
        sel = [src, '--stream', stream]
        args = ['mesh', 'edit-pair', *sel, '-o', self.out, '--output-stream', outside]
        details = self.cli('mesh', 'geometry', *sel, '--field', 'position', '--start', 1)
        self.assertEqual(details['values'][0], [2., 0., 0.])
        self.cli(*args, '--field', 'indices', '--value', '[0,2,3]', error=True)
        self.cli(*args, '--field', 'position', '--value', '[[1,2,3]]', '--output-stream', stream, error=True)
        self.assertFalse(self.out.exists())
        self.cli(*args, '--field', 'position', '--start', 1, '--value', '[[4,0,0]]')
        mesh = Geometry(self.out.read_bytes(), 241111606, outside.read_bytes())
        self.assertEqual(mesh.read(mesh.select(0, 0, 0), 'position', 1, 1), [[4., 0., 0.]])
        self.assertEqual(mesh.read(mesh.select(1, 0, 0), 'position', 1, 1), [[1., 0., 0.]])
        self.assertGreaterEqual(mesh.data.bounding_box[1][0], 4.)
        self.assertEqual(outside.read_bytes()[16:], streamed[16:])
        self.cli('mesh', 'edit', *sel, '--lod', 1, '--field', 'uv0', '--value', '[[0.25,0.75]]', '-o', self.out)
        self.assertEqual(struct.unpack_from('<2e', self.out.read_bytes(), 0x300 + 60), (0.25, 0.75))
        self.assertEqual(stream.read_bytes(), streamed)
        self.assertEqual(src.read_bytes(), raw)
        view = self.cli('schema', 'mesh', 'geometry', '--source', src, '--stream', stream, '--fields',
                        '--field-path', 'indices', '--lod', 1, '--examples')['commands']['mesh geometry']
        self.assertEqual(self.cli(*view['examples'][0])['values'], [0,1,2])

    def test_texture_mips_and_effect_comparison(self):
        import numpy as np
        from file_handlers.tex.tex_encoder import encode_tex28
        from file_handlers.efx.editing import empty_file
        src = self.root / 'input.tex.28'
        dds = self.root / 'out.dds'
        src.write_bytes(encode_tex28([np.full((n, n, 4), n, np.uint8) for n in (4, 2, 1)], compression='rgba8'))
        self.cli('tex', 'export-dds', src, '-o', dds, '--image', '1', error=True)
        self.cli('tex', 'export-dds', src, '-o', dds)
        self.assertEqual(self.cli('dds', 'validate', dds)['mips'], 3)
        self.cli('dds', 'encode-tex28', dds, '--compression', 'rgba8', '--color-space', 'srgb', '-o', self.out)
        self.assertEqual(src.read_bytes(), self.out.read_bytes())
        self.cli('tex', 'validate', self.out)
        efx = self.root / 'empty.efx.2818730'
        efx.write_bytes(empty_file(2818730, 1).build_validated())
        self.assertTrue(self.cli('efx', 'validate', efx)['identical'])
        self.assertEqual(self.cli('efx', 'diff', efx, '--other', efx)['changes'], [])

    def test_collision_filter_and_wel(self):
        from file_handlers.cfil.cfil_file import CfilFile
        from file_handlers.wel.wel_file import WELFile
        doc = CfilFile()
        doc.version = 3
        src = self.root / 'filter.cfil.3'
        dest = self.root / 'out.cfil.3'
        src.write_bytes(doc.write())
        args = ['cfil', 'insert', src, '--path', 'mask_ids', '-o', dest, '--value']
        self.cli(*args, '256', error=True)
        self.cli(*args, '7')
        self.assertEqual(self.cli('cfil', 'get', dest, '--path', 'mask_ids')['value'], [7])
        src = self.root / 'source.wel.11'
        src.write_bytes(WELFile(trailing_data=b'tail').write())
        self.cli('wel', 'insert', src, '--path', 'events', '--value',
                 '{"mEventId":9,"mPriority":{"mMode":2}}', '-o', self.out)
        self.assertTrue(self.out.read_bytes().endswith(b'tail'))
        self.assertEqual(self.cli('wel', 'get', self.out, '--path', 'events/0/mPriority/mMode')['value'], 2)

    def test_layout_and_font_bindings(self):
        import uuid
        from file_handlers.gui.model import GuiDocument, GuiObject
        from file_handlers.gui.serializer import serialize_gui
        from file_handlers.ift.model import IftData, IftEntry
        from file_handlers.ift.codec import encode_ift
        from file_handlers.gcf.model import GcfData, FontSlotMapping
        from file_handlers.gcf.codec import encode_gcf
        obj = GuiObject(uuid.uuid4(), uuid.UUID(int=0), 'root', 'via.gui.Control')
        gui = serialize_gui(GuiDocument(270020, obj, [], objects=[obj]))
        icons = encode_ift(IftData(1, 1., 12., 0, 'test.uvs', [IftEntry('icon', 0, 0, 1., 2.)]))
        fonts = encode_gcf(GcfData(15, 0, 1, 1, 1, 1., 0, None, [
            FontSlotMapping(0, '', 0, '', ('test.oft',), (1., 1.))]))
        for domain, raw, path, value in [('gui', gui, 'objects/0/name', 'new'),
                                         ('ift', icons, 'entries/0/width', 3.5),
                                         ('gcf', fonts, 'font_slots/0/asset_paths/0', 'b.oft')]:
            with self.subTest(domain):
                src = self.root / ('example.' + domain)
                src.write_bytes(raw)
                self.cli(domain, 'set', src, '--path', path, '--value', json.dumps(value), '-o', self.out)
                self.assertEqual(self.cli(domain, 'get', self.out, '--path', path)['value'], value)

    @staticmethod
    def _gui43():
        from utils.hash_util import murmur3_hash_utf16le
        buf = bytearray(752)
        def string(text, wide=False):
            start = len(buf)
            buf.extend((text + '\0').encode('utf-16le' if wide else 'ascii'))
            return start
        root = string('Root', True)
        view = string('View', True)
        anim = string('Idle', True)
        cls = string('via.gui.Control')
        field = string('Value')
        struct.pack_into('<I4s6Q', buf, 0, 430033, b'GUIR', 56, 648, 656, 664, 736, 744)
        struct.pack_into('<4Q', buf, 56, 88, 160, 1, 88)
        struct.pack_into('<6Q', buf, 88, 1, 0, root, cls, 136, 144)
        struct.pack_into('<IIQ', buf, 144, 1, 1, 328)
        struct.pack_into('<14Q', buf, 160, 2, 0, 1, 0, 17, 0, view, cls, 272, 312, 320, 0, 0, 257)
        struct.pack_into('<QIiQqQ', buf, 272, 1, 4, -1, field, -1, murmur3_hash_utf16le('Value'))
        struct.pack_into('<5Q', buf, 328, 3, 0, 0, anim, 0)
        struct.pack_into('<4sIfIII11Q', buf, 368, b'CLIP', 43, 20., 1, 1, 1,
                         112, 152, 224, 256, 256, 256, 256, 256, 264, 280, 0)
        struct.pack_into('<HH', buf, 480, 0, 1)
        struct.pack_into('<ff', buf, 520, 0, 20)
        struct.pack_into('<HhBB', buf, 560, 1, -1, 0, 10)
        struct.pack_into('<ffI4xd', buf, 592, 0., 1., 2, 0.5)
        buf[624:630] = b'Alpha\0'
        buf[632:642] = 'Root\0'.encode('utf-16le')
        struct.pack_into('<3Q', buf, 664, 688, 704, 720)
        return bytes(buf)

    def test_gui43_preserves_native_flags_and_edits_embedded_clip(self):
        src = self.root / 'layout.gui.430033'
        raw = self._gui43()
        src.write_bytes(raw)
        self.assertTrue(self.cli('gui', 'validate', src)['identical'])
        field = self.cli('schema', 'gui', 'set', '--fields', '--examples', '--source', src,
                         '--field-path', 'objects/0/properties/0/value')['commands']['gui set']
        self.assertEqual(field['fields']['native_type'], 'S16')
        self.assertTrue(self.cli(*field['examples'][0])['dry_run'])
        self.assertFalse(self.out.exists())
        self.cli('gui', 'set', src, '--path', 'objects/0/properties/0/value', '--value', '-22', '-o', self.out)
        self.assertEqual(struct.unpack_from('<q', self.out.read_bytes(), 296)[0], -22)
        self.assertEqual(self.out.read_bytes()[328:648], raw[328:648])
        self.cli('gui', 'insert', src, '--path', 'animations/0/tracks/0/keys',
                 '--value', '{"frame":12,"value":1.25}', '-o', self.out)
        self.assertEqual(self.cli('gui', 'get', self.out, '--path', 'animations/0/tracks/0/keys/1/value')['value'], 1.25)
        edited = self.out.read_bytes()
        self.assertEqual(edited[160:208], raw[160:208])
        self.assertEqual(edited[224:272], raw[224:272])
        self.assertEqual(struct.unpack_from('<2Q', edited, 208),
                         tuple(p + len(edited) - len(raw) for p in struct.unpack_from('<2Q', raw, 208)))
        self.assertEqual(self.out.read_bytes()[472:480], bytes(8))
        self.cli('gui', 'set', src, '--path', 'animations/0/transition', '--value', '1', '-o', self.out, error=True)
        self.assertEqual(src.read_bytes(), raw)

    def test_gcf26_and_icon_array_edits(self):
        from file_handlers.gcf.model import GcfData, FontSlotMapping
        from file_handlers.gcf.codec import encode_gcf
        from file_handlers.ift.model import IftData, IftEntry
        from file_handlers.ift.codec import encode_ift
        src = self.root / 'font.gcf.26'
        grid = [FontSlotMapping(0, '', i, '', (None,), (1., 1.)) for i in range(16)]
        src.write_bytes(encode_gcf(GcfData(26, 0, 1, 16, 1, .5, 0, 'a.ift', grid, language_fonts=['a.fslt'],
                                           root_values=(22., 28., 23.), color_path='c.gcp', style_path='s.gsty')))
        self.assertTrue(self.cli('gcf', 'validate', src)['identical'])
        self.cli('gcf', 'set', src, '--path', 'language_fonts/0', '--value', '"b.fslt"', '-o', self.out)
        result = self.cli('gcf', 'query', self.out)['data']
        self.assertEqual(result['language_fonts'], ['b.fslt'])
        self.assertEqual(result['style_path'], 's.gsty')
        self.assertNotIn('delay_language_font_load', result)
        self.cli('gcf', 'insert', src, '--path', 'localize_assets', '--value', '{"slot_index":2,"path":"loc"}',
                 '-o', self.out)
        self.assertEqual(self.cli('gcf', 'get', self.out, '--path', 'localize_assets/0/path')['value'], 'loc')
        src = self.root / 'icons.ift.1'
        src.write_bytes(encode_ift(IftData(1, 1., 12., 0, 'a.uvs', [IftEntry('icon', 0, 0, 1., 2.)])))
        copy = ['ift', 'copy', src, '--path', 'entries', '--from', 0, '-o', self.out, '--name']
        self.cli(*copy, 'icon', error=True)
        self.cli(*copy, 'second')
        self.assertEqual(self.cli('ift', 'get', self.out, '--path', 'entries/1/name')['value'], 'second')
        from file_handlers.uvs.uvs_file import UvsFile, UvsPattern, UvsSequence, UvsTexture
        doc = UvsFile()
        doc.version = 7
        doc.textures = [UvsTexture(path='icons.tex')]
        doc.sequences = [UvsSequence(patterns=[UvsPattern()])]
        atlas = self.root / 'a.uvs.7'
        atlas.write_bytes(doc.write())
        self.assertEqual(self.cli('ift', 'atlas', self.out, '--uvs', atlas)['resolved_count'], 2)
        self.assertEqual(self.cli('ift', 'atlas', self.out, '--uvs', atlas, '--name', 'second')['texture_path'], 'icons.tex')

    def test_oft_horizontal_metrics_warn_on_orphan_vertical_header(self):
        from file_handlers.oft.oft_file import OftFile
        head = bytearray(54)
        struct.pack_into('>I2xH', head, 12, 0x5f0f3cf5, 1000)
        tables = {
            b'head': head, b'maxp': struct.pack('>IH', 0x10000, 2),
            b'hhea': struct.pack('>34xH', 2), b'hmtx': struct.pack('>HhHh', 400, 0, 630, -10),
            b'vhea': struct.pack('>34xH', 2),
            b'cmap': struct.pack('>4HI2H6I', 0, 1, 3, 10, 12, 12, 0, 28, 0, 1, 65, 65, 1),
        }
        sfnt = bytearray(12 + 16 * len(tables))
        struct.pack_into('>IH', sfnt, 0, 0x10000, len(tables))
        for i, (tag, raw) in enumerate(tables.items()):
            struct.pack_into('>4sIII', sfnt, 12 + 16*i, tag, 0, len(sfnt), len(raw))
            sfnt.extend(raw)
            sfnt.extend(bytes(-len(sfnt) % 4))
        src = self.root / 'font.oft.1'
        src.write_bytes(OftFile(sfnt_data=bytes(sfnt)).write())
        result = self.cli('oft', 'glyphs', src, '--text', 'AB')
        self.assertIn('vmtx', result['warnings'][0])
        self.assertEqual(result['characters'][0]['metrics'], {'advance': 630, 'side_bearing': -10})
        self.assertTrue(result['characters'][1]['missing'])
        self.cli('oft', 'glyphs', src, '--text', 'A', '--vertical', error=True)
        font = self.root / 'source.ttf'
        self.cli('oft', 'export', src, '-o', font)
        self.assertEqual(font.read_bytes(), bytes(sfnt))
        self.cli('oft', 'replace', src, '--font', font, '-o', self.out, error=True)
        self.assertFalse(self.out.exists())

    def test_hirc_graph_edges_fields_and_settings(self):
        from test_wwise_playback_graph import bank
        from file_handlers.sound.bnk_parser import create_set_rtpc_action_payload, parse_bnk
        src = self.root / 'demo.bnk'
        raw = bank([(3, create_set_rtpc_action_payload(22, 40, 2.0)),
                    (3, create_set_rtpc_action_payload(23, 40, 3.0)), (4, struct.pack('<IBI', 30, 1, 22))])
        src.write_bytes(raw)
        cfg = self.cli('schema', 'bnk', 'hirc-edit', '--source', src, '--id', 22, '--fields', '--examples',
                       '--field-path', 'Value')['commands']['bnk hirc-edit']
        self.assertEqual(cfg['fields']['Value']['value'], 2.)
        self.assertTrue(self.cli(*cfg['examples'][0])['dry_run'])
        self.assertEqual(self.cli('bnk', 'hirc', src, '--id', 30, '--targets-at', 5)['total'], 2)
        args = ['bnk', 'hirc-edit', src, '-o', self.out]
        self.cli(*args, '--id', 22, '--operation', 'delete', error=True)
        self.cli(*args, '--id', 30, '--operation', 'reference', '--value', '{"offset":5,"target":30}', error=True)
        self.cli(*args, '--id', 22, '--value', '{"Object ID":52}', error=True)
        self.assertFalse(self.out.exists())
        self.cli(*args, '--id', 22, '--value', '{"Value":7}')
        self.assertEqual(parse_bnk(self.out.read_bytes()).objects[0].structure.field('Value').value, 7)
        for op, sid, value, expected in [('reference', 30, {'offset': 5, 'target': 23}, (23,)),
                                         ('rename', 22, 42, (42,)), ('actions', 30, [23, 22], (23, 22))]:
            self.cli(*args, '--id', sid, '--operation', op, '--value', json.dumps(value))
            self.assertEqual(parse_bnk(self.out.read_bytes()).objects[2].event_action_ids, expected)
        self.cli(*args, '--chunk', 'BKHD', '--value', '{"SoundBank ID":79}')
        self.assertEqual(parse_bnk(self.out.read_bytes()).bank_id, 79)
        self.assertEqual(src.read_bytes(), raw)

    def test_hirc_legacy_event_uses_four_byte_count(self):
        from test_wwise_playback_graph import bank
        from file_handlers.sound.bnk_parser import parse_bnk
        src = self.root / 'legacy.bnk'
        stop = struct.pack('<IHIBBBB I', 20, 0x0103, 40, 0, 0, 0, 4, 0)
        src.write_bytes(bank([(3, stop), (4, struct.pack('<III', 30, 1, 20))], version=120))
        self.cli('bnk', 'hirc-edit', src, '--id', 30, '--operation', 'actions', '--value', '[20,20]', '-o', self.out)
        self.assertEqual(parse_bnk(self.out.read_bytes()).objects[1].payload, struct.pack('<4I', 30, 2, 20, 20))

    def test_bank_embedded_audio_replacement(self):
        def chunk(tag, payload):
            return tag + struct.pack('<I', len(payload)) + payload
        pcm = struct.pack('<HHIIHH', 1, 1, 8000, 16000, 2, 16)
        wav = chunk(b'RIFF', b'WAVE' + chunk(b'fmt ', pcm) + chunk(b'data', bytes(4)))
        header = chunk(b'BKHD', struct.pack('<6I', 140, 22, 0, 0, 0, 0))
        sources = chunk(b'DIDX', struct.pack('<6I', 1, 0, len(wav), 2, len(wav), len(wav)))
        src = self.root / 'test.bnk'
        src.write_bytes(header + sources + chunk(b'DATA', wav * 2))
        wem = self.root / 'new.wem'
        wem.write_bytes(wav[:-4] + b'test')
        self.assertEqual(len(self.cli('bnk', 'query', src)['tracks']), 2)
        self.assertEqual(self.cli('wem', 'query', wem)['sample_rate'], 8000)
        self.cli('bnk', 'replace', src, '--id', '1', '--wem', wem, '-o', wem, error=True)
        self.cli('bnk', 'replace', src, '--id', '1', '--wem', wem, '-o', self.out)
        for sid, expected in [(1, wem.read_bytes()), (2, wav)]:
            dest = self.root / f'{sid}.wem'
            self.cli('bnk', 'extract', self.out, '--id', sid, '-o', dest)
            self.assertEqual(dest.read_bytes(), expected)

    def test_pak_path_selection_partial_failure_and_packer_verification(self):
        from file_handlers.pak.pakfile import MAGIC
        from file_handlers.pak.utils import filepath_hash
        name = 'natives/test/data.txt'
        data = b'example'
        raw = struct.pack('<IBBHII6Q', MAGIC, 4, 0, 0, 1, 0, filepath_hash(name), 64, len(data), len(data), 0, 0) + data
        src = self.root / 'file.pak'
        src.write_bytes(raw)
        self.assertEqual(self.cli('pak', 'query', src, '--path', name)['entries'][0]['path'], name)
        for bad in ('../bad', 'missing', 'C:/bad'):
            self.cli('pak', 'extract', src, '--path', name, '--path', bad, '-o', self.out, error=True)
            self.assertFalse(self.out.exists())
        self.cli('pak', 'extract', src, '--path', name, '-o', self.out)
        self.assertEqual((self.out / name).read_bytes(), data)
        dest = self.root / 'packed.pak'

        def packer(folder, candidate):
            candidate.write_bytes(raw)
            return 0, ''

        with patch('services.pak.pak_exporter.run_local_packer', side_effect=packer):
            self.cli('pak', 'pack', self.out, '-o', dest)
            self.assertEqual(dest.read_bytes(), raw)
            (self.out / name).write_bytes(b'changed')
            self.cli('pak', 'pack', self.out, '-o', dest, error=True)
            self.assertEqual(dest.read_bytes(), raw)
