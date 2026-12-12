"""Typed RSZ field and object graph operations on the editor's parsed containers."""
from copy import copy, deepcopy

from services.resource_edits import index, parts, verify_values
from utils.enum_manager import registry_enums
from .effect_inspection import _element_type
from .graph_copy import copy_graph
from .inspection import scalar, type_name
from .rsz_data_types import ArrayData, StructData, ObjectData, UserDataData
from .rsz_file import RszFile, RszInstanceInfo, RszResourceInfo
from .rsz_instance_operations import RszInstanceOperations
from .utils.rsz_field_utils import (coerce_field_value, new_collection_element, create_field_value_from_definition,
                                    validate_reference_type, INTEGER_BOUNDS)


def snapshot(doc):
    return {
        'objects': list(doc.object_table),
        'resources': list(doc._resource_str_map.values()),
        'userdata': {str(i): doc.get_rsz_userdata_string(item) for i, item in doc._rsz_userdata_dict.items()},
        'instances': {str(i): {'class': type_name(doc, i),
                               'fields': {k: scalar(v) for k, v in doc.parsed_elements.get(i, {}).items()}}
                      for i in range(1, len(doc.instance_infos))},
    }


def verify(doc):
    for owner, key, ref, _ in RszInstanceOperations.iter_instance_references(doc.parsed_elements):
        if not 0 <= ref.value < len(doc.instance_infos):
            raise ValueError(f'Dangling reference {owner}.{key} -> {ref.value}')
    if any(i < 0 or i >= len(doc.instance_infos) for i in doc.object_table):
        raise ValueError('Invalid RSZ object table')
    expected = snapshot(doc)
    raw = doc.build_validated()
    check = RszFile()
    check.type_registry, check.game_version, check.filepath = doc.type_registry, doc.game_version, doc.filepath
    if doc.header is None:
        check.read_headless(raw, validate_type_registry=True)
    else:
        check.read(raw, validate_type_registry=True)
    verify_values(expected, snapshot(check))
    return raw


def locate(doc, owner, path):
    if owner <= 0 or owner not in doc.parsed_elements:
        raise ValueError(f'Unknown instance {owner}')
    value = doc.parsed_elements[owner]
    parent, key = None, None
    for name in parts(path):
        if isinstance(value, (ArrayData, StructData)):
            parent = value.values
            key = index(name, len(parent))
        elif isinstance(value, dict) and name in value:
            parent, key = value, name
        else:
            raise ValueError(f'Unknown RSZ path {owner}.{path}')
        value = parent[key]
    return parent, key, value


def _defaults(registry, name):
    description, type_id = registry.find_type_by_name(name)
    if not description:
        raise ValueError(f'Unknown RSZ type {name}')
    info = RszInstanceInfo()
    info.type_id = type_id
    info.crc = int(description['crc'], 16)
    graph = RszFile()
    graph.type_registry = registry
    graph.instance_infos = [RszInstanceInfo(), info]
    graph.parsed_elements = {0: {}, 1: {f['name']: create_field_value_from_definition(f)[1]
                                       for f in description['fields']}}
    return graph


def _options(doc, label):
    return dict(instance_infos=doc.instance_infos, registry=doc.type_registry, label=label,
                userdata_strings={i: doc.get_rsz_userdata_string(item)
                                  for i, item in doc._rsz_userdata_dict.items()})


def _typed(doc, field, value, label, reference=False):
    if type(field).__name__ in INTEGER_BOUNDS and isinstance(value, str) and getattr(field, 'orig_type', ''):
        members = registry_enums(doc.type_registry.json_path).get(field.orig_type, ())
        matches = {v['value'] for v in members if v['name'].casefold() == value.casefold()}
        if len(matches) == 1:
            value, = matches
            if type(field).__name__ == 'U32Data':
                value &= 0xffffffff
            elif type(field).__name__ == 'S32Data' and 0x80000000 <= value <= 0xffffffff:
                value -= 1 << 32
    return coerce_field_value(field, value, **_options(doc, label), allow_references=reference)


def _add_resources(doc, known):
    if doc.header is None:
        return
    for name in doc.get_resources_dynamically():
        if name not in known:
            info = RszResourceInfo()
            info.string_offset = info.reserved = 0
            doc.resource_infos.append(info)
            doc.set_resource_string(info, name)
            known.add(name)


def change(doc, op, owner, path, *, value=None, at=None, source=None, donor=None, class_name=None):
    parent, key, field = locate(doc, owner, path)
    if parent is None:
        raise ValueError('Expected an RSZ field path')
    result = {'instance': owner, 'path': path}
    known = set(doc._resource_str_map.values()) | set(doc.get_resources_dynamically())
    collection = isinstance(field, (ArrayData, StructData))
    if op in ('set', 'link'):
        if op == 'link' and not isinstance(field, (ObjectData, UserDataData)):
            raise ValueError('Expected a reference field or element')
        if isinstance(field, (ObjectData, UserDataData)) and op != 'link':
            raise ValueError('Use link for an object reference')
        if op == 'link':
            field = deepcopy(field)
            field.orig_type = _element_type(field.orig_type)
        parent[key] = _typed(doc, field, value, path, op == 'link')
    elif op in ('copy', 'import', 'new'):
        is_array = isinstance(field, ArrayData) and field.element_class is ObjectData
        if op == 'copy' and collection and not is_array:
            items = field.values
            items.insert(index(at, len(items), insert=True), deepcopy(items[index(source, len(items))]))
        else:
            if not is_array and not isinstance(field, ObjectData):
                raise ValueError('Expected an object reference or an object array')
            if is_array:
                pos = index(at, len(field.values), insert=True)
            elif at is not None or op == 'copy' and source is not None:
                raise ValueError('An index requires an array')
            if op == 'new':
                if not isinstance(value, dict):
                    raise ValueError('New object fields must be a JSON object')
                donor, source = _defaults(doc.type_registry, class_name), 1
                fields = donor.parsed_elements[1]
                for name, item in value.items():
                    if name not in fields:
                        raise ValueError(f'Unknown field {class_name}.{name}')
                    fields[name] = _typed(doc, fields[name], item, name)
            elif op == 'copy':
                donor = doc
                source = field.values[index(source, len(field.values))].value if is_array else field.value
            if (source is None or not 0 < source < len(donor.instance_infos)
                    or source in donor._rsz_userdata_set):
                raise ValueError('Expected a non-null object graph root')
            validate_reference_type(donor.type_registry, donor.instance_infos, _element_type(field.orig_type), source)
            copied = copy_graph(donor, doc, [source], insertion=owner)
            result.update(instance=copied.shifted[owner], inserted=copied.roots[0], copied=len(copied.instances))
            if is_array:
                field.values.insert(pos, ObjectData(copied.roots[0], field.orig_type))
            else:
                field.value = copied.roots[0]
    else:
        if not collection:
            raise ValueError('Expected a collection')
        items = field.values
        if op == 'insert':
            pos = index(at, len(items), insert=True)
            template = field
            if isinstance(field, ArrayData) and field.element_class in (ObjectData, UserDataData):
                template = copy(field)
                template.orig_type = _element_type(field.orig_type)
            item = new_collection_element(template, value, **_options(doc, path), allow_references=True)
            items.insert(pos, item)
        elif op == 'move':
            before = index(source, len(items))
            after = index(at, len(items))
            items.insert(after, items.pop(before))
        elif op == 'delete':
            del items[index(at, len(items))]
        else:
            raise ValueError(f'Unknown RSZ operation {op}')
    _add_resources(doc, known)
    return result
