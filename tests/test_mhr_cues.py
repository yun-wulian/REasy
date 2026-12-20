import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from tools.cli.main import main

from file_handlers.clip.model import Key, Node, Property, Timeline, ResourceKind
from file_handlers.motion.model import Motion, MotionList, MotionListEntry, Sequence, SequenceTrack
from file_handlers.motion.encode import write_motlist
from file_handlers.motion.decode import read_motlist
from file_handlers.motion.mhr.cues import add_cues, list_cues


def sample():
    def point(name, kind, value):
        return Property(name, kind, 2.0, 2.0, keys=[Key(frame=2.0, value=value, interpolation=3)])

    def position(name):
        return Property(name, 22, 2.0, 2.0, children=[point(axis, 10, 0.3) for axis in 'xyz'])

    def seq(category, *nodes):
        clip = Timeline(
            43,
            ResourceKind.MOT_CLIP,
            intervals=[[]],
            total_frame=2.0,
            root_order=[Node('Root', children=list(nodes))],
        )
        return Sequence(category, clip, [SequenceTrack() for _ in nodes])

    def motion(name, multi):
        effect = point('EffectId', 13, '7-4')
        if multi:
            effect.keys = [
                Key(frame=float(f), value='7-4', interpolation=i)
                for f, i in ((2, 1), (5, 3), (15, 1), (17, 3))
            ]
            effect.end_frame = 17.0
        visual = Node(
            'via.effect.script.VFXRangeTrack', properties=[effect, position('Offset'), position('Scale')]
        )
        audio = Node('snow.wwise.SoundTriggerTracks', properties=[point('_TriggerId', 7, 88)])
        cull = Node('snow.wwise.SoundCullingTriggerTracks')
        return Motion(
            495, name, end_frame=22.0, raw_end_frame=22.0, sequences=[seq(1, audio, cull), seq(2, visual)]
        )

    doc = MotionList(
        528, 'test', [MotionListEntry(4, motion('one', False)), MotionListEntry(7, motion('two', True))]
    )
    return write_motlist(doc)


class MotionCues(unittest.TestCase):
    def setUp(self):
        self.raw = sample()

    def test_openings_restart_at_each_hit_and_append_before_culling(self):
        before = list_cues(self.raw, motion_ids=[7], effect='7-4')
        self.assertEqual([r['frame'] for r in before], [2, 15])
        output, rows = add_cues(
            self.raw,
            [
                dict(
                    motion=7,
                    anchor='7-4',
                    occurrence=0,
                    shift=-3,
                    trigger=99,
                    effect='7-4',
                    offset=[-1, 2, 3],
                ),
                dict(
                    motion=7,
                    anchor='7-4',
                    occurrence=1,
                    shift=-2,
                    trigger=100,
                    effect='7-333',
                    scale=[1, 1, 1],
                ),
            ],
            template_motion=4,
            vfx_track=0,
            sound_track=0,
        )
        self.assertEqual([r['frame'] for r in rows], [0, 13])
        emitted = list_cues(output, motion_ids=[7])
        self.assertEqual(
            [(r['frame'], r['trigger']) for r in emitted if 'trigger' in r], [(2, 88), (0, 99), (13, 100)]
        )
        self.assertEqual(emitted[-2]['offset'], [-1, 2, 3])
        self.assertEqual(emitted[-1], dict(motion=7, track=2, frame=13, effect='7-333', offset=[0.3] * 3))
        sound, fx = read_motlist(output).entries[1].item.sequences
        self.assertTrue(sound.clip.root_order[0].children[-1].name.endswith('SoundCullingTriggerTracks'))
        self.assertEqual(fx.clip.total_frame, 13)
        self.assertEqual(list_cues(output, motion_ids=[4]), list_cues(self.raw, motion_ids=[4]))

    def test_invalid_timing_and_ambiguous_templates(self):
        for row in [
            dict(anchor='7-4'),
            dict(anchor='absent'),
            dict(frame=-1),
            dict(frame=23),
            dict(frame=float('nan')),
            dict(frame=2, offset=[1]),
            dict(frame=1, shift=2),
            dict(frame=2, trigger=2**32),
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                add_cues(self.raw, [dict(motion=7, effect='7-5', **row)], template_motion=4, vfx_track=0)
        with self.assertRaisesRegex(ValueError, 'point event'):
            add_cues(self.raw, [dict(motion=4, frame=5, effect='1-1')], template_motion=7, vfx_track=0)

    def test_sound_only_cli(self):
        with TemporaryDirectory() as folder:
            src, out, plan = (Path(folder) / n for n in ('s.motlist.528', 'out.motlist.528', 'cues.json'))
            src.write_bytes(self.raw)
            plan.write_text('[{"motion":7,"frame":7.5,"trigger":72}]')
            args = [
                'clip',
                'add-cues',
                str(src),
                '-o',
                str(out),
                '--template-motion',
                '4',
                '--sound-track',
                '0',
                '--cues',
                str(plan),
                '--json',
            ]
            with redirect_stdout(StringIO()) as reply:
                self.assertEqual(main(args + ['--dry-run']), 0)
            self.assertFalse(out.exists())
            self.assertTrue(json.loads(reply.getvalue())['changed'])
            with redirect_stdout(StringIO()):
                self.assertEqual(main(args), 0)
            self.assertIn(dict(frame=7.5, trigger=72, motion=7, track=1), list_cues(out.read_bytes()))
            self.assertEqual(src.read_bytes(), self.raw)
