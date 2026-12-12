"""Verified BNK graph edits using decoded HIRC layouts and the native edit model."""
from dataclasses import asdict

from . import bnk_parser as bnk
from .wwise_v132 import set_wwise_fields

OPERATIONS = ('fields', 'actions', 'children', 'copy', 'rename', 'delete', 'reference', 'properties', 'create')


def _id(value):
    if type(value) is not int or not 0 < value <= 0xffffffff:
        raise ValueError('Expected a nonzero 32-bit ShortID')
    return value


def _object(doc, short_id):
    candidates = [o for o in doc.objects if o.object_id == short_id]
    if len(candidates) != 1:
        raise ValueError(f'Expected one HIRC object with ShortID {short_id}, found {len(candidates)}')
    return candidates[0]


def _chunk(doc, name):
    matches = [c for c in doc.bank_chunks if c.chunk_id == name]
    if len(matches) != 1:
        raise ValueError(f'Expected one decoded {name} settings chunk, found {len(matches)}')
    return matches[0]


def _describe(layout, find, offset, limit):
    if limit <= 0 or offset < 0:
        raise ValueError('Expected a positive limit and nonnegative offset')
    if not layout:
        return dict(complete=False, fields=[], total=0, error='No structured decoder')
    fields = [f for f in layout.fields if find.casefold() in f.path.casefold()]
    rows = []
    for field in fields[offset:offset + limit]:
        row = dict(path=field.path, type=field.storage, value=field.value, offset=field.offset,
                   editable=field.editable and layout.complete and field.storage != 'string')
        if field.id_kind:
            row['id_kind'] = field.id_kind
        if field.enum:
            row['enum'] = list(field.enum)
        if field.mask:
            row['mask'] = field.mask
        rows.append(row)
    end = offset + limit
    return dict(complete=layout.complete, error=layout.error, fields=rows, total=len(fields),
                offset=offset, next_offset=end if end < len(fields) else None)


def inspect(doc, *, short_id=None, chunk=None, targets_at=None, find='', offset=0, limit=20):
    if chunk:
        if targets_at is not None:
            raise ValueError('Reference targets require an object ID')
        row = _chunk(doc, chunk)
        return dict(chunk=chunk, **_describe(row.structure, find, offset, limit))
    obj = _object(doc, _id(short_id))
    if targets_at is not None:
        refs = [r for r in obj.reference_fields if r.offset == targets_at]
        if len(refs) != 1:
            raise ValueError('Select one decoded reference offset')
        candidates = bnk.compatible_hirc_reference_targets(obj, refs[0], doc.objects)
        if offset < 0 or limit < 1:
            raise ValueError('Invalid page')
        return dict(reference=asdict(refs[0]), total=len(candidates), targets=[
            dict(id=o.object_id, type=o.type_name) for o in candidates[offset:offset + limit]])
    result = _describe(obj.structure, find, offset, limit)
    incoming = [dict(owner=o.object_id, offset=r.offset, role=r.role) for o in doc.objects
                for r in o.reference_fields if r.target_kind == 'hirc' and r.target_id == short_id]
    result.update(id=obj.object_id, object_type=obj.type_name, type_id=obj.type_id,
                  references=[dict(asdict(r), compatible_types=sorted(bnk.compatible_hirc_reference_types(obj, r)))
                              for r in obj.reference_fields[offset:offset + limit]],
                  reference_count=len(obj.reference_fields), incoming=incoming[offset:offset + limit],
                  incoming_count=len(incoming), children_editable=bnk.can_edit_hirc_children(obj))
    if obj.property_bundle:
        result['properties'] = asdict(obj.property_bundle)
    return result


def _fields(owner, values):
    if not isinstance(values, dict) or not values:
        raise ValueError('Supply a map of field paths to values')
    layout = owner.structure
    if not layout or not layout.complete:
        raise ValueError('Cannot edit fields without a complete native layout')
    changes = {}
    for path, value in values.items():
        field = layout.field(path)
        if field is None:
            raise ValueError(f'Unknown Wwise field {path}')
        if isinstance(value, str) and field.enum:
            matches = [k for k, label in field.enum if label == value]
            if len(matches) == 1:
                value = matches[0]
        if not isinstance(value, (str, int, float)) or (
                isinstance(value, float) and not field.storage.startswith('f')):
            raise ValueError(f'Invalid {field.storage} value for {path}')
        changes[path] = value
    return set_wwise_fields(owner.payload, layout, changes)


def _properties(obj, value):
    bundle = obj.property_bundle
    if not bundle or not isinstance(value, dict) or not value or value.keys() - {'values', 'ranges'}:
        raise ValueError('Select an object with a property bundle and supply values or ranges')

    def records(key, cls):
        if key not in value:
            return getattr(bundle, key)
        rows = value[key]
        if not isinstance(rows, list) or any(not isinstance(row, dict) or set(row) != set(cls.__annotations__)
                                             or any(type(v) is not int for v in row.values()) for row in rows):
            raise ValueError(f'Expected native {key} records with integer fields')
        return [cls(**row) for row in rows]

    return bnk.set_property_bundle(obj, records('values', bnk.BnkPropertyValue), records('ranges', bnk.BnkPropertyRange))


def _apply(model, short_id, op, value):
    doc = model.result
    if op == 'create':
        from .playback_graph import build_v140_object
        if doc.bank_version != 140 or not isinstance(value, dict) or set(value) != {'type', 'fields'}:
            raise ValueError('Creation requires a v140 bank and a type and fields object')
        if any(o.object_id == short_id for o in doc.objects):
            raise ValueError('ShortID already in use')
        kind = value['type']
        if type(kind) is not int or not 1 <= kind <= 255 or not isinstance(value['fields'], dict):
            raise ValueError('Invalid HIRC type or fields')
        model.upsert_objects([(kind, short_id, build_v140_object(kind, short_id, value['fields']))])
        return
    if op == 'actions':
        if not isinstance(value, list):
            raise ValueError('Expected a list of Action IDs')
        model.set_event_actions(short_id, [_id(i) for i in value])
        return
    obj = _object(doc, short_id)
    if op == 'fields':
        payload = _fields(obj, value)
    elif op == 'properties':
        payload = _properties(obj, value)
    elif op == 'children':
        if not isinstance(value, list):
            raise ValueError('Expected a list of child IDs')
        payload = bnk.set_hirc_children(obj, [_id(i) for i in value])
    elif op == 'reference':
        if not isinstance(value, dict) or set(value) != {'offset', 'target'} or type(value['offset']) is not int:
            raise ValueError('Supply a decoded offset and target ShortID')
        model.set_reference(short_id, value['offset'], _id(value['target']))
        return
    elif op == 'rename':
        model.rename_object(short_id, _id(value))
        return
    elif op == 'copy':
        short_id = _id(value)
        if any(o.object_id == short_id for o in doc.objects):
            raise ValueError('Copy target ShortID already in use')
        payload = bnk.clone_hirc_payload(obj, short_id)
    elif op == 'delete':
        if value is not None:
            raise ValueError('Delete takes no value')
        owners = {o.object_id for o in doc.objects if o is not obj and any(
            r.target_kind == 'hirc' and r.target_id == short_id for r in o.reference_fields)}
        if owners:
            raise ValueError(f'Object is still referenced by {sorted(owners)}')
        model.delete_objects([short_id])
        return
    else:
        raise ValueError(f'Unknown HIRC edit {op}')
    model.upsert_objects([(obj.type_id, short_id, payload)])


def edit(raw, *, short_id=None, chunk=None, operation='fields', value=None):
    model = bnk.BnkEditModel(bnk.parse_bnk(raw))
    if chunk:
        if operation != 'fields':
            raise ValueError('Settings chunks support field edits only')
        model.set_chunk_payload(chunk, _fields(_chunk(model.result, chunk), value))
    else:
        _apply(model, _id(short_id), operation, value)
    output = bnk.rewrite_soundbank(raw, {}, hirc_payload=model.hirc_payload() if model.hirc_dirty else None,
                                   hirc_source_renames=model.source_renames if model.hirc_dirty else None,
                                   bank_chunk_payloads=model.chunk_payloads, parsed_result=model.result)
    reopened = bnk.parse_bnk(output)
    expected = model.result
    if ([(o.type_id, o.payload) for o in reopened.objects] != [(o.type_id, o.payload) for o in expected.objects]
            or reopened.hirc_trailing != expected.hirc_trailing):
        raise ValueError('Reopened HIRC records differ from the edited graph')
    if [(c.chunk_id, c.payload) for c in reopened.bank_chunks] != [(c.chunk_id, c.payload) for c in expected.bank_chunks]:
        raise ValueError('Reopened settings chunks differ')
    if reopened.didx_entries != expected.didx_entries or bnk.get_data_chunk(raw) != bnk.get_data_chunk(output):
        raise ValueError('Unexpected change in embedded media')
    return output, dict(id=short_id, chunk=chunk, operation=operation, warnings=reopened.warnings)
