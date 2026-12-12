"""Versioned attribute layouts and editable, channel-oriented EFX views."""
from .channels import active_channels, body_of, curve_snapshot
from .editing import enum_values, locate, structural_fields
from .efx_file import EfxAttribute, EfxRecord, PRIMITIVES, schema_for_version
from .expressions import expression_text
from .graph import expression_owner


def descriptor(version, definition):
    kind = definition['FieldType']
    info = dict(type=kind)
    fmt = PRIMITIVES.get(kind)
    if fmt:
        if len(fmt) > 1:
            info['components'] = int(fmt[:-1])
        if fmt[-1] in 'BbHhIi':
            size = {'b': 8, 'h': 16, 'i': 32}[fmt[-1].lower()]
            signed = fmt[-1].islower()
            info.update(minimum=-(1 << (size - 1)) if signed else 0, maximum=(1 << (size - signed)) - 1)
    for key in ('Classname', 'FixedLength', 'ArrayLength', 'IsArray', 'StringEncoding', 'Flag', 'BitNames',
                'CountOf', 'ByteCountOf', 'Switch', 'Description'):
        if key in definition:
            info[key] = definition[key]
    labels = enum_values(version, definition)
    if labels:
        info['enum'] = labels
    return info


def layouts(document, *, attribute=None, struct_name=None, find='', offset=0, limit=20):
    if offset < 0 or limit <= 0:
        raise ValueError('Expected a nonnegative offset and positive limit')
    version = document.version
    schema = schema_for_version(version)
    types = schema['Structs' if struct_name else 'AttributeTypes']
    name = struct_name or attribute
    result = dict(version=document.resource_version, layout_version=version)
    needle = find.casefold()
    if name is None:
        rows = []
        for key, definition in types.items():
            matches = [f['Name'] for f in definition.get('Fields', ()) if needle and needle in f['Name'].casefold()]
            if not matches and needle not in key.casefold():
                continue
            rows.append(dict(name=key, type_id=definition['TypeID'], matching_fields=matches))
        result['types'] = rows[offset:offset + limit]
    else:
        if name not in types:
            raise ValueError(f'Unknown EFX layout {name!r} for version {version}')
        definition = types[name]
        rows = [f for f in definition.get('Fields', ()) if needle in f['Name'].casefold()]
        result.update(name=name, fields={f['Name']: descriptor(version, f) for f in rows[offset:offset + limit]})
        if 'TypeID' in definition:
            result['type_id'] = definition['TypeID']
    result.update(total=len(rows), offset=offset, next_offset=offset + limit if offset + limit < len(rows) else None)
    return result


def field_info(document, path):
    loc = locate(document, path)
    value = loc.value
    if isinstance(value, EfxAttribute):
        return dict(attribute=value.name, type_id=value.type_id, unique_id=value.unique_id)
    if isinstance(value, EfxRecord):
        return dict(record=value.classname)
    if not loc.field:
        return {}
    info = descriptor(loc.document.version, loc.field.definition)
    if isinstance(loc.parent, tuple):
        info['type'] = 'F32' if 'f' in PRIMITIVES[loc.field.definition['FieldType']] else 'S32'
        info.pop('components', None)
    structural = loc.record is not None and loc.field.name in structural_fields(loc.record)
    info['editable'] = not structural and loc.value is not None and (
        loc.field.kind in PRIMITIVES or loc.field.kind == 'String' or
        loc.field.kind == 'Array' and bool(loc.components) and info['type'] in (*PRIMITIVES, 'String'))
    if structural:
        info['constraint'] = 'managed by the owning structure'
    return info


def channel_info(document, path, *, channel=None, material=False, offset=0, limit=20, kind=None):
    if offset < 0 or limit < 1 or channel is not None and channel < 0:
        raise ValueError('Expected nonnegative channel and offset, and a positive limit')
    loc = locate(document, path)
    body = body_of(loc.value)
    fields = body.fields
    result = dict(path=path, record=body.classname)
    if 'clipData' in fields and kind != 'expression':
        clip = body['clipData']
        if not isinstance(clip, EfxRecord) or 'clips' not in clip.fields:
            raise ValueError('Unsupported clip structure')
        native_material = 'mdfProperties' in clip.fields
        if material and not native_material:
            raise ValueError('Selected clip has no material slots')
        if native_material and len(clip['mdfProperties']) != len(clip['clips']):
            raise ValueError('Unresolved material-to-curve mapping')
        rows = curve_snapshot(body)
        if native_material:
            result.update(next_slot=len(rows), indices=clip['indices'])
        else:
            result['capacity'] = len(body['clipBits']) * 32
        result.update(kind='curve', material=native_material)
    elif kind != 'curve' and (material or 'expressionBits' in fields or 'materialExpressions' in fields
                              or 'materialExpressionsList' in fields):
        if not material and 'expressionBits' not in fields:
            material = True
        flat = material and 'materialExpressionsList' in fields
        key = 'materialExpressionsList' if flat else 'materialExpressions' if material else 'expressions'
        if key not in fields:
            raise ValueError('Selected attribute has no matching expression list')
        table = body[key]
        values = table if flat else table['expressions']
        if material:
            targets = list(range(len(values)))
            result.update(next_slot=len(values), indices=body['materialIndices'] if flat else table['indices'],
                          headers={k: body[k] for k in ('materialExpressionCount', 'materialPropertyCount') if k in fields})
        else:
            targets = active_channels(body, 'expressionBits')
            result['capacity'] = len(body['expressionBits']) * 32
        if len(targets) != len(values):
            raise ValueError('Expression channel mapping is unresolved')
        params = expression_owner(document, loc.document).expression_parameters
        rows = [dict(channel=n, formula=expression_text(v, params)) for n, v in zip(targets, values)]
        result.update(kind='expression', material=material)
    else:
        raise ValueError('Select an attribute containing the requested channels')
    result['total'] = len(rows)
    if channel is None:
        result['channels'] = [dict(channel=r['channel'], keys=len(r['keys'])) if 'keys' in r else
                              dict(channel=r['channel'], formula_length=len(r['formula'])) for r in rows[offset:offset + limit]]
        total = len(rows)
    else:
        selected = next((r for r in rows if r['channel'] == channel), None)
        if selected is None:
            raise ValueError(f'Channel {channel} is not active')
        total = len(selected.get('keys', ()))
        if 'keys' in selected:
            selected.update(key_count=total, keys=selected['keys'][offset:offset + limit])
        result['selected'] = selected
    result.update(offset=offset, next_offset=offset + limit if offset + limit < total else None)
    return result
