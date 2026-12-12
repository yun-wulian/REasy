import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from file_handlers.rsz.registry_selection import instance_signatures, settings_for_data
from scripts.data.pack_registries import pack_registries
from settings import normalize_settings
from ui.project_manager.rsz_jsons import registry_choices
from utils.rsz_selection import persistent_settings, project_registry, select_registry


def sample(crc):
    header = struct.pack('<6I3Q', 0x005A5352, 16, 0, 2, 0, 0, 48, 64, 64)
    return b'USR\0' + header + struct.pack('<4I', 0, 0, 0xab, crc)


class RegistrySelectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        dumps = self.root / 'resources/data/dumps'
        dumps.mkdir(parents=True)
        for name, crc in [('re4', 1), ('mhrise', 2), ('mhwilds', 3), ('mhwilds_obt', 4), ('mhwa', 4)]:
            record = {'ab': {'crc': str(crc), 'fields': [], 'name': 'Test'}}
            (dumps / f'rsz{name}.json').write_text(json.dumps(record), encoding='utf-8')
        pack_registries(self.root, self.root / 'resources/data/rsz.zip')
        for fixture in (patch('sys._MEIPASS', str(self.root), create=True),
                        patch.dict(os.environ, LOCALAPPDATA=str(self.root)),
                        patch('utils.rsz_bundle._loose', return_value=None)):
            fixture.start()
            self.addCleanup(fixture.stop)

    def test_lazy_archive_and_tab_local_detection(self):
        self.assertEqual(len(registry_choices()), 5)
        cache = self.root / 'REasy/registries'
        self.assertFalse(cache.exists())
        current = normalize_settings()
        self.assertEqual(Path(current['rcol_json_path']).name, 'rszre4.json')
        self.assertEqual(len(list(cache.rglob('*.json'))), 1)
        detected = settings_for_data(sample(2), current)
        self.assertEqual(current['game_version'], 'RE4')
        self.assertEqual(detected['game_version'], 'MHRise')
        self.assertEqual(json.loads(Path(detected['rcol_json_path']).read_bytes())['ab']['crc'], '2')
        self.assertEqual(len(list(cache.rglob('*.json'))), 2)
        self.assertEqual(persistent_settings(detected)['rcol_json_path'], '')
        self.assertEqual(settings_for_data(sample(99), current)['game_version'], 'RE4')
        self.assertFalse(instance_signatures(sample(2)[:-1]))

    def test_ambiguous_match_can_be_cancelled_or_resolved_by_game(self):
        current = normalize_settings()
        self.assertIsNone(settings_for_data(sample(4), current, lambda labels: None))

        def choose(labels):
            self.assertEqual(set(labels), {'MHWA', 'MHWilds OBT'})
            return 'MHWA'

        self.assertEqual(settings_for_data(sample(4), current, choose)['game_version'], 'MHWA')
        select_registry(current, 'MHWilds')
        detected = settings_for_data(sample(4), current, self.fail)
        self.assertEqual(Path(detected['rcol_json_path']).name, 'rszmhwilds_obt.json')
        self.assertEqual(Path(current['rcol_json_path']).name, 'rszmhwilds.json')

    def test_manual_legacy_migration_project_priority_and_restart(self):
        custom = self.root / '手选.json'
        custom.write_text('{}')
        state = normalize_settings({'game_version': 'MHRise', 'rcol_json_path': str(custom)})
        project = self.root / 'project.json'
        project.write_text('{}')
        choice = project_registry(self.root, 'MHRise', 'project.json')
        self.assertEqual(select_registry(state, 'MHRise', choice), str(custom))
        self.assertIs(settings_for_data(sample(1), state), state)
        select_registry(state, 'RE4')
        self.assertTrue(state['rsz_json_auto'])
        restored = normalize_settings(persistent_settings(state))
        self.assertEqual(select_registry(restored, 'MHRise'), str(custom))
        restored['rsz_json_overrides'].clear()
        self.assertEqual(select_registry(restored, 'MHRise', choice), str(project))
        self.assertFalse(restored['rsz_json_auto'])
        self.assertNotIn(str(project), str(persistent_settings(restored)))
        self.assertEqual(Path(select_registry(restored, 'MHRise')).name, 'rszmhrise.json')

    def test_project_config_keeps_relative_path_and_manual_override(self):
        from types import SimpleNamespace
        from ui.project_manager.manager import ProjectManager
        from ui.project_manager.project_config import load_project_config, save_project_config
        project = self.root / 'project.json'
        project.write_text('{}')
        config = {'game': 'MHRise', 'rsz_json_path': project.name}
        save_project_config(self.root, config)
        state = normalize_settings()
        dock = SimpleNamespace(app_win=SimpleNamespace(settings=state))
        sync = ProjectManager.sync_project_rsz_json
        sync(dock, self.root, 'MHRise', prompt_to_change_current=False)
        self.assertEqual(state['rcol_json_path'], str(project))
        self.assertEqual(state['game_version'], 'MHRise')
        state['rsz_json_overrides']['MHRise'] = 'builtin:rszmhrise.json'
        sync(dock, self.root, 'MHRise', prompt_to_change_current=False)
        self.assertEqual(Path(state['rcol_json_path']).name, 'rszmhrise.json')
        self.assertEqual(load_project_config(self.root), config)
        other = self.root / 'other'
        other.mkdir()
        sync(dock, other, 'RE4', prompt_to_change_current=False)
        self.assertTrue(state['rsz_json_auto'])
        self.assertNotIn('rsz_json_path', load_project_config(other))

    def test_dialog_browse_cancel_presets_and_reset(self):
        from PySide6.QtWidgets import QApplication, QFileDialog
        from ui.main_window import REasyEditorApp
        from ui.settings_dialog import SettingsDialog
        app = QApplication.instance() or QApplication([])
        config = normalize_settings({'save_workspace_on_close': False})
        custom = self.root / '手选.json'
        custom.write_text('{"ab":{"name":"类","crc":"1","fields":[]}}', encoding='utf-8-sig')
        with (patch('ui.main_window.load_settings', return_value=config),
              patch('ui.main_window.save_settings'),
              patch.object(QFileDialog, 'getOpenFileName', return_value=(str(custom), ''))):
            window = REasyEditorApp()
            try:
                dialog = SettingsDialog(window)
                self.assertTrue(dialog.json_auto.isChecked())
                self.assertEqual(len(list((self.root / 'REasy/registries').rglob('*.json'))), 1)
                dialog._browse_json()
                self.assertFalse(dialog.json_auto.isChecked())
                dialog.reject()
                self.assertTrue(config['rsz_json_auto'])
                dialog = SettingsDialog(window)
                dialog._browse_json()
                dialog._apply_and_accept()
                self.assertEqual(config['rcol_json_path'], str(custom))
                dialog = SettingsDialog(window)
                dialog._use_registry_preset('rszmhwilds_obt.json', 'MHWilds')
                dialog._apply_and_accept()
                restored = normalize_settings(persistent_settings(config))
                self.assertEqual(Path(restored['rcol_json_path']).name, 'rszmhwilds_obt.json')
                self.assertFalse(restored['rsz_json_auto'])
                dialog = SettingsDialog(window)
                dialog.json_auto.click()
                dialog._apply_and_accept()
                self.assertTrue(config['rsz_json_auto'])
                self.assertEqual(Path(config['rcol_json_path']).name, 'rszmhwilds.json')
                self.assertEqual(select_registry(config, 'RE4'), str(custom))
            finally:
                window.close()
                window.deleteLater()
                app.processEvents()
