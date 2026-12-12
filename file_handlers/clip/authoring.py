"""Standalone CLIP, TML and UCurve keys using the native editor graph."""
from services.resource_edits import edit_array, index, typed_value
from .enums import PropertyType
from .writer import ClipWriter
from .clip_file import ClipFile
from .reader import ClipParserError
from .graph_operations import ClipGraphOperations
from .value_adapters import apply_key_payload_text, key_payload_editable, key_payload_text


FIELDS = {
    'tracks': ('group_name', 'type_ascii', 'type_unicode', 'enable'),
    'clip_infos': ('unicode_name', 'frame_in', 'frame_out', 'source_in', 'source_out'),
    'nodes': ('name', 'node_tag', 'begin_frame', 'end_frame', 'node_type'),
    'properties': ('name', 'begin_frame', 'end_frame', 'array_index', 'is_enum_closed', 'set_after_end_frame',
                   'is_set_delegate_enable', 'is_prev_diff_frame_set', 'is_next_diff_frame_set', 'is_prev_key_value_set',
                   'is_restoration'),
    'user_data_assets': ('type_ascii', 'path_unicode'),
    'keys': ('frame', 'rate', 'interpolation_type', 'interpolation_type_to_next', 'offset_frame_flag',
             'frame_span', 'range_v2_frame_span'),
    'speed_points': ('frame', 'rate', 'interpolation_type'),
}


def _fields(section, item):
    return {k: getattr(item, k) for k in FIELDS[section] if hasattr(item, k)}


def _key(prop, key):
    return dict(_fields('keys', key), value=key_payload_text(prop, key), editable=key_payload_editable(prop, key))


def _type(value):
    if isinstance(value, str) and value.upper() in PropertyType.__members__:
        return PropertyType[value.upper()]
    return PropertyType(typed_value(0, value))


def _update(section, item, values):
    fields = _fields(section, item)
    if not isinstance(values, dict) or values.keys() - fields.keys():
        raise ValueError('Editable fields: ' + ', '.join(fields))
    for key, value in values.items():
        setattr(item, key, typed_value(fields[key], value))


def _value(prop, key, value):
    if type(value) not in (int, float, str, bool) or not apply_key_payload_text(prop, key, str(value)):
        raise ValueError('Expected an editable key value in the native display format')


class Timeline:
    def __init__(self, domain, raw, path):
        self.file = ClipFile()
        self.file.read(raw)
        self.doc = self.file.parsed

    def snapshot(self):
        d = self.doc
        ids = {id(item): i for rows in (d.properties, d.nodes, d.clip_infos) for i, item in enumerate(rows)}
        def refs(rows):
            return [ids[id(x)] for x in rows]
        return dict(version=d.header.version, total_frame=d.header.total_frame, roots=refs(d.root_nodes),
                    tracks=[dict(_fields('tracks', t), clips=refs(t.clip_infos), nodes=refs(t.child_nodes)) for t in d.tracks],
                    clip_infos=[dict(_fields('clip_infos', c), roots=refs(c.root_nodes)) for c in d.clip_infos],
                    nodes=[dict(_fields('nodes', n), properties=refs(n.properties), children=refs(n.child_nodes))
                           for n in d.nodes],
                    properties=[dict(_fields('properties', p), type=int(p.property_type), children=refs(p.child_properties),
                                     keys=[_key(p, k) for k in p.keys],
                                     last_keys=[_key(p, p.last_key_ref)] if p.last_key_ref else [],
                                     extra_keys=[dict(_key(p, k), slot=slot) for slot, k in
                                                 zip(ClipGraphOperations.extra_key_slots(p), p.extra_keys, strict=True)],
                                     speed_points=[_fields('speed_points', s) for s in p.speed_points_ref])
                                for p in d.properties],
                    user_data_assets=[_fields('user_data_assets', a) for a in d.user_data_assets])

    def change(self, op, path, *, value, at, source):
        ops = ClipGraphOperations(self.doc)
        if path == ['total_frame'] and op == 'set':
            self.doc.header.total_frame = typed_value(0., value)
            return
        if len(path) >= 3 and path[0] == 'properties' and path[2] in ('keys', 'last_keys', 'extra_keys', 'speed_points'):
            self._keys(ops, op, path, value, at, source)
            return
        if op == 'set' and len(path) == 3 and path[0] in ('tracks', 'nodes', 'properties', 'clip_infos', 'user_data_assets'):
            rows = getattr(self.doc, path[0])
            item = rows[index(path[1], len(rows))]
            if path[0] == 'properties' and path[2] == 'type':
                ops.retarget_property_type(item, _type(value))
            else:
                _update(path[0], item, {path[2]: value})
        elif op != 'set':
            self._structure(ops, op, path, value, at, source)
        else:
            raise ValueError('Expected an editable timeline field')
        writer = ClipWriter()
        writer._validate_graph(self.doc)
        writer._rebuild_tables_from_graph(self.doc)

    def _structure(self, ops, op, path, value, at, source):
        d = self.doc
        duration = d.header.total_frame
        if path == ['roots'] and d.tracks:
            raise ValueError('Select track nodes or ClipInfo roots for this timeline')
        if path == ['tracks'] and op in ('insert', 'copy') and not d.tracks and d.root_nodes:
            raise ValueError('Cannot replace existing untracked roots implicitly')
        if path == ['user_data_assets']:
            rows = d.user_data_assets
            if op == 'delete':
                ops.delete_user_data_asset(rows[index(at, len(rows))])
            elif op == 'move':
                edit_array(rows, op, at, source)
            else:
                pos = index(at, len(rows), insert=True)
                fields = _fields(path[0], rows[index(source, len(rows))]) if op == 'copy' else value
                _update(path[0], ops.add_user_data_asset(), fields)
                rows.insert(pos, rows.pop())
            return
        parent = None
        if len(path) == 3 and path[0] in ('nodes', 'properties', 'tracks', 'clip_infos'):
            owners = getattr(d, path[0])
            parent = owners[index(path[1], len(owners))]
        elif path not in (['roots'], ['tracks']):
            raise ValueError('Select an owning array such as nodes/0/properties')
        targets = {
            ('roots', 'roots'): ('nodes', 'root_nodes', ops.add_root_node),
            ('tracks', 'tracks'): ('tracks', 'tracks', ops.add_track),
            ('tracks', 'clips'): ('clip_infos', 'clip_infos', ops.add_track_clip),
            ('tracks', 'nodes'): ('nodes', 'child_nodes', ops.add_track_child_node),
            ('clip_infos', 'roots'): ('nodes', 'root_nodes', ops.add_clip_root_node),
            ('nodes', 'children'): ('nodes', 'child_nodes', ops.add_node_child),
            ('nodes', 'properties'): ('properties', 'properties', ops.add_node_property),
            ('properties', 'children'): ('properties', 'child_properties', ops.add_property_child),
        }
        if (path[0], path[-1]) not in targets:
            raise ValueError('Unknown owning array')
        section, attr, attach = targets[path[0], path[-1]]
        rows = getattr(parent if parent is not None else d, attr)
        if op == 'delete':
            obj = rows[index(at, len(rows))]
            remove = {'tracks': ops.remove_track, 'nodes': ops.delete_node_everywhere,
                      'clip_infos': ops.remove_clip_info, 'properties': ops.delete_property_everywhere}
            remove[section](obj)
            return
        if op == 'move':
            pos = index(at, len(rows))
            obj = rows[index(source, len(rows))]
        else:
            pos = index(at, len(rows), insert=True)
            if op == 'copy':
                duplicate = {'nodes': ops.duplicate_node, 'properties': ops.duplicate_property,
                             'tracks': ops.duplicate_track, 'clip_infos': ops.duplicate_clip_info}
                obj = duplicate[section](rows[index(source, len(rows))])
            else:
                if not isinstance(value, dict):
                    raise ValueError('Supply a JSON object for the new record')
                fields = dict(value)
                if section == 'properties':
                    obj = ops.create_graph_property(duration, _type(fields.pop('type', 'F32')))
                else:
                    obj = {'nodes': lambda: ops.create_node(duration), 'tracks': ops.create_track,
                           'clip_infos': lambda: ops.create_clip_info(duration)}[section]()
                _update(section, obj, fields)
            if parent is None:
                attach(obj)
            else:
                attach(parent, obj)
            rows = getattr(parent if parent is not None else d, attr)
        current = next(i for i, row in enumerate(rows) if row is obj)
        while current != pos:
            delta = 1 if current < pos else -1
            if not ops.reorder(rows, obj, delta):
                raise ValueError('Ambiguous occurrence in timeline order')
            current += delta

    def _keys(self, ops, op, path, value, at, source):
        prop = self.doc.properties[index(path[1], len(self.doc.properties))]
        kind = path[2]
        speed = kind == 'speed_points'
        keys = {'keys': prop.keys, 'extra_keys': prop.extra_keys, 'speed_points': prop.speed_points_ref,
                'last_keys': [prop.last_key_ref] if prop.last_key_ref else []}[kind]
        if op == 'set' and len(path) == 5:
            key = keys[index(path[3], len(keys))]
            if path[4] == 'value' and not speed:
                _value(prop, key, value)
            else:
                _update('speed_points' if speed else 'keys', key, {path[4]: value})
        elif op == 'delete' and len(path) == 3:
            remove = ops.remove_speed_point if speed else ops.remove_property_key
            remove(prop, keys[index(at, len(keys))])
        elif op == 'move' and len(path) == 3 and kind in ('keys', 'speed_points'):
            edit_array(keys, op, at, source)
        elif op in ('copy', 'insert') and len(path) == 3:
            clone = ops.duplicate_key(keys[index(source, len(keys))]) if op == 'copy' else None
            if kind == 'extra_keys':
                key = ops.add_extra_key(prop, clone, slot=at)
            elif kind == 'last_keys':
                if self.doc.header.version > 43 or at not in (0, None):
                    raise ValueError('Legacy last keys require version <=43 and slot 0')
                key = ops.add_last_key(prop, clone)
            else:
                pos = index(at, len(keys), insert=True)
                add = ops.add_speed_point if speed else ops.add_property_key
                key = add(prop, clone)
                keys.insert(pos, keys.pop())
            if op == 'insert':
                if not isinstance(value, dict) or 'frame' not in value:
                    raise ValueError('Expected a key frame and optional value')
                fields = dict(value)
                if 'value' in fields and not speed:
                    _value(prop, key, fields.pop('value'))
                _update('speed_points' if speed else 'keys', key, fields)
        else:
            raise ValueError('Expected a keys array or an editable key field')
        if kind in ('keys', 'speed_points') and any(a.frame > b.frame for a, b in zip(keys, keys[1:])):
            raise ValueError('Key frames must be in chronological order')

    def write(self):
        data = self.file.write()
        reopened = ClipFile()
        reopened.read(data)
        if reopened.write() != data:
            raise ClipParserError("CLIP serialization is not stable after reparsing")
        return data
