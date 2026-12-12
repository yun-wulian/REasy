"""Headless GUI property, resource, binding and animation edits."""
from dataclasses import asdict
from uuid import UUID

from services.resource_edits import edit_array, index, typed_value
from file_handlers.clip.enums import PropertyType
from file_handlers.motion.mot_clip.model import ClipInterpolation, ClipKey, CONTAINER_PROPERTY_TYPES
from .layout_model import GuiBinding, GuiProperty, iter_clip_nodes, iter_clip_properties
from .dmc5.property_codec import encode_dmc5_gui_value


def _value(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (tuple, list)):
        return list(value)
    return value


def _property(prop):
    return dict(name=prop.name, type=prop.type.name, mask=prop.component_mask,
                components=list(prop.components), value=_value(prop.value))


def _set_property(prop, value):
    if prop.type == PropertyType.GUID and value is not None:
        value = UUID(typed_value('', value))
    elif prop.value is not None and value is not None:
        value = typed_value(_value(prop.value), value)
    encode_dmc5_gui_value(prop.type, value, prop.name)
    prop.value = value


def _binding(row):
    if not isinstance(row, dict) or set(row) != {'target_path', 'target_type', 'property'}:
        raise ValueError('Expected target_path, target_type and property')
    p = row['property']
    if not isinstance(p, dict) or not {'name', 'type', 'value'} <= p.keys() <= {'name', 'type', 'value', 'mask'}:
        raise ValueError('Expected name, type, value and optional mask')
    kind = PropertyType[typed_value('', p['type']).upper()]
    prop = GuiProperty(typed_value('', p['name']), kind, None, typed_value(-1, p.get('mask', -1)))
    _set_property(prop, p['value'])
    return GuiBinding(typed_value('', row['target_path']), typed_value('', row['target_type']), prop)


def _tracks(animation):
    for node in iter_clip_nodes(animation.clip.root):
        for track in iter_clip_properties(node.properties):
            yield node, track


def _key(k):
    return dict(frame=k.frame, rate=k.rate, interpolation=k.interpolation.name, offset_frame=k.offset_frame,
                value=_value(k.value), curve=list(k.curve.values) if k.curve else None)


def _animation(item, indices):
    return dict(name=item.name, guid=str(item.guid), loop=item.loop, transition=indices.get(item.transition),
                total_frame=item.clip.total_frame, nodes=[n.name for n in iter_clip_nodes(item.clip.root)],
                tracks=[dict(node=node.name, name=p.name, type=p.property_type.name, start_frame=p.start_frame,
                             end_frame=p.end_frame, keys=[_key(k) for k in p.keys],
                             last_key=_key(p.last_key) if p.last_key else None)
                        for node, p in _tracks(item)])


def _edit_key(key, field, value, duration, graph):
    if field == 'interpolation':
        mode = ClipInterpolation[typed_value('', value).upper()]
        if mode in (ClipInterpolation.HERMITE, ClipInterpolation.BEZIER_3D) and mode != key.interpolation:
            raise ValueError('Use a matching native curve key as the template')
        if mode not in (ClipInterpolation.HERMITE, ClipInterpolation.BEZIER_3D, ClipInterpolation.BEZIER):
            key.curve = None
        key.interpolation = mode
    elif field == 'curve' and key.curve:
        if graph:
            key.curve = graph._clone(graph, key.curve)
        key.curve.values = tuple(typed_value(list(key.curve.values), value))
    elif field in ('value', 'frame', 'rate', 'offset_frame'):
        old = getattr(key, field)
        new = typed_value(_value(old), value)
        if field == 'frame' and (new < 0 or duration >= 0 and new > duration):
            raise ValueError('Frame outside animation duration')
        setattr(key, field, tuple(new) if isinstance(old, tuple) else new)
    else:
        raise ValueError('Expected a key field or an existing curve')


class Layout:
    def __init__(self, domain, raw, path):
        self.embedded = raw[:4] == (430033).to_bytes(4, 'little')
        if self.embedded:
            from .layout_430033 import Layout430033
            self.file = Layout430033(raw, str(path))
            self.doc = self.file.document
        else:
            from .dmc5.codec import Dmc5GuiCodec
            self.doc = Dmc5GuiCodec(raw, str(path)).parse()

    def snapshot(self):
        d = self.doc
        summary = d.summary()
        summary.pop('source')
        obj_ids = {item: i for i, item in enumerate(d.objects)}
        anim_ids = {item: i for i, item in enumerate(d.animations)}
        return dict(summary=summary, imports=list(d.imported_gui_paths), assets=list(d.asset_paths),
                    root=obj_ids.get(d.root_object),
                    symbols=[dict(name=s.name, type=s.type_name, guid=str(s.guid),
                                  objects=[obj_ids[o] for o in s.objects], animations=[anim_ids[a] for a in s.animations])
                             for s in d.symbols],
                    objects=[dict(name=o.name, type=o.type_name, guid=str(o.instance_guid), prototype=str(o.prototype_guid),
                                  properties=[_property(p) for p in o.properties],
                                  animation_defaults=[_property(p) for p in o.animation_defaults],
                                  special=asdict(o.special_data) if o.special_data else None) for o in d.objects],
                    bindings=[dict(target_path=b.target_path, target_type=b.target_type, property=_property(b.property))
                              for b in d.bindings],
                    animations=[_animation(a, anim_ids) for a in d.animations])

    def _rename(self, obj, name):
        if self.embedded:
            # CLIP 43 nodes are name-based. Only rewrite direct tracks owned by this symbol.
            for symbol in self.doc.symbols:
                if obj not in symbol.objects:
                    continue
                if any(o is not obj and o.name in (obj.name, name) for o in symbol.objects):
                    raise ValueError('Ambiguous GUI object name in the same symbol')
                for animation in symbol.animations:
                    if any(n.name == obj.name for n in animation.clip.root.children):
                        graph = self.file.edit_clip(animation)
                        for node in graph.clip.root.children:
                            if node.name == obj.name:
                                node.name = name
        self.doc.rename_object(obj, name)

    def _object(self, path, value):
        obj = self.doc.objects[index(path[1], len(self.doc.objects))]
        if path[2:] == ['name']:
            self._rename(obj, typed_value('', value))
        elif len(path) == 5 and path[2] in ('properties', 'animation_defaults') and path[4] == 'value':
            props = getattr(obj, path[2])
            prop = props[index(path[3], len(props))]
            if prop.name == 'Name' and prop.value == obj.name:
                self._rename(obj, typed_value('', value))
            else:
                _set_property(prop, value)
        elif obj.special_data and path[2] == 'special':
            from .layout_model import GuiTextureSet, GuiNineSlice
            target = obj.special_data
            if len(path) == 6 and ((path[3] == 'entries' and isinstance(target, GuiTextureSet))
                                   or (path[3] == 'cells' and isinstance(target, GuiNineSlice))):
                rows = getattr(target, path[3])
                target = rows[index(path[4], len(rows))]
                if path[5] not in ('sequence', 'pattern', 'bounds', 'tagged', 'repeat_size') or not hasattr(target, path[5]):
                    raise ValueError('Invalid texture field')
            elif path[3:] != ['borders'] or not isinstance(target, GuiNineSlice):
                raise ValueError('Expected texture entries or nine-slice cells and borders')
            old = getattr(target, path[-1])
            new = typed_value(_value(old), value)
            setattr(target, path[-1], tuple(new) if isinstance(old, tuple) else new)
        else:
            raise ValueError('Expected object name, property value, animation default or special data')

    def _animation(self, op, path, value, at, source):
        items = self.doc.animations
        item = items[index(path[1], len(items))]
        if op == 'set' and len(path) == 3:
            if path[2] == 'transition':
                item.transition = items[index(value, len(items))] if value is not None else None
            elif path[2] in ('loop', 'name'):
                if path[2] == 'name' and not value:
                    raise ValueError('Animation name cannot be empty')
                setattr(item, path[2], typed_value(getattr(item, path[2]), value))
            elif path[2] == 'total_frame':
                if self.embedded:
                    self.file.edit_clip(item)
                item.clip.total_frame = typed_value(item.clip.total_frame, value)
            else:
                raise ValueError('Expected name, loop, total_frame or transition')
            return
        if len(path) < 5 or path[2] != 'tracks' or path[4] not in ('keys', 'last_key'):
            raise ValueError('Expected animations/N/tracks/N/keys')
        graph = self.file.edit_clip(item) if self.embedded else None
        tracks = list(_tracks(item))
        prop = tracks[index(path[3], len(tracks))][1]
        if prop.property_type in CONTAINER_PROPERTY_TYPES:
            raise ValueError('Select a leaf track')
        keys = prop.keys
        if op == 'set':
            if path[4] == 'keys' and len(path) == 7:
                key = keys[index(path[5], len(keys))]
            elif path[4] == 'last_key' and len(path) == 6 and prop.last_key:
                key = prop.last_key
            else:
                raise ValueError('Select an existing key field')
            _edit_key(key, path[-1], value, item.clip.total_frame, graph)
        elif len(path) == 5 and path[4] == 'keys':
            if op in ('copy', 'insert'):
                from copy import deepcopy
                if op == 'insert' and (not isinstance(value, dict) or 'frame' not in value):
                    raise ValueError('Supply a frame and optional key fields')
                template = (keys[index(source, len(keys))] if op == 'copy' else
                            keys[-1] if keys else prop.last_key)
                if template is None:
                    if 'value' not in value:
                        raise ValueError('The first key requires a value')
                    template = ClipKey(interpolation=ClipInterpolation.DISCRETE, value=value['value'])
                    if graph:
                        graph._templates[id(template)] = bytes(32)
                key = graph._clone(graph, template) if graph else deepcopy(template)
                if op == 'insert':
                    for field, v in value.items():
                        _edit_key(key, field, v, item.clip.total_frame, graph)
                keys.insert(index(at, len(keys), insert=True), key)
            else:
                edit_array(keys, op, at, source)
        else:
            raise ValueError('Expected a keys array')
        if any(a.frame > b.frame for a, b in zip(keys, keys[1:])):
            raise ValueError('Key frames must be in chronological order')

    def change(self, op, path, *, value, at=None, source=None):
        if not path:
            raise ValueError('Expected GUI field or array')
        section = path[0]
        if section in ('imports', 'assets', 'bindings'):
            rows = {'imports': self.doc.imported_gui_paths, 'assets': self.doc.asset_paths,
                    'bindings': self.doc.bindings}[section]
            if op != 'set' and len(path) == 1:
                if op == 'insert':
                    value = _binding(value) if section == 'bindings' else typed_value('', value)
                edit_array(rows, op, at, source, value)
                return
            if op == 'set' and len(path) >= 2:
                i = index(path[1], len(rows))
                if section == 'bindings' and path[2:] == ['property', 'value']:
                    _set_property(rows[i].property, value)
                    return
                if len(path) == 2 and section != 'bindings':
                    rows[i] = typed_value('', value)
                    return
        if section == 'objects' and op == 'set' and len(path) >= 3:
            return self._object(path, value)
        if section == 'animations' and len(path) >= 3:
            return self._animation(op, path, value, at, source)
        raise ValueError('Unsupported GUI field or operation')

    def write(self):
        self.doc.validate_relationships()
        if self.embedded:
            return self.file.write()
        from .dmc5.serializer import Dmc5GuiSerializer
        return Dmc5GuiSerializer().build(self.doc)
