"""EPV effect-element operations on native PFB models, without a viewer."""
from copy import copy, deepcopy
import uuid

from .graph_copy import copy_graph
from .rsz_data_types import ObjectData
from .rsz_file import RszResourceInfo
from utils.hex_util import guid_le_to_str
from utils.resource_file_utils import normalize_resource_path

ROOT_TYPE = 'via.effect.script.EPVStandardData'


def find_root(rsz, registry=None):
    registry = registry or rsz.type_registry
    roots = [i for i, info in enumerate(rsz.instance_infos)
             if i and (registry.get_type_info(info.type_id) or {}).get('name') == ROOT_TYPE]
    if len(roots) != 1:
        raise ValueError(f'Expected one {ROOT_TYPE}, found {len(roots)}')
    return roots[0]


def find_element(rsz, element_id, position=None):
    array = rsz.parsed_elements[find_root(rsz)]['Elements']
    matches = [(i, item.value) for i, item in enumerate(array.values)
               if item.value and (position is None or i == position)
               and rsz.parsed_elements[item.value]['ID'].value == element_id]
    if len(matches) != 1:
        raise ValueError(f'Element ID {element_id} resolves to {len(matches)} entries; select its array position')
    return matches[0]


def effect_path(value):
    name = normalize_resource_path(value)
    if name.lower().startswith('natives/stm/'):
        name = name[12:]
    base, _, suffix = name.rpartition('.')
    if suffix.isdecimal() and base.lower().endswith('.efx'):
        name = base
    if (not name.lower().endswith('.efx') or ':' in name or '\0' in name
            or any(part in ('', '.', '..') for part in name.split('/'))):
        raise ValueError('Expected a relative .efx resource path')
    return name


def clone_element(rsz, element_id, new_id, *, position=None, rotation=None,
                  rotation_delta=None, keep_guid=False, guid=None, donor=None,
                  effect_resource=None, clear_groups=False, color_enable=None):
    root = find_root(rsz)
    elements = rsz.parsed_elements[root]['Elements']
    if any(rsz.parsed_elements[item.value]['ID'].value == new_id for item in elements.values if item.value):
        raise ValueError(f'Element ID {new_id} already exists')
    origin = donor if donor is not None else rsz
    _, source = find_element(origin, element_id, position)
    if keep_guid and guid is not None:
        raise ValueError('Specify either a new GUID or keep_guid')
    resource = effect_path(effect_resource) if effect_resource is not None else None
    fields = origin.parsed_elements[source]
    if resource and len(fields['v0'].values) != 1:
        raise ValueError('Replacing the effect requires exactly one v0 resource')
    if clear_groups:
        # Drop the selectors before traversing the donor, so the copy has no orphan subgraphs.
        view = copy(origin)
        view.parsed_elements = dict(origin.parsed_elements)
        view.parsed_elements[source] = dict(fields)
        for name in ('GroupInfoList', 'GroupNameParameters'):
            array = deepcopy(fields[name])
            array.values.clear()
            view.parsed_elements[source][name] = array
        origin = view
    copied = copy_graph(origin, rsz, [source], insertion=root)
    instance = copied.roots[0]
    fields = rsz.parsed_elements[instance]
    fields['ID'].value = new_id
    if rotation is not None:
        fields['Rotation'].x, fields['Rotation'].y, fields['Rotation'].z = rotation
    elif rotation_delta is not None:
        for axis, delta in zip(('x', 'y', 'z'), rotation_delta, strict=True):
            setattr(fields['Rotation'], axis, getattr(fields['Rotation'], axis) + delta)
    if not keep_guid:
        raw = (guid or uuid.uuid4()).bytes_le
        fields['GUID'].raw_bytes = raw
        fields['GUID'].guid_str = guid_le_to_str(raw)
    if color_enable is not None:
        fields['ColorEnable'].value = color_enable
    if resource:
        fields['v0'].values[0].value = resource + '\0'
    if resource or donor is not None:
        known = set(rsz._resource_str_map.values())
        for link in fields['v0'].values:
            path = link.value.rstrip('\0')
            if path and path not in known:
                info = RszResourceInfo()
                rsz.resource_infos.append(info)
                rsz.set_resource_string(info, path)
                known.add(path)
    elements.values.append(ObjectData(value=instance, orig_type=elements.orig_type))
    return instance
