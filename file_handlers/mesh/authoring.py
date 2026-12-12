"""Source-preserving geometry writes through native MESH buffer and LOD bindings."""
import math
import struct

from services.resource_edits import index
from .mesh_file import MeshFile, VertexBufferType as Stream, MESH_MAGIC

FIELDS = {
    'position': (Stream.Position, 12, 0, '3f'),
    'normal': (Stream.NormalsTangents, 8, 0, '3b'),
    'normal_w': (Stream.NormalsTangents, 8, 3, 'B'),
    'tangent': (Stream.NormalsTangents, 8, 4, '3b'),
    'tangent_w': (Stream.NormalsTangents, 8, 7, 'B'),
    'uv0': (Stream.UV0, 4, 0, '2e'), 'uv1': (Stream.UV1, 4, 0, '2e'), 'uv2': (Stream.UV2, 4, 0, '2e'),
    'color': (Stream.Colors, 4, 0, '4B'),
    'skin': (Stream.BoneWeights, 16, 0, '16B'), 'extra_skin': (Stream.ExtraWeights, 16, 0, '16B'),
}
CHANNELS = (*FIELDS, 'indices', 'material')


def _ints(values, count, maximum):
    if not isinstance(values, list) or len(values) != count or any(
            type(v) is not int or not 0 <= v <= maximum for v in values):
        raise ValueError(f'Expected {count} integers in 0..{maximum}')
    return values


def _vector(values, count):
    if not isinstance(values, list) or len(values) != count or any(
            type(x) not in (int, float) or not math.isfinite(x) for x in values):
        raise ValueError(f'Expected {count} finite components')
    return values


class Geometry:
    def __init__(self, raw, version, stream=None):
        self.raw, self.stream, self.version = raw, stream, version
        self.doc = MeshFile()
        # The beta header predates the released game's canonical buffer flags.
        beta = raw[4:8] == struct.pack('<I', 240704828)
        self.doc.read(raw, file_version=version, streaming_data=stream, load_mode='scene' if beta else 'full')
        if beta and self.doc.header.ascendance_vertices_offset is None:
            self.doc.assert_runtime_contract()
        if self.doc.header.magic != MESH_MAGIC or not self.doc.mesh_buffer or not self.doc.meshes:
            raise ValueError('Select a native MESH with a vertex buffer and a LOD table')
        self.buffer = self.doc.mesh_buffer
        self.data = self.doc.meshes[0]
        self.influences = self.data.profile.skin_weight_influence_count

    def select(self, lod, group, submesh):
        groups = self.data.lods[index(lod, len(self.data.lods))].mesh_groups
        items = groups[index(group, len(groups))].submeshes
        return items[index(submesh, len(items))]

    def describe(self, item):
        payload = self.buffer.buffer_payloads[item.buffer_index]
        fields = [k for k, (t, size, _, _) in FIELDS.items()
                  if any(h.type == t and h.size == size for h in payload.buffer_headers)]
        return dict(buffer=item.buffer_index, material=item.material_index, vertices=item.vert_count,
                    indices=item.indices_count, vertex_start=item.verts_index_offset, index_start=item.faces_index_offset,
                    index_width=32 if self.data.integer_faces else 16, fields=[*fields, 'indices', 'material'],
                    influences=self.influences if 'skin' in fields else 0)

    def _span(self, item, field, start, count):
        if field == 'material':
            if start != 0 or count != 1 or not item.file_offset:
                raise ValueError('A submesh has one material index')
            fmt = 'B' if item.profile.submesh_has_modern_material else 'H'
            return False, item.file_offset, struct.calcsize(fmt), '<' + fmt
        streamed = item.buffer_index != 0
        payload = self.buffer.buffer_payloads[item.buffer_index]
        if streamed:
            vertex = self.doc.streaming_info.entries[item.buffer_index - 1].start
            face = vertex + len(payload.vertex_bytes)
        else:
            vertex, face = self.buffer.vertex_buffer_offset, self.buffer.face_buffer_offset
        if field == 'indices':
            stride = 4 if self.data.integer_faces else 2
            offset = (item.faces_index_offset + start) * stride
            if offset < 0 or offset + stride * count > len(payload.face_bytes):
                raise ValueError('Index span exceeds the native buffer')
            return streamed, face + offset, stride, '<I' if self.data.integer_faces else '<H'
        kind, stride, delta, fmt = FIELDS[field]
        matches = [h for h in payload.buffer_headers if h.type == kind and h.size == stride]
        if len(matches) != 1:
            raise ValueError(f'Expected one {field} stream with stride {stride}')
        origin = matches[0].offset
        end = min([h.offset for h in payload.buffer_headers if h.offset > origin] + [len(payload.vertex_bytes)])
        offset = origin + (item.verts_index_offset + start) * stride
        if origin < 0 or offset < origin or offset + count * stride > end:
            raise ValueError('Vertex span exceeds the native stream')
        return streamed, vertex + offset + delta, stride, '<' + fmt

    def count(self, item, field):
        return 1 if field == 'material' else item.indices_count if field == 'indices' else item.vert_count

    def _decode(self, field, parts):
        if field in ('normal', 'tangent'):
            return [v / 127 for v in parts]
        if field in ('skin', 'extra_skin'):
            if self.influences == 8:
                return dict(indices=list(parts[:8]), weights=list(parts[8:]))
            words = struct.unpack('<2I', bytes(parts[:8]))
            return dict(indices=[(w >> shift) & 1023 for w in words for shift in (0, 10, 20)],
                        weights=list(parts[8:14]), scale_bytes=list(parts[14:]))
        return list(parts) if len(parts) > 1 else parts[0]

    def read(self, item, field, start, count):
        if start < 0 or count < 0 or start + count > self.count(item, field):
            raise ValueError('Requested range exceeds the submesh')
        if not count:
            return []
        streamed, base, stride, fmt = self._span(item, field, start, count)
        data = self.stream if streamed else self.raw
        return [self._decode(field, struct.unpack_from(fmt, data, base + i * stride)) for i in range(count)]

    def _encode(self, item, field, value, old):
        if field == 'indices':
            return _ints([value], 1, item.vert_count - 1)
        if field == 'material':
            return _ints([value], 1, self.data.material_count - 1)
        if field in ('normal_w', 'tangent_w'):
            return _ints([value], 1, 255)
        if field == 'color':
            return _ints(value, 4, 255)
        if field in ('normal', 'tangent'):
            if any(not -128 / 127 <= x <= 1 for x in _vector(value, 3)):
                raise ValueError('Normal or tangent component exceeds its signed byte range')
            return [round(x * 127) for x in value]
        if field in ('skin', 'extra_skin'):
            keys = {'indices', 'weights'} if self.influences == 8 else {'indices', 'weights', 'scale_bytes'}
            if not isinstance(value, dict) or not value or value.keys() - keys:
                raise ValueError('Supply native deform indices, weight bytes or packed scale bytes')
            current = self._decode(field, old)
            current.update(value)
            ids = _ints(current['indices'], self.influences, 255 if self.influences == 8 else 1023)
            weights = _ints(current['weights'], self.influences, 255)
            bound = self.doc.bone_remap_count or self.doc.joint_count
            if bound and any(i >= bound and w for i, w in zip(ids, weights)):
                raise ValueError('Active weight references a missing deform bone')
            if self.influences == 8:
                return ids + weights
            words = struct.unpack('<2I', bytes(old[:8]))
            packed = [(w & 0xc0000000) | sum(ids[3*i + j] << (10*j) for j in range(3)) for i, w in enumerate(words)]
            return [*struct.pack('<2I', *packed), *weights, *_ints(current['scale_bytes'], 2, 255)]
        return _vector(value, 3 if field == 'position' else 2)

    def _expand_bounds(self, data, points):
        center = self.data.bounding_sphere[:3]
        radius = self.data.bounding_sphere[3]
        lo, hi = [list(v[:3]) for v in self.data.bounding_box]
        for point in points:
            radius = max(radius, math.dist(center, point))
            for i in range(3):
                lo[i], hi[i] = min(lo[i], point[i]), max(hi[i], point[i])
        start = self.data.bounds_offset
        if radius > self.data.bounding_sphere[3]:
            packed = struct.pack('<f', radius)
            if struct.unpack('<f', packed)[0] < radius:
                packed = struct.pack('<I', struct.unpack('<I', packed)[0] + 1)
            data[start + 12:start + 16] = packed
        struct.pack_into('<3f', data, start + 16, *lo)
        struct.pack_into('<3f', data, start + 32, *hi)

    def write(self, selection, field, start, values):
        item = self.select(*selection)
        if not isinstance(values, list) or not values or start < 0 or start + len(values) > self.count(item, field):
            raise ValueError('Supply a nonempty array within the selected submesh')
        streamed, base, stride, fmt = self._span(item, field, start, len(values))
        raw = bytearray(self.raw)
        stream = bytearray(self.stream) if streamed else self.stream
        target = stream if streamed else raw
        expected = []
        for n, value in enumerate(values):
            offset = base + n * stride
            old = struct.unpack_from(fmt, target, offset)
            encoded = struct.pack(fmt, *self._encode(item, field, value, old))
            if encoded != target[offset:offset + len(encoded)]:
                target[offset:offset + len(encoded)] = encoded
            expected.append(self._decode(field, struct.unpack(fmt, encoded)))
        if field == 'position' and target != (self.stream if streamed else self.raw):
            self._expand_bounds(raw, expected)
        raw = bytes(raw)
        stream = bytes(stream) if stream is not None else None
        reopened = Geometry(raw, self.version, stream)
        saved = reopened.select(*selection)
        if reopened.read(saved, field, start, len(values)) != expected:
            raise ValueError('Reopened geometry differs from authored stream values')
        if field == 'position':
            lo, hi = reopened.data.bounding_box
            if any(not lo[i] <= v[i] <= hi[i] for v in expected for i in range(3)):
                raise ValueError('Mesh bounds do not contain edited positions')
        return raw, stream
