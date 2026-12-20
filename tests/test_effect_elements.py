import unittest
from types import SimpleNamespace
from uuid import UUID

from file_handlers.rsz.effect_elements import ROOT_TYPE, clone_element, find_root
from file_handlers.rsz.rsz_data_types import ArrayData, BoolData, GuidData, ObjectData, ResourceData, U32Data
from file_handlers.rsz.rsz_file import RszFile, RszInstanceInfo


def _provider():
    doc = RszFile()
    types = {1: dict(name=ROOT_TYPE), 2: dict(name='Element'), 3: dict(name='Group')}
    doc.type_registry = SimpleNamespace(get_type_info=types.get)
    for kind in (0, 3, 2, 1):
        info = RszInstanceInfo()
        info.type_id = info.crc = kind
        doc.instance_infos.append(info)
    doc.parsed_elements = {
        0: {},
        1: {'Value': U32Data(99)},
        2: {
            'ID': U32Data(15),
            'GUID': GuidData(raw_bytes=bytes(16)),
            'ColorEnable': BoolData(False),
            'GroupInfoList': ArrayData([ObjectData(1)], ObjectData),
            'GroupNameParameters': ArrayData([], ObjectData),
            'v0': ArrayData([ResourceData('vfx/old.efx\0')], ResourceData),
        },
        3: {'Elements': ArrayData([ObjectData(2, 'Element')], ObjectData, 'Element')},
    }
    doc.object_table = [3]
    return doc


class EffectElementTests(unittest.TestCase):
    def test_donor_has_private_selectors_and_registered_resource(self):
        source, target = _provider(), _provider()
        guid = UUID('00881122-3344-5566-7788-99aabbccddee')
        added = clone_element(
            target,
            15,
            18,
            donor=source,
            clear_groups=True,
            guid=guid,
            effect_resource=r'natives\stm\vfx\new.efx.2818730',
            color_enable=True,
        )
        fields = target.parsed_elements[added]
        self.assertEqual(fields['GUID'].raw_bytes, guid.bytes_le)
        self.assertEqual(fields['GroupInfoList'].values, [])
        self.assertTrue(fields['ColorEnable'].value)
        self.assertEqual(fields['v0'].values[0].value, 'vfx/new.efx\0')
        for doc in (target, source):
            old = doc.parsed_elements[2]
            self.assertEqual(old['GroupInfoList'].values[0].value, 1)
            self.assertEqual(old['v0'].values[0].value, 'vfx/old.efx\0')
        self.assertEqual(find_root(target), 4)
        clone_element(target, 15, 19, donor=source, effect_resource='vfx/new.efx')
        self.assertEqual(find_root(target), 6)
        self.assertEqual(list(target._resource_str_map.values()), ['vfx/new.efx'])
        self.assertFalse(source.resource_infos)

    def test_invalid_effect_paths_and_duplicate_id_do_not_insert(self):
        target = _provider()
        for path in ('../other.efx', 'bad.efx.txt', 'C:/vfx/name.efx'):
            with self.assertRaisesRegex(ValueError, 'relative'):
                clone_element(target, 15, 18, effect_resource=path)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            clone_element(target, 15, 15)
        self.assertEqual(find_root(target), 3)
