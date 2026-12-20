import struct
import unittest

from file_handlers.motion.wilds.joint_graph import read_joint_graph, position_drivers
from utils.hash_util import murmur3_hash_utf16le


class Registry:
    def get_type_info(self, type_id):
        return {
            10: {'name': 'via.motion.exprgraph.JointSetPositionNode'},
            11: {'name': 'via.userdata.exprgraph.FloatMulNode'},
            12: {'name': 'via.userdata.exprgraph.SinWaveNode'},
        }.get(type_id)


def graph():
    raw = bytearray(448)
    struct.pack_into('<I4sQQQ', raw, 0, 6, b'jexg', 0, 48, 432)
    struct.pack_into('<QQQ', raw, 64, 104, 112, 120)
    struct.pack_into('<HH', raw, 92, 1, 3)
    struct.pack_into('<3H', raw, 104, 0, 2, 1)
    for i, (link, pin, value, n, slots, kind) in enumerate(
        [(288, 308, 328, 2, 4, 10), (300, 320, 344, 1, 1, 11), (0, 0, 0, 0, 0, 12)]
    ):
        at = 120 + 56 * i
        struct.pack_into('<III', raw, at + 8, link, pin, value)
        struct.pack_into('<IBBHII', raw, at + 36, i, 0, n, slots, 1, kind)
    for i, (ref, port) in enumerate([(1, 20), (2, 22), (2, 0)]):
        struct.pack_into('<HBBBB', raw, 288 + 6 * i, ref, port, 0, 3, 3)
    for i, port in enumerate([0, 1, 2, 5]):
        struct.pack_into('<3B', raw, 308 + 3 * i, port, 2, 2)
    struct.pack_into('<3B', raw, 320, 1, 3, 3)
    struct.pack_into('<4If', raw, 328, murmur3_hash_utf16le('Blade'), 2, 2, 0, -3.5)
    return raw


class JointGraphTests(unittest.TestCase):
    def test_position_wires_use_real_hash_and_component(self):
        data = read_joint_graph(graph(), Registry())
        (row,) = position_drivers(data, ['Blade'])
        self.assertEqual(row['joint'], 'Blade')
        self.assertEqual(row['axes']['x'], dict(source=2, channel=0, metres_per_unit=-0.035))
        self.assertEqual(row['axes']['z'], dict(source=2, channel=0, metres_per_unit=0.01))
        self.assertIsNone(position_drivers(data, ['Other'])[0]['joint'])

    def test_unknown_coordinates_are_not_assumed_local(self):
        raw = graph()
        struct.pack_into('<i', raw, 336, 1)
        (row,) = position_drivers(read_joint_graph(raw, Registry()))
        self.assertIn('unsupported', row)
        self.assertFalse(row['axes'])

    def test_graph_validation(self):
        for offset, value, error in [
            (0, 7, 'version'),
            (104, 2, 'order'),
            (288, 4, 'link'),
            (300, 1, 'Cyclic'),
            (309, 7, 'pin type'),
            (432, 1, 'identifiers'),
            (128, 999, 'link table'),
            (128, 16, 'link table'),
            (136, 432, 'value table'),
        ]:
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, error):
                raw = graph()
                struct.pack_into('<H', raw, offset, value)
                position_drivers(read_joint_graph(raw, Registry()))
