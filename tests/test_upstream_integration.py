"""Shared paths used by both the game-specific tools and the general editor."""
from pathlib import Path
import struct
import tempfile
import unittest

from file_handlers.factory import get_handler_for_data
from file_handlers.pak.pakfile import PakFile, read_entry, stream_reads
from file_handlers.pak.writer import pak_compressions, write_pak
from ui.project_manager.rsz_jsons import builtin_rsz_json_presets


class EditorDispatchTests(unittest.TestCase):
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
