"""Check interoperability between the CLI, the visual editor and game codecs."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

from tools.cli.main import main


class VisualWorkflows(unittest.TestCase):
    def command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main([*map(str, args), '--json'])
        self.assertEqual(status, 0, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue())

    def test_msg_transfer_preserves_other_languages_and_name(self):
        from file_handlers.msg.text_transfer import MsgHandler, read_msg, compare_text

        def build(codes, contents, name):
            doc = MsgHandler()
            doc.header = {'version': 17}
            doc.is_encrypted = doc._is_encrypted(17)
            doc.raw_data = (17).to_bytes(4, 'little') + b'GMSG' + bytes(64)
            doc.useLanguages = codes
            doc.add_entry('b150500a-ca75-49df-ab82-fd958c457784', name, contents)
            return doc.rebuild()

        with tempfile.TemporaryDirectory() as folder:
            source, donor, output = (Path(folder, f'{name}.msg.17') for name in ('base', 'donor', 'out'))
            original = build([1, 13], ['keep', '旧'], 'base')
            source.write_bytes(original)
            donor.write_bytes(build([13, 1], ['新', 'ignore'], 'donor'))
            args = [source, '--donor', donor, '--language', 'simplified-chinese']
            report = self.command('msg', 'compare', *args)
            self.assertEqual(len(report['changes']), 1)
            self.command('msg', 'copy-text', *args, '-o', output)
            self.assertEqual(source.read_bytes(), original)
            doc = read_msg(output.read_bytes())
            self.assertEqual(doc.entries[0]['content'], ['keep', '新'])
            self.assertEqual(doc.entries[0]['name'], 'base')
            with self.assertRaises(ValueError):
                compare_text(doc, doc, languages=['not-a-language'])
            doc.entries.append(doc.entries[0])
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                compare_text(doc, doc)

    def test_efx_sample_cli_matches_preview(self):
        from tests.test_efx_sequence import donor
        from file_handlers.efx.preview import ParticlePreview
        doc = donor()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'preview.efx.2818730')
            path.write_bytes(doc.write())
            report = self.command('efx', 'sample', path, '--entry', 0, '--frame', 3, '--seed', 4)
            actual = ParticlePreview(doc.entries[0], 4).sample(3)
            self.assertEqual(len(report['particles']), len(actual))
            self.assertEqual(report['particles'][0]['position'], list(actual[0].position))
            self.assertFalse(report['coverage']['shader_fidelity'])

    @unittest.skipUnless(os.getenv('REASY_MHR_FSM_TEST_FILE'), 'Requires the GunLance Rise FSM')
    def test_callback_graph_round_trip(self):
        source = Path(os.environ['REASY_MHR_FSM_TEST_FILE'])
        with tempfile.TemporaryDirectory() as folder:
            target, changed = Path(folder, 'added.motfsm2.43'), Path(folder, 'changed.motfsm2.43')
            args = ['--bank', '0', '--variable', 'Tree_A3AC5DB6_71966264']
            name = 'snow.player.fsm.PlayerFsm2ConditionStick'
            before = self.command('fsm', 'variables', source, *args)['variables'][0]
            self.command('fsm', 'callback-add', source, *args, '--condition', name, '--join', 'or', '-o', target)
            after = self.command('fsm', 'logic-set', target, *args, '--operator', 'and', '-o', changed)['details']
            self.assertEqual(after['operator'], 'and')
            self.assertEqual(after['nodes'][:-2], before['nodes'])
            self.assertEqual(after['nodes'][-2]['callbacks'][0]['class'], name)
            self.assertEqual(len(after['links']), len(before['links']) + 2)

    @unittest.skipUnless(os.getenv('REASY_MHR_FSM_TEST_FILE'), 'Requires the GunLance Rise FSM')
    def test_nested_callback_keeps_root_and_sibling(self):
        source = Path(os.environ['REASY_MHR_FSM_TEST_FILE'])
        with tempfile.TemporaryDirectory() as folder:
            added, changed = Path(folder, 'added.motfsm2.43'), Path(folder, 'changed.motfsm2.43')
            args = ['--bank', '0', '--variable', 'Tree_A3AC5DB6_71966264']
            expr = self.command('fsm', 'callback-add', source, *args, '--condition',
                                'snow.player.fsm.PlayerFsm2ConditionStick', '--join', 'or',
                                '--node', 1, '-o', added)['details']
            self.assertEqual(expr['root'], 0)
            self.assertEqual(expr['nodes'][4]['operator'], 'or')
            self.assertEqual([(r['input'], r['output']) for r in expr['links']],
                             [([0, 0], [4, 0]), ([0, 1], [2, 0]), ([4, 0], [1, 0]), ([4, 1], [3, 0])])
            final = self.command('fsm', 'logic-set', added, *args, '--node', 4,
                                 '--operator', 'and', '-o', changed)['details']
            self.assertEqual(final['nodes'][4]['operator'], 'and')
            self.assertEqual(final['operator'], expr['operator'])
            self.assertEqual(final['links'], expr['links'])
            restored = Path(folder, 'restored.motfsm2.43')
            self.command('fsm', 'callback-remove', changed, *args, '--node', 3, '-o', restored)
            self.assertEqual(restored.read_bytes(), source.read_bytes())

    @unittest.skipUnless(os.getenv('REASY_MHR_FSM_TEST_FILE'), 'Requires the GunLance Rise FSM')
    def test_nested_negation_and_removal_preserve_graph(self):
        from file_handlers.bhvt.graph_edits import negate_branch, remove_condition
        from file_handlers.bhvt.references import callbacks
        from tools.cli.formats.fsm.variables import _document
        from tools.cli.runtime import MHR_REGISTRY
        from types import SimpleNamespace
        source = Path(os.environ['REASY_MHR_FSM_TEST_FILE'])
        data = source.read_bytes()
        args = SimpleNamespace(source=source, registry=MHR_REGISTRY)
        doc = _document(args, data)
        tree = doc.resource.model.tree
        variable = tree.variable.variables[0]
        count = len(callbacks(tree))
        negate_branch(doc, variable, 1)
        self.assertEqual(variable.expression.nodes[3].name, 'NotNode')
        self.assertEqual(variable.expression.relations[0].output_node, 3)
        self.assertEqual(variable.expression.relations[1].output_node, 2)
        with self.assertRaises(ValueError):
            remove_condition(doc, tree, variable, 1)
        self.assertEqual(_document(args, doc.write()).write(), doc.write())
        negate_branch(doc, variable, 3)
        self.assertEqual(doc.write(), data)
        remove_condition(doc, tree, variable, 1)
        self.assertEqual(len(callbacks(tree)), count-1)
        self.assertEqual(variable.expression.root, 0)
        self.assertEqual(variable.expression.nodes[0].node_id, 0)
        remove_condition(doc, tree, variable, 0)
        self.assertIsNone(variable.expression)
        self.assertEqual(len(callbacks(_document(args, doc.write()).resource.model.tree)), count-2)
        doc.undo_stack.undo()
        doc.undo_stack.undo()
        self.assertEqual(doc.write(), data)

    @unittest.skipUnless(os.getenv('REASY_MHR_PLAYER_MOT'), 'Requires a Rise player list')
    def test_local_bake_preserves_other_entries_and_undo(self):
        from file_handlers.motion.editor.rise_tools import prepare_slot, commit_slot
        from file_handlers.motion.document import MotionDocument
        from file_handlers.motion.mhr.codec import MHR_MOTION_FORMAT_CODEC as RISE
        from file_handlers.motion.mhr.bake import MotionSegment
        data = Path(os.environ['REASY_MHR_PLAYER_MOT'], 'plw_longsword_100.motlist.528').read_bytes()
        doc = MotionDocument.read(data, game='MHRise')
        other = doc.root.entries[1]
        entry, rig = prepare_slot(RISE.parse(data), 1, segments=[MotionSegment(1, 0., 6., 1.)])
        commit_slot(doc, entry, rig, 'Bake')
        self.assertIs(doc.root.entries[1], other)
        self.assertEqual(entry.item.end_frame, 6.)
        edited = doc.write()
        self.assertNotEqual(edited, data)
        doc.undo_stack.undo()
        self.assertEqual(doc.write(), data)
        doc.undo_stack.redo()
        self.assertEqual(doc.write(), edited)
