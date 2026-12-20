import struct
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from file_handlers.sound import bnk_parser as bnk
from file_handlers.sound.one_shots import OneShot, add_one_shots
from file_handlers.sound.wwise_v132 import new_structured_object
from file_handlers.wel.wel_file import WELEventEntry, WELFile
from tests.test_wwise_playback_graph import bank


def _fixture():
    bank_id = bnk.wwise_id_from_name('sample')
    wel = WELFile()
    path = '@Sound/Wwise/sample.bnk'
    wel.bank_path_raw[: len(path)] = list(map(ord, path))
    wel.events = [WELEventEntry(mTriggerId=100, mEventId=90, mTracking=1)]
    fmt = struct.pack('<HHIIHH8xI', 0xFFFF, 1, 48000, 0, 1, 0, 480)
    body = b'WAVEfmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', 2) + b'xx'
    wem = b'RIFF' + struct.pack('<I', len(body)) + body
    nodes = [
        (
            2,
            50,
            {
                'Node/Parent': 60,
                'Source/Codec / source plug-in': 0x40001,
                'Source/Source ID': 40,
                'Source/In-memory media bytes': len(wem),
            },
        ),
        (
            5,
            60,
            {
                'Node/Parent': 70,
                'Children/Child count': 1,
                'Children/Child 1': 50,
                'Playlist behavior/Loop count': 1,
                'Playlist/Item count': 1,
                'Playlist/1/Object': 50,
                'Playlist/1/Weight': 50000,
            },
        ),
        (7, 70, {'Children/Child count': 1, 'Children/Child 1': 60}),
        (3, 80, {'Action type': 0x0403, 'Target': 60, 'Required bank': bank_id}),
        (4, 90, {'Actions/Action count': 1, 'Actions/Action 1': 80}),
    ]
    logic = bytearray(
        bank([(kind, new_structured_object(kind, oid, 140, fields)) for kind, oid, fields in nodes])
    )
    struct.pack_into('<I', logic, 12, bank_id)
    media = bytearray(bank([])[:32])
    struct.pack_into('<I', media, 12, bnk.wwise_id_from_name('sample_media'))
    media = bnk.rewrite_soundbank(bytes(media), {40: wem}, added_source_ids={40})
    return (wel.write(), bytes(logic), media), OneShot(10, 11, 12, 13, 14, 15, wem[:-2] + b'yy')


class OneShotTests(unittest.TestCase):
    def setUp(self):
        self.inputs, self.cue = _fixture()

    def test_before_first_and_after_last_keep_original_routing_and_samples(self):
        other = OneShot(110, 111, 112, 113, 114, 115, self.cue.wem[:-2] + b'zz')
        # The fixture exercises native HIRC, WEL and embedded-media serialization, without a Vorbis encoder.
        pcm = SimpleNamespace(rate=48000, samples=SimpleNamespace(shape=(480, 1), size=480))
        with patch('file_handlers.sound.one_shots.decode_wem', return_value=pcm):
            w, b, m = add_one_shots(*self.inputs, template_trigger=100, cues=[other, self.cue])
        wel = WELFile()
        self.assertTrue(wel.read(w))
        self.assertEqual(
            [(e.mTriggerId, e.mEventId, e.mTracking) for e in wel.events],
            [(10, 11, 1), (100, 90, 1), (110, 111, 1)],
        )
        bank = bnk.parse_bnk(b)
        self.assertEqual(
            [o.object_id for o in bank.objects], [14, 13, 50, 60, 114, 113, 70, 12, 11, 80, 90, 112, 111]
        )
        self.assertEqual([e.source_ids for e in bank.events], [(15,), (40,), (115,)])
        self.assertEqual(next(o.child_ids for o in bank.objects if o.object_id == 70), (13, 60, 113))
        payloads = {t.source_id: bnk.extract_embedded_wem(m, t)[-2:] for t in bnk.parse_bnk(m).tracks}
        self.assertEqual(payloads, {15: b'yy', 40: b'xx', 115: b'zz'})

    def test_reject_id_collisions_and_truncated_wem(self):
        for change in [
            dict(trigger=100),
            dict(event=90),
            dict(group=15),
            dict(source=40),
            dict(sound=1 << 32),
            dict(wem=self.cue.wem[:-2]),
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'ID|WEM'):
                add_one_shots(*self.inputs, template_trigger=100, cues=[replace(self.cue, **change)])

    def test_mismatched_media_or_missing_trigger(self):
        w, b, m = self.inputs
        altered = bnk.rewrite_soundbank(m, {40: self.cue.wem + bytes(4)})
        with self.assertRaisesRegex(ValueError, 'embedded Vorbis media'):
            add_one_shots(w, b, altered, template_trigger=100, cues=[self.cue])
        with self.assertRaisesRegex(ValueError, 'Bank IDs'):
            add_one_shots(w, b, m[:12] + bytes(4) + m[16:], template_trigger=100, cues=[self.cue])
        with self.assertRaisesRegex(ValueError, 'Template trigger'):
            add_one_shots(w, b, m, template_trigger=101, cues=[self.cue])
