"""Describe the native type and graph constraints used for RSZ authoring."""
from .authoring import locate
from .effect_inspection import _element_type
from .inspection import field_record, type_name
from .rsz_data_types import ArrayData, StructData, ObjectData, UserDataData
from .rsz_instance_operations import RszInstanceOperations
from .utils.rsz_field_utils import INTEGER_BOUNDS, VALUE_COMPONENTS, is_type_assignable


def _reference_type(field):
    cls = field.element_class if isinstance(field, ArrayData) else type(field)
    if cls not in (ObjectData, UserDataData):
        return None
    return 'userdata' if cls is UserDataData else 'object'


def describe(doc, field, enums):
    name = type(field).__name__
    native = getattr(field, 'orig_type', '') or ''
    if isinstance(field, (ArrayData, StructData)):
        record = dict(type=name, count=len(field.values), native_type=native, element_type=_element_type(native),
                      operations=['insert', 'copy', 'move', 'delete'])
        if isinstance(field, ArrayData) and field.element_class:
            record['element_class'] = field.element_class.__name__
            if record['element_class'] == 'RawBytesData':
                record['operations'].remove('insert')
        if field.values:
            record['index_range'] = [0, len(field.values) - 1]
        record['insert_range'] = [0, len(field.values)]
    else:
        record = field_record(field, doc.type_registry, enums)
        record['operations'] = ['set']
    reference = _reference_type(field)
    if reference:
        record.update(reference_kind=reference, expected_type=_element_type(native), nullable=True,
                      target_range=[0, len(doc.instance_infos) - 1])
        if not isinstance(field, ArrayData):
            record['operations'] = ['link']
            if field.value:
                if not 0 < field.value < len(doc.instance_infos):
                    raise ValueError(f'Invalid RSZ reference {field.value}')
                record['target_type'] = type_name(doc, field.value)
                if reference == 'object' and field.value not in doc._rsz_userdata_set:
                    record['operations'].append('copy')
        if reference == 'object':
            record['operations'].extend(['new', 'import'])
    elif name in INTEGER_BOUNDS:
        record['minimum'], record['maximum'] = INTEGER_BOUNDS[name]
    elif name == 'BoolData':
        record['choices'] = [False, True]
    elif name in ('F32Data', 'F64Data'):
        record['finite'] = True
    elif name in VALUE_COMPONENTS:
        record['components'] = list(VALUE_COMPONENTS[name])
        if name == 'ColorData':
            record.update(minimum=0, maximum=255)
        elif name.startswith('Uint'):
            record.update(minimum=0, maximum=0xFFFFFFFF)
        elif name.startswith('Int') or name == 'RangeIData':
            record.update(minimum=-0x80000000, maximum=0x7FFFFFFF)
        else:
            record['finite'] = True
    elif name in ('Mat4Data', 'OBBData'):
        record.update(length=len(field.values), finite=True)
    elif name in ('GuidData', 'GameObjectRefData'):
        record['format'] = 'uuid'
    elif name == 'RawBytesData':
        record.update(format='hex', byte_length=field.field_size)
    elif name in ('AABBData', 'CapsuleData', 'AreaData', 'AreaDataOld'):
        record.update(required=list(record['value']), finite=True)
    elif name not in ('StringData', 'RuntimeTypeData', 'ResourceData') and not isinstance(field, dict):
        record['operations'] = []
    return record


def graph(doc, instance):
    if not 0 < instance < len(doc.instance_infos):
        raise ValueError(f'Unknown instance {instance}')
    for owner, field, ref, pos in RszInstanceOperations.iter_instance_references(doc.parsed_elements):
        if instance not in (owner, ref.value):
            continue
        if not 0 <= ref.value < len(doc.instance_infos):
            raise ValueError(f'Invalid RSZ reference {owner}.{field} -> {ref.value}')
        yield dict(owner=owner, owner_type=type_name(doc, owner), path=field if pos is None else f'{field}/{pos}',
                   target=ref.value, target_type=type_name(doc, ref.value) if ref.value else None,
                   kind=_reference_type(ref), expected_type=_element_type(ref.orig_type or ''))


def targets(doc, instance, path, donor=None):
    _, _, field = locate(doc, instance, path)
    kind = _reference_type(field)
    if kind is None:
        raise ValueError('Expected an object or userdata reference field or array')
    if donor is not None and kind != 'object':
        raise ValueError('Only object graphs can be imported')
    expected = _element_type(field.orig_type or '')
    other = donor if donor is not None else doc
    for i in range(1, len(other.instance_infos)):
        external = i in other._rsz_userdata_set
        if kind == 'userdata' and not external or donor is not None and external:
            continue
        actual = type_name(other, i)
        if is_type_assignable(doc.type_registry, actual, expected):
            yield dict(instance=i, class_name=actual, userdata=external)


def types(registry, *, find='', base=None, klass=None):
    needle = find.casefold()
    for key, desc in registry.registry.items():
        if not isinstance(desc, dict) or not desc.get('name'):
            continue
        name = desc['name']
        if klass and klass != name:
            continue
        fields = desc.get('fields', ())
        matched = [f['name'] for f in fields if needle and needle in f.get('name', '').casefold()]
        if needle and needle not in name.casefold() and not matched:
            continue
        if base and not is_type_assignable(registry, name, base):
            continue
        row = dict(name=name, type_id=key, parent=desc.get('parent'), matching_fields=matched)
        if klass:
            row.update(crc=desc.get('crc'), parents=registry.getTypeParents(name),
                       fields=[{k: v for k, v in f.items() if not k.startswith('_')} for f in fields])
        yield row
