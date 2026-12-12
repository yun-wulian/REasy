"""Generated MOTLIST with two slots sharing an embedded animation and CLIP."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from tools.cli.main import main
from file_handlers.motion.mhr.codec import MHR_MOTION_FORMAT_CODEC as CODEC
from file_handlers.motion.mhr.validation import slot_value


def fixture528():
    from file_handlers.motion.mhr.generate import build_motion
    from file_handlers.motion.mot_clip.edit_v43 import ClipGraph
    from test_clip_graph_v43 import fixture, parse
    from test_mhr_bake import motion
    m = motion(1., 2.)
    payload = bytearray(build_motion(m, translation_w=[1.], joint_unknown=[0]))
    table = len(payload)
    wrapper = table + 16
    start = wrapper + 64
    clip = fixture()
    graph = ClipGraph(clip, parse(clip))
    encoded = graph.build(origin_offset=start, pointer_base=0)
    payload.extend(bytes(80) + encoded + bytes(32))
    struct.pack_into('<Q', payload, table, wrapper)
    struct.pack_into('<QQQIIII', payload, wrapper, 0, start, start + len(encoded), 0, 1, 0, 1)
    struct.pack_into('<Q', payload, 48, table)
    struct.pack_into('<I', payload, 12, len(payload))
    payload[116] = 1
    rows = 80 + len(payload)
    data = bytearray(80) + payload + bytes(144) + 'Sample\0'.encode('utf-16le')
    struct.pack_into('<I4s5QI', data, 0, 528, b'mlst', 0, 64, rows, rows + 144, 0, 2)
    struct.pack_into('<QQ', data, 64, 80, 80)
    for i in range(2):
        struct.pack_into('<H', data, rows + 72*i + 8, i + 1)
        data[rows + 72*i + 20] = 1
    return bytes(data)


class KeyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / 'shared.motlist.528'
        self.out = Path(tmp.name) / 'result.motlist.528'
        self.src.write_bytes(fixture528())

    def cli(self, *args, error=False):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as diag:
            code = main([*map(str, args), '--compact'])
        self.assertEqual(code, 2 if error else 0, out.getvalue() + diag.getvalue())
        return json.loads(out.getvalue())

    def check(self):
        original, current = [CODEC.parse(p.read_bytes()) for p in (self.src, self.out)]
        self.assertEqual(slot_value(original, 1), slot_value(current, 1))
        self.assertEqual(CODEC.write(current), self.out.read_bytes())
        self.assertEqual(self.src.read_bytes(), fixture528())
        return current.slots[0].payload.value

    def test_track_keys_and_schema(self):
        args = ['--motion', 1, '--node-index', 0, '--channel', 'translation']
        self.assertEqual(self.cli('motion', 'tracks', self.src, *args)['total'], 2)
        schema = self.cli('schema', 'motion', 'track-edit', '--fields', '--examples', '--source', self.src, *args)
        self.assertTrue(self.cli(*schema['commands']['motion track-edit']['examples'][0])['dry_run'])
        base = ['motion', 'track-edit', self.src, *args, '-o', self.out]
        for bad in ('{"frame":11}', '{"value":[0,1]}', '{"frame":-1}', '{"frame":1.5}'):
            self.cli(*base, '--key-index', 0, '--value', bad, error=True)
        self.assertFalse(self.out.exists())
        self.cli(*base, '--operation', 'insert', '--key-index', 1, '--value', '{"frame":0,"value":[2,3,4]}')
        track = self.check().animation_nodes[0].translation
        self.assertEqual(track.frames, [0, 0, 10])
        self.assertEqual(track.values[1], (2., 3., 4.))
        self.cli(*base, '--operation', 'delete', '--key-index', 0)
        self.assertEqual(self.check().animation_nodes[0].translation.frames, [10])
        self.cli(*base, '--operation', 'replace', '--value', '[{"frame":7,"value":[4,1,2]}]')
        self.assertEqual(self.check().animation_nodes[0].translation.frames, [7])

    def test_clip_key_and_sequence_edits(self):
        common = ['--motion', 1, '--sequence', 0]
        schema = self.cli('schema', 'clip', 'key-edit', '--source', self.src, '--fields', *common,
                          '--property-index', 0, '--key-index', 0)
        self.assertEqual(schema['commands']['clip key-edit']['fields']['selected']['value'], 'a')
        for selector in (['--terminal'], ['--key-index', 0]):
            item = self.cli('schema', 'clip', 'key-edit', '--source', self.src, '--fields', '--examples',
                            *common, '--property-index', 0, *selector)['commands']['clip key-edit']
            self.assertTrue(self.cli(*item['examples'][0])['dry_run'])
        self.assertFalse(self.out.exists())
        key = ['clip', 'key-edit', self.src, *common, '--property-index', 0, '-o', self.out]
        self.cli(*key, '--key-index', 0, '--value', '{"frame":9}', error=True)
        self.cli(*key, '--key-index', 0, '--value', '{"frame":3,"value":"longer","curve":[1,2,3,7]}')
        prop = self.check().sequences[0].clip.root.children[0].properties[0]
        self.assertEqual(prop.keys[0].frame, 3)
        self.assertEqual(prop.keys[0].value, 'longer')
        self.assertEqual(tuple(prop.keys[0].curve.values), (1., 2., 3., 7.))
        self.assertEqual(tuple(prop.last_key.curve.values), (1., 2., 3., 4.))
        self.cli(*key, '--terminal', '--value', '{"value":"end"}')
        self.assertEqual(self.check().sequences[0].clip.root.children[0].properties[0].last_key.value, 'end')
        self.cli('clip', 'sequence-edit', self.src, *common, '-o', self.out, '--value',
                 '{"category":"VFX","total_frame":45,"tracks":{"0":{"filter_page2":8}}}')
        seq = self.check().sequences[0]
        self.assertEqual(seq.clip.total_frame, 45.)
        self.assertEqual(seq.category.name, 'VFX')
        self.assertEqual(seq.tracks[0].filter_page2, 8)
