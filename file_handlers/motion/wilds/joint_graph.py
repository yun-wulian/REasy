"""Read the single-layer scalar graph layout in Wilds JEXG v6.

Keep graph inputs separate from links. A wave's multiplier is recoverable
without guessing how the engine advances the wave's phase.
"""

from math import isfinite
from struct import Struct, unpack_from

from utils.hash_util import murmur3_hash_utf16le

_HEADER = Struct('<I4sQQQ')
_NODE = Struct('<8xIII16xIBBHII4x')
_LINK = Struct('<HBBBB')
_PIN = Struct('<BBB')
_POSITION = 'via.motion.exprgraph.JointSetPositionNode'
_MULTIPLY = 'via.userdata.exprgraph.FloatMulNode'


def read_joint_graph(raw, registry):
    """Return the ordered nodes, typed scalar pins and source connections."""
    if len(raw) < _HEADER.size:
        raise ValueError('Truncated JEXG header')
    version, magic, _, graph, metadata = _HEADER.unpack_from(raw)
    if magic != b'jexg' or version != 6:
        raise ValueError('Expected a version 6 joint expression graph')
    if not (_HEADER.size <= graph <= len(raw) - 56 and graph + 56 <= metadata <= len(raw) - 16):
        raise ValueError('Invalid JEXG graph or metadata offset')
    if raw[graph : graph + 16] != raw[metadata : metadata + 16]:
        raise ValueError('Mismatched JEXG graph and metadata identifiers')
    order, _, table = unpack_from('<QQQ', raw, graph + 16)
    layers, count = unpack_from('<HH', raw, graph + 44)
    if layers != 1:
        raise ValueError(f'Expected a single JEXG layer, found {layers}')
    def offsets(start, length, stride, label):
        end = start + length * stride
        if length and (start < graph + 56 or end > metadata):
            raise ValueError(f'Invalid JEXG {label} table')
        return range(start, end, stride)

    indices = [unpack_from('<H', raw, p)[0] for p in offsets(order, count, 2, 'order')]
    if sorted(indices) != list(range(count)):
        raise ValueError('Invalid JEXG node order')
    nodes = []
    for i, at in enumerate(offsets(table, count, _NODE.size, 'node')):
        links, pins, data, index, _, nlinks, npins, flags, type_id = _NODE.unpack_from(raw, at)
        if index != i or not flags & 1:
            raise ValueError(f'Invalid node number or missing class hash at JEXG node {i}')
        info = registry.get_type_info(type_id) or {}
        inputs = {}
        for pin, value in zip(
            offsets(pins, npins, _PIN.size, 'pin'), offsets(data, npins, 4, 'value'), strict=True
        ):
            port, kind, stored = _PIN.unpack_from(raw, pin)
            if kind != stored or kind not in (2, 3):
                raise ValueError(f'Unsupported JEXG pin type {kind}/{stored} at node {i}, pin {port}')
            (scalar,) = unpack_from('<i' if kind == 2 else '<f', raw, value)
            if port in inputs or not isfinite(scalar):
                raise ValueError(f'Duplicate or nonfinite input at node {i}, pin {port}')
            inputs[port] = scalar
        wires = {}
        for at_link in offsets(links, nlinks, _LINK.size, 'link'):
            source, port, output, kind, stored = _LINK.unpack_from(raw, at_link)
            if source >= count or port in wires or (kind, stored) != (3, 3):
                raise ValueError(f'Invalid or unsupported JEXG link at node {i}, pin {port}')
            wires[port] = (source, output)
        nodes.append(dict(index=i, type_id=type_id, name=info.get('name'), inputs=inputs, links=wires))
    return dict(version=version, order=indices, nodes=nodes)


def position_drivers(graph, joint_names=()):
    """Resolve local offsets in metres per unit input. Retain unknown sources by node index."""
    names = {}
    for name in joint_names:
        key = murmur3_hash_utf16le(name)
        if names.setdefault(key, name) != name:
            raise ValueError(f'Ambiguous joint name hash {key:#x}')
    nodes = graph['nodes']
    rows = []
    for node in nodes:
        if node['name'] != _POSITION:
            continue
        pins = node['inputs']
        if type(pins.get(0)) is not int:
            raise ValueError(f'Missing joint hash on node {node["index"]}')
        key = pins[0] & 0xFFFFFFFF
        row = dict(node=node['index'], joint_hash=key, joint=names.get(key), axes={})
        if (pins.get(1), pins.get(2), pins.get(5)) != (2, 2, 0) or set(node['links']) - {20, 21, 22}:
            row['unsupported'] = 'Unresolved coordinate space, units or input pins'
        else:
            for pin, (ref, channel) in node['links'].items():
                gain = 0.01  # LocalDiffBase, centimetres
                visited = set()
                while channel == 0 and nodes[ref]['name'] == _MULTIPLY:
                    mul = nodes[ref]
                    if set(mul['inputs']) != {1} or set(mul['links']) != {0}:
                        break
                    if ref in visited:
                        raise ValueError(f'Cyclic multiply chain at JEXG node {ref}')
                    visited.add(ref)
                    gain *= mul['inputs'][1]
                    if not isfinite(gain):
                        raise ValueError('Nonfinite JEXG position multiplier')
                    ref, channel = mul['links'][0]
                row['axes']['xyz'[pin - 20]] = dict(source=ref, channel=channel, metres_per_unit=gain)
        rows.append(row)
    return rows
