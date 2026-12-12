"""Walk public CLI results without relying on game data or display services."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.cli.main import build_parser, main
from test_motfsm_map_ownership import mapped_fixture


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *argv, error=False):
        with redirect_stdout(StringIO()) as buf, redirect_stderr(StringIO()) as log:
            code = main(list(map(str, argv)))
        self.assertEqual(code, 2 if error else 0, buf.getvalue()[:300] + log.getvalue()[:300])
        result = json.loads(buf.getvalue())
        self.assertEqual(result['status'], 'error' if error else 'ok')
        return result

    def test_all_examples_follow_the_registered_contract(self):
        parser = build_parser()
        schema = self.cli('schema', '--examples', '--fields', '--compact')['commands']
        self.assertEqual(len(schema), self.cli('capabilities', '--compact')['command_count'])
        for name, contract in schema.items():
            with self.subTest(command=name):
                for example in contract['examples']:
                    parsed = parser.parse_args(example)
                    self.assertEqual(parsed.domain, name.split()[0])
                    self.assertEqual(parsed.kind, contract['kind'])
                    if parsed.kind != 'read':
                        self.assertTrue(parsed.dry_run)
        full = self.cli('schema', 'fsm', 'state-transition', '--json')
        short = self.cli('--compact', 'schema', 'fsm', 'state-transition')
        self.assertLess(len(json.dumps(short)), len(json.dumps(full)))

    def test_domain_search_aliases_help_and_paging(self):
        rows = self.cli('discover', '--compact')['results']
        self.assertIn('fsm', {r['domain'] for r in rows})
        self.assertTrue(all('arguments' not in row for row in rows))
        actions = self.cli('discover', 'fsm', '--kind', 'write', '--limit', 1, '--compact')
        self.assertEqual(actions['next_offset'], 1)
        self.assertEqual(actions['results'][0]['kind'], 'write')
        self.assertNotEqual(actions['results'], self.cli('discover', 'fsm', '--kind', 'write', '--limit', 1,
                                                        '--offset', 1, '--json')['results'])
        for word in ('混合帧', 'Interpolation', 'interpolation_frame', 'blend'):
            match = self.cli('search', word, '--format', '.motfsm2.43', '--kind', 'write', '--json')['results'][0]
            self.assertEqual(match['command'], 'fsm state-transition')
            self.assertEqual(match['next'][:3], ['schema', 'fsm', 'state-transition'])
        self.assertEqual(self.cli('search', 'interpolation', '--domain', 'pak', '--compact')['total'], 0)
        self.assertEqual(self.cli('search', 'mmtr_path', '--kind', 'write', '--compact')['results'][0]['command'], 'mdf set')
        self.cli('discover', 'invalid', '--compact', error=True)
        self.cli('search', 'keys', '--offset', '-1', '--json', error=True)
        self.cli('schema', 'fsm', 'state-transition', '--fields', '--node', 'root', '--compact', error=True)
        self.cli('schema', 'uvar', 'set', '--source', 'unused', '--json', error=True)

    def test_follow_transition_fields_to_a_working_dry_run(self):
        for compact in (True, False):
            doc = mapped_fixture(self.root, compact=compact)
            source = self.root / f'input.motfsm2.{doc.version}'
            source.write_bytes(doc.source)
            found = self.cli('inspect', source, '--compact')
            self.assertEqual(found['header_version'], doc.version)
            self.assertEqual(found['format'], 'motfsm')
            self.assertIn('state-transition', found['operations']['fsm']['write'])
            self.assertIn('fsm transitions', {r['command'] for r in self.cli(*found['next'])['results']})
            args = ['fsm', 'transitions', source, '--registry', doc._registry_path, '--detail-limit', '1', '--compact']
            first = self.cli(*args)['maps'][0]
            second = self.cli(*args, '--map-id', first['id'], '--detail-offset', first['next_detail_offset'])['maps'][0]
            self.assertEqual(first['counts']['owners'], 2)
            self.assertNotEqual(first['owners'], second['owners'])
            self.assertIsNone(second['next_detail_offset'])
            self.assertEqual(self.cli(*args, '--offset', 1)['maps'], [])
            self.cli(*args, '--detail-limit', 0, error=True)
            owner = first['owners'][0]
            keyword = self.cli('search', 'interpolation', '--kind', 'write', '--format', found['format'], '--json')
            selector = [*keyword['results'][0]['next'], '--node', 'index:' + str(owner['node']),
                        '--state', owner['state'], '--source', source, '--registry', doc._registry_path, '--compact']
            result = self.cli(*selector)['commands']['fsm state-transition']
            self.assertEqual(result['fields']['interpolationFrame']['value'], 3.0)
            self.assertEqual('contOnLayerNo' in result['fields'], not compact)
            self.assertEqual(result['fields']['EndType']['maximum'], 15)
            example = result['examples'][0]
            report = self.cli(*example)
            self.assertTrue(report['dry_run'] and report['changed'])
            self.assertEqual(source.read_bytes(), doc.source)
            if compact:
                self.cli(*selector, '--field-path', 'contOnLayerNo', error=True)

    def test_scalar_schema_resolves_the_same_objects_as_writes(self):
        from test_motfsm_native_writer import fixture, Action, BHVTNode
        from file_handlers.motfsm.scalar_editing import open_document
        doc = fixture(self.root, empty_events=True)
        editor = doc.graph_editor()
        target = editor.add_node(BHVTNode(id_hash=10, name='next'), 0)
        editor.connect_state(0, target, condition=0, events=[0])
        doc.bhvt.nodes[0].actions = [Action(0x100, 0)]
        source = self.root / 'graph.motfsm2.43'
        raw = doc.build_validated()
        source.write_bytes(raw)
        common = ['--source', source, '--registry', doc._registry_path, '--fields', '--examples', '--compact']
        for op, selectors, field, value, block in (
            ('action-edit', ['--node', 'root', '--position', '0'], 'Frame', 6.5, 'actions'),
            ('condition-edit', ['--node', 'root', '--state', '0'], 'v0_ID', 100, 'conditions'),
            ('event-edit', ['--node', 'next', '--incoming'], 'Enabled', False, 'transition_events'),
        ):
            with self.subTest(op):
                item = self.cli('schema', 'fsm', op, *common, *selectors, '--field-path', field)['commands']['fsm ' + op]
                self.assertTrue(item['fields'][field]['editable'])
                self.assertEqual(item['field_context']['targets'][0]['block'], block)
                argv = item['examples'][0]
                dest = self.root / f'{op}.motfsm2.43'
                argv[argv.index('-o') + 1] = dest
                argv[argv.index('--set') + 1] = f'{field}={value}'
                self.assertTrue(self.cli(*argv)['changed'])
                self.assertFalse(dest.exists())
                argv.remove('--dry-run')
                self.cli(*argv)
                read = open_document(dest, doc._registry_path)
                saved = read.rsz_blocks.get_block(block).get_object(0)
                self.assertEqual(next(f.value for f in saved.fields if f.name == field), value)
        info = self.cli('schema', 'fsm', 'action-edit', *common, '--node', 'root')['commands']['fsm action-edit']
        self.assertFalse(info['fields']['v1_ID']['editable'])
        self.assertEqual(info['fields']['Child']['expected_type'], 'Fixture.Child')
        for bad in ('Child=1', 'Child=99', 'v1_ID=999'):
            cmd = info['examples'][0].copy()
            cmd[cmd.index('--set') + 1] = bad
            self.cli(*cmd, error=True)
        self.assertEqual(source.read_bytes(), raw)
        editor.connect_state(0, target, condition=0, events=[0])
        source.write_bytes(doc.build_validated())
        for op in ('event-edit', 'condition-edit'):
            info = self.cli('schema', 'fsm', op, *common, '--node', 'root', '--state', '0')['commands']['fsm ' + op]
            self.assertTrue(info['field_context']['shared'])
            self.assertFalse(info['examples'])

    def test_uvar_and_rsz_inspection_with_actual_bounds(self):
        from file_handlers.uvar.uvar_file import UVarFile
        from file_handlers.uvar.uvar_types import TypeKind
        from test_motfsm_native_writer import fixture
        data = UVarFile()
        data.add_variable('First', TypeKind.Uint8, 100)
        data.add_variable('Second', TypeKind.Int16, -2)
        src = self.root / 'test.uvar.3'
        src.write_bytes(data.write())
        self.assertEqual(self.cli('inspect', src, '--compact')['format'], 'uvar')
        args = ['schema', 'uvar', 'set', '--fields', '--source', src, '--field-path']
        result = self.cli(*args, 'variables', '--limit', 1, '--json')['commands']['uvar set']['fields']
        self.assertEqual(result['next_offset'], 1)
        self.assertEqual(set(result['children']), {'/variables/0'})
        result = self.cli(*args, 'variables/1/value', '--examples', '--compact')['commands']['uvar set']
        self.assertEqual(result['fields']['minimum'], -32768)
        self.assertEqual(result['fields']['maximum'], 32767)
        self.assertFalse(self.cli(*result['examples'][0])['changed'])
        self.cli(*args, 'variables/2', '--compact', error=True)
        fsm = fixture(self.root)
        block = fsm.rsz_blocks.get_block('actions').file
        bare = self.root / 'sample.wcc.2'
        bare.write_bytes(block.build_validated())
        self.assertEqual(self.cli('inspect', bare, '--compact')['format'], 'wcc')
        cfg = self.cli('schema', 'rsz', 'set', '--fields', '--source', bare, '--registry', fsm._registry_path,
                       '--instance', '2', '--field-path', 'Value', '--examples', '--compact')['commands']['rsz set']
        self.assertEqual(cfg['fields']['Value']['maximum'], (1 << 32) - 1)
        self.assertEqual(cfg['fields']['Value']['value'], 77)
        self.assertTrue(self.cli(*cfg['examples'][0])['dry_run'])

    def test_native_rsz_edges_targets_and_struct_relocation(self):
        from test_motfsm_native_writer import fixture
        from file_handlers.rsz.rsz_data_types import StructData, ObjectData, ArrayData
        from file_handlers.rsz.utils.rsz_field_utils import iter_field_reference_entries, update_references_with_mapping
        doc = fixture(self.root, userdata=True)
        src = self.root / 'sample.rsz'
        src.write_bytes(doc.rsz_blocks.get_block('actions').file.build_validated())
        base = ['--registry', doc._registry_path, '--compact']
        row = self.cli('rsz', 'types', *base, '--class', 'Fixture.Action')['results'][0]
        self.assertIn('Child', {f['name'] for f in row['fields']})
        out = self.cli('rsz', 'graph', src, *base, '--instance', '1', '--direction', 'out', '--limit', '1')
        self.assertEqual(out['object_slots'], [0])
        self.assertEqual(out['total'], 2)
        self.assertEqual(out['next_offset'], 1)
        incoming = self.cli('rsz', 'graph', src, *base, '--instance', '2', '--direction', 'in')
        self.assertEqual(incoming['results'][0]['path'], 'Child')
        for path, expected in [('Child', 2), ('External', 3)]:
            found = self.cli('rsz', 'targets', src, *base, '--instance', '1', '--path', path)
            self.assertEqual([r['instance'] for r in found['results']], [expected])
        self.cli('rsz', 'targets', src, *base, '--instance', '1', '--path', 'Frame', error=True)
        self.cli('rsz', 'targets', src, *base, '--instance', '1', '--path', 'External', '--donor', src, error=True)
        rows = {'Rows': StructData([{'Item': ObjectData(2), 'Items': ArrayData([ObjectData(4)], ObjectData)}])}
        update_references_with_mapping(rows, {2: 3, 4: 5})
        self.assertEqual([(k, ref.value, i) for k, ref, i in iter_field_reference_entries(rows)],
                         [('Rows/0/Item', 3, None), ('Rows/0/Items', 5, 0)])

    def test_inspect_routes_supported_inputs_without_promising_version_support(self):
        from file_handlers.efx.editing import empty_file
        src = self.root / 'sample.efx.2818730'
        src.write_bytes(empty_file(2818730, 1).build_validated())
        info = self.cli('inspect', src, '--compact')
        self.assertNotIn('convert-sunbreak', info['operations']['efx']['write'])
        self.assertEqual(self.cli(*info['query'])['version'], 2818730)
        self.assertTrue(self.cli('efx', 'insert', src, '--path', 'entries', '--value', '{"name":"Layer"}',
                                 '-o', self.root / 'edited.efx.2818730', '--dry-run', '--compact')['changed'])
        src.write_bytes(b'EFX\0' + struct.pack('<I', 711800) + bytes(64))
        self.assertEqual(self.cli('inspect', src, '--json')['operations'], {'efx': {'read': ['query']}})
        src.write_bytes(b'unknown-format')
        self.cli('inspect', src, '--compact', error=True)
        src.write_bytes(struct.pack('<I4s', 1296, b'mlst') + bytes(128))
        report = self.cli('inspect', src, '--compact')
        self.assertEqual(report['format'], 'motlist')
        self.assertNotIn('write', report['operations']['motion'])
        self.assertNotIn('write', report['operations']['clip'])

    def test_native_effect_layout_and_channel_discovery(self):
        from file_handlers.efx.editing import EfxEditor
        from file_handlers.efx.efx_file import EfxFile
        from tests.test_efx import golden
        from tests.test_efx_graph import simple_values
        editor = EfxEditor(EfxFile.from_bytes(golden(), version=2818730))

        def insert(name, fields):
            return editor.apply(dict(op='insert', path='entries/0/attributes', value=dict(type=name, fields=fields)))

        insert('Transform3DClip', dict(clipBits=[0], unkn1=0, clipData=dict(
            loopType=2, clipDuration=0., clips=[], frames=[], interpolationData=[])))
        insert('Transform3DExpression', simple_values('Transform3DExpression'))
        attrs = editor.document.entries[0].attributes
        paths = {a.name: f'entries/0/attributes/{i}' for i, a in enumerate(attrs)}
        curve, expr = paths['Transform3DClip'], paths['Transform3DExpression']
        editor.apply(dict(op='curve-set', path=curve, channel=3, value=dict(value_type=5, keys=[
            dict(time=1, value=1.25, interpolation=2), dict(time=2, value=2.5, interpolation=2)])))
        editor.apply(dict(op='expression-set', path=expr, channel=1, value={'formula': 'sin(1)'}))
        src = self.root / 'sample.efx.2818730'
        src.write_bytes(editor.document.build_validated())
        fields = self.cli('efx', 'types', src, '--attribute', 'Transform3D', '--compact')['fields']
        self.assertEqual(fields['LocalPosition']['components'], 3)
        self.assertIn('RotationOrder_XYZ', fields['RotationOrder']['enum'])
        self.assertGreater(self.cli('efx', 'types', src, '--find', 'localposition', '--compact')['total'], 0)
        self.assertEqual(self.cli('efx', 'channels', src, '--path', curve, '--channel', '3', '--limit', '1',
                                  '--compact')['next_offset'], 1)
        args = ['schema', 'efx', 'curve-set', '--fields', '--source', src, '--field-path', curve,
                '--channel', '3', '--offset', '1', '--compact']
        selected = self.cli(*args)['commands']['efx curve-set']['fields']['selected']
        self.assertEqual(selected['keys'][0]['value'], 2.5)
        self.assertIn('sin', self.cli('efx', 'channels', src, '--path', expr,
                                     '--channel', 1, '--compact')['selected']['formula'])
        self.cli('efx', 'channels', src, '--path', expr, '--channel', 2, '--compact', error=True)
        locked = self.cli('schema', 'efx', 'set', '--fields', '--source', src,
                          '--field-path', curve + '/fields/clipBits/0', '--compact')
        self.assertFalse(locked['commands']['efx set']['fields']['editable'])
        path = paths['Transform3D'] + '/fields/RotationOrder'
        out = self.root / 'out.efx.2818730'
        self.cli('efx', 'set', src, '--path', path, '--value', '"RotationOrder_YZX"', '-o', out, '--compact')
        inspected = self.cli('schema', 'efx', 'set', '--fields', '--source', out, '--field-path', path, '--compact')
        self.assertEqual(inspected['commands']['efx set']['fields']['value'], 1)

    def test_packaged_media_lookup_and_extraction(self):
        src = self.root / 'sample.pck'
        raw = b'example'
        src.write_bytes(struct.pack('<4s5I6I', b'AKPK', 40, 1, 0, 0, 24, 1, 7, 1, len(raw), 48, 2) + raw)
        info = self.cli('inspect', src, '--json')
        self.assertEqual(info['format'], 'pck')
        result = self.cli(*info['query'])
        self.assertEqual(result['entries'][0]['language_id'], 2)
        dest = self.root / 'media.wem'
        args = ['pck', 'extract', src, '--id', '7', '--table', 'sounds', '-o', dest, '--compact']
        self.cli(*args, '--language', 3, error=True)
        self.assertFalse(dest.exists())
        self.cli(*args, '--language', 2)
        self.assertEqual(dest.read_bytes(), raw)

    def test_audio_prepare_dry_run_cleans_intermediate_files(self):
        dest = self.root / 'result'
        stages = []

        def stage(ir, bank, template, folder, namespace):
            stages.append(folder)
            (folder / 'jobs.json').write_text('[]')
            return {'name': namespace}

        with patch('tools.cli.formats.audio.prepare_music_import_ir_job', side_effect=stage), \
                patch('tools.cli.formats.audio.import_batch', return_value={'status': 'built'}) as build:
            result = self.cli('audio', 'prepare-music', '--source-bank', 'bank', '--import-ir', 'ir',
                              '--template', 'template', '--namespace', 'sample', '-o', dest, '--dry-run', '--compact')
            build.assert_called_once_with([{'name': 'sample'}], dest, dry_run=True)
        self.assertTrue(result['dry_run'])
        self.assertFalse(dest.exists())
        self.assertFalse(stages[0].exists())
