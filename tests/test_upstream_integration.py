"""Shared paths used by both the game-specific tools and the general editor."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

from file_handlers.factory import get_handler_for_data
from file_handlers.pak.pakfile import PakFile, read_entry, stream_reads
from file_handlers.pak.writer import pak_compressions, write_pak
from ui.project_manager.rsz_jsons import builtin_rsz_json_presets


class EditorDispatchTests(unittest.TestCase):
    def test_blender_45_for_actions_only(self):
        from unittest.mock import patch
        from file_handlers.mesh import blender_ui
        with patch.object(blender_ui, 'find_blender', return_value=Path('blender.exe')), \
                patch.object(blender_ui, 'blender_version', return_value=(4, 5)), \
                patch.object(blender_ui, 'remember_setting'), patch.object(blender_ui.QMessageBox, 'warning') as warning:
            self.assertEqual(blender_ui.require_blender(None, None, motion_only=True), Path('blender.exe'))
            self.assertIsNone(blender_ui.require_blender(None, None))
            warning.assert_called_once()

    @unittest.skipUnless(os.getenv('REASY_BLENDER') and os.getenv('REASY_MHR_PLAYER_MOT'), 'Blender and Rise motions required')
    def test_rise_action_blender_round_trip(self):
        from file_handlers.motion.blender import export_blend, read_actions, action_tracks
        from file_handlers.motion.document import MotionDocument
        from file_handlers.motion.edits import replace_tracks
        from file_handlers.motion.pose import Rig
        from utils.hash_util import murmur3_hash_utf16le
        source = Path(os.environ['REASY_MHR_PLAYER_MOT'], 'plw_gunlance_100.motlist.528').read_bytes()
        doc = MotionDocument.read(source, game='MHRise')
        skeletons = [m.skeleton for m in doc.motions() if m.skeleton]
        rig = Rig.of_skeleton(*skeletons)
        motion = next(m for m in doc.motions() if m.name == 'plw_GunLance_100_002')
        blender = os.environ['REASY_BLENDER']
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'motion.blend')
            export_blend(blender, rig, [motion], path, 'test')
            manifest, arrays = read_actions(blender, path)
        action = manifest['actions'][0]
        armature = manifest['armatures'][action['armature']]
        pairs = [(name, name) for name in armature['names'] if name in rig.names]
        tracks, end = action_tracks(manifest, arrays, 0, rig, motion, pairs, False, False)
        self.assertEqual(len(tracks), len(motion.channels))
        self.assertEqual(end, motion.end_frame)
        ids = {murmur3_hash_utf16le(joint.name): joint.joint_id for skeleton in reversed(skeletons)
               for joint in skeleton.joints}
        replace_tracks(doc, motion, tracks, end, ids, 'Import')
        edited = doc.write()
        self.assertEqual(MotionDocument.read(edited, game='MHRise').write(), edited)
        doc.undo_stack.undo()
        self.assertEqual(doc.write(), source)

    def test_visual_default_and_dedicated_preference(self):
        from settings import normalize_settings
        from file_handlers.factory import hunter_editor_pair
        settings = normalize_settings({'game_version': 'MHRise', 'rcol_json_path': 'rszmhrise.json'})
        for version, magic in [(528, b'mlst'), (992, b'mlst'), (43, b'mfs2')]:
            data = struct.pack('<I4s56x', version, magic)
            visual, dedicated = hunter_editor_pair(data, settings)
            self.assertIsInstance(get_handler_for_data(data, settings=settings), visual)
            self.assertIsInstance(get_handler_for_data(data, settings={
                **settings, 'hunter_motion_editor': True}), dedicated)
        self.assertIsNone(hunter_editor_pair(data, {'game_version': 'MHRise'}))
        self.assertIsNone(hunter_editor_pair(data, {'rcol_json_path': 'rszmhwilds.json'}))

    def test_rise_camera_intervals_follow_keys_and_preserve_manual_ranges(self):
        from file_handlers.clip.document import ClipDocument
        from file_handlers.clip.edits import set_fields
        from file_handlers.clip.model import Key, Node, Property, ResourceKind, Timeline, TrackInterval
        for stored, expected in [(1., 5.), (2., 2.)]:
            key = Key(1., False)
            track = Node('snow.camera.PlayerMotionCameraTrack_CameraVibration',
                         properties=[Property('_Enable', keys=[key])])
            interval = TrackInterval(track, [(stored, 1)])
            timeline = Timeline(43, ResourceKind.MOT_CLIP, root_order=[Node(children=[track])],
                                intervals=[[interval]])
            doc = ClipDocument(timeline, game='MHRise')
            set_fields(doc, key, 'Move key', frame=5.)
            self.assertEqual(interval.ranges, [(expected, 1)])
            doc.undo_stack.undo()
            self.assertEqual(interval.ranges, [(stored, 1)])

    def test_motion_choice_does_not_override_exclusive_layouts(self):
        from file_handlers.motion.motion_handler import MotionHandler
        from file_handlers.motion.motlist_handler import MotListHandler

        for version, default, alternate in (
            (528, MotListHandler, MotionHandler),
            (992, MotListHandler, MotionHandler),
            (1296, MotListHandler, MotListHandler),
            (524, MotionHandler, MotionHandler),
            (7777, MotListHandler, MotListHandler),
        ):
            with self.subTest(version=version):
                header = struct.pack('<I4s', version, b'mlst')
                self.assertIsInstance(get_handler_for_data(header), default)
                self.assertIsInstance(get_handler_for_data(
                    header, settings={'hunter_motion_editor': False}), alternate)

    def test_shared_fsm_tag_uses_game_context(self):
        from file_handlers.motfsm.motfsm_handler import MotfsmHandler
        from file_handlers.bhvt.bhvt_handler import BhvtHandler
        data = struct.pack('<I4s56x', 43, b'mfs2')
        for game, handler in [('MHRise', MotfsmHandler), ('MHWilds', BhvtHandler), ('RE4', BhvtHandler)]:
            self.assertIsInstance(get_handler_for_data(data, settings={'game_version': game}), handler)
        self.assertIsInstance(get_handler_for_data(data, settings={
            'game_version': 'RE4', 'rcol_json_path': 'rszmhrise.json'}), MotfsmHandler)

    def test_effect_version_dispatch(self):
        from file_handlers.efx.effect_handler import EfxHandler as GeneralHandler
        from file_handlers.efx.efx_handler import EfxHandler
        for tag, handler in [(2818730, EfxHandler), (6227468, EfxHandler), (5571972, GeneralHandler)]:
            self.assertIsInstance(get_handler_for_data(b'efxr', f'hit.efx.{tag}'), handler)

    def test_beta_and_retail_registries_stay_distinct(self):
        presets = {label: (game, path) for label, game, path in builtin_rsz_json_presets()}
        for label, name in [('MHWilds', 'rszmhwilds.json'), ('MHWilds OBT', 'rszmhwilds_obt.json'),
                            ('MHWA', 'rszmhwa.json')]:
            path = presets[label][1]
            self.assertEqual(path.name, name)
            with path.open('rb') as stream:
                self.assertTrue(stream.read(64).lstrip().startswith(b'{'), f'Not a JSON registry: {name}')


class NativePakTests(unittest.TestCase):
    def test_compressed_export_and_filtered_readback(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, 'resource.bin')
            source.write_bytes(bytes(range(256)) * 256)
            archive = Path(folder, 'test.pak')
            name = 'natives/stm/test/resource.bin'
            from file_handlers.pak.utils import filepath_hash
            for compression in pak_compressions('MHRise'):
                with self.subTest(compression=compression):
                    write_pak([(name, source), ('natives/stm/extra.bin', source)], archive, compression)
                    pak = PakFile()
                    with archive.open('rb') as stream:
                        pak.read_contents(stream, expected_paths={filepath_hash(name): name})
                        self.assertEqual([entry.path for entry in pak.entries], [name])
                        self.assertEqual(read_entry(pak.entries[0], stream_reads(stream)), source.read_bytes())


if __name__ == '__main__':
    unittest.main()
