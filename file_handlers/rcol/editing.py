"""Native request-set authoring shared by command-line and GUI consumers."""
from copy import deepcopy
import uuid

from file_handlers.rsz.graph_copy import copy_graph
from .request_set import RequestSet


def request_slot(rcol, position):
    info = rcol.request_sets[position].info
    return position if rcol.layout_version < 25 else info.request_set_userdata_index


def shape_slots(rcol, info):
    group = rcol.groups[info.group_index]
    if rcol.layout_version < 25:
        return [s.info.user_data_index + info.shape_offset for s in group.shapes]
    start = info.group_userdata_index_start
    return list(range(start, start + len(group.shapes)))


def instance_at(rcol, slot):
    if not 0 <= slot < len(rcol.rsz.object_table):
        raise ValueError(f'Invalid RCOL object slot {slot}')
    return rcol.rsz.object_table[slot]


def _capture_slots(rcol):
    """Resolve request and shape roots before any group topology changes."""
    used, roots, shapes, inactive = set(), [], {}, {}

    def claim(slot):
        if slot in used:
            raise ValueError(f'RCOL slot {slot} has multiple owners')
        used.add(slot)
        return instance_at(rcol, slot)

    for i, request in enumerate(rcol.request_sets):
        roots.append(claim(request_slot(rcol, i)))
        shapes[i] = [claim(slot) for slot in shape_slots(rcol, request.info)]
    if rcol.layout_version < 25:
        attached = {r.info.group_index for r in rcol.request_sets}
        for i, group in enumerate(rcol.groups):
            if i not in attached:
                inactive[i] = [claim(s.info.user_data_index) for s in group.shapes]
    extras = [value for slot, value in enumerate(rcol.rsz.object_table) if slot not in used]
    return roots, shapes, inactive, extras


def _rebind_slots(rcol, roots, shapes, inactive, extras):
    table = list(roots)
    for group_idx, group in enumerate(rcol.groups):
        base = len(table)
        if rcol.layout_version < 25:
            for i, shape in enumerate(group.shapes):
                shape.info.user_data_index = base + i
        if group_idx in inactive:
            table.extend(inactive[group_idx])
        for i, request in enumerate(rcol.request_sets):
            info = request.info
            if info.group_index != group_idx:
                continue
            if len(shapes[i]) != len(group.shapes):
                raise ValueError('Shape root count differs from group geometry')
            if rcol.layout_version < 25:
                info.shape_offset = len(table) - base
            else:
                info.request_set_userdata_index = i
                info.group_userdata_index_start = len(table)
            table.extend(shapes[i])
    rcol.rsz.object_table[:] = table + extras
    for r in rcol.request_sets:
        r.shape_userdata = [x for x in r.shape_userdata if isinstance(x, (bytes, bytearray))]
    rcol.setup_references(rcol.layout_version)


def detach_group(rcol, position, name):
    """Give one request private geometry while retaining its effective RSZ roots."""
    if not name or '\0' in name:
        raise ValueError('Expected a nonempty group name')
    request = rcol.request_sets[position]
    old = request.info.group_index
    if not any(r is not request and r.info.group_index == old for r in rcol.request_sets):
        raise ValueError('The selected request already owns this group exclusively')
    original = _capture_slots(rcol)
    group = deepcopy(rcol.groups[old])
    group.info.guid = uuid.uuid4().bytes_le
    group.info.name = name
    for shape in [*group.shapes, *group.extra_shapes]:
        shape.info.guid = uuid.uuid4().bytes_le
    request.info.group_index = len(rcol.groups)
    rcol.groups.append(group)
    _rebind_slots(rcol, *original)
    return request.info.group_index


def edit_requests(rcol, position, *, remove=False, to=None, group=None):
    """Reorder or unlink slots. Instance IDs remain stable for external and shared references."""
    from services.resource_edits import index
    roots, shapes, inactive, extras = _capture_slots(rcol)
    rows = [(req, roots[i], shapes[i]) for i, req in enumerate(rcol.request_sets)]
    request, _, owned = rows[position]
    old = request.info.group_index
    if remove:
        rows.pop(position)
    elif to is not None:
        index(to, len(rows))
        rows.insert(to, rows.pop(position))
    elif group is not None:
        new = rcol.groups[index(group, len(rcol.groups))]
        if len(new.shapes) != len(owned):
            raise ValueError('Reassigning a request requires matching shape counts')
        request.info.group_index = group
        inactive.pop(group, None)
    else:
        raise ValueError('Expected a request operation')
    if rcol.layout_version < 25 and not any(r.info.group_index == old for r, _, _ in rows):
        inactive[old] = owned
    rcol.request_sets[:] = [r for r, _, _ in rows]
    for i, r in enumerate(rcol.request_sets):
        r.index = i
    _rebind_slots(rcol, [root for _, root, _ in rows], {i: row[2] for i, row in enumerate(rows)}, inactive, extras)


def delete_group(rcol, position):
    if len(rcol.groups) < 2 or any(r.info.group_index == position for r in rcol.request_sets):
        raise ValueError('Cannot remove a referenced or final group')
    roots, shapes, inactive, extras = _capture_slots(rcol)
    del rcol.groups[position]
    inactive = {i - int(i > position): values for i, values in inactive.items() if i != position}
    for request in rcol.request_sets:
        if request.info.group_index > position:
            request.info.group_index -= 1
    _rebind_slots(rcol, roots, shapes, inactive, extras)


def edit_shape_list(rcol, group_index, operation, source, *, at=None, name=None, klass=None, mirror=False):
    """Keep each request's shape userdata aligned to the same geometry permutation."""
    from services.resource_edits import index
    group = rcol.groups[index(group_index, len(rcol.groups))]
    if mirror and rcol.layout_version < 25:
        raise ValueError('Mirror shapes require RCOL 25+')
    geometry = group.extra_shapes if mirror else group.shapes
    if operation != 'add':
        position = index(source, len(geometry))
    roots, shapes, inactive, extras = _capture_slots(rcol)
    affected = [i for i, r in enumerate(rcol.request_sets) if r.info.group_index == group_index]
    bindings = [shapes[i] for i in affected]
    if group_index in inactive:
        bindings.append(inactive[group_index])
    if mirror:
        bindings = []
    if operation in ('add', 'copy'):
        target = index(at, len(geometry), insert=True)
        if operation == 'add':
            from .rcol_structures import RcolShape
            from .shape_types import ShapeType, create_shape
            clone = RcolShape()
            clone.info.shape_type = ShapeType.Sphere
            clone.shape = create_shape(ShapeType.Sphere)
            if not klass and bindings:
                raise ValueError('Supply --class for the new shape userdata')
            if klass and not bindings:
                raise ValueError('No userdata owner for this shape')
            if klass:
                from file_handlers.rsz.authoring import _defaults
                donor = _defaults(rcol.rsz.type_registry, klass)
        else:
            clone = deepcopy(geometry[position])
        clone.info.guid = uuid.uuid4().bytes_le
        if name is not None:
            if not name or '\0' in name:
                raise ValueError('Expected a nonempty shape name')
            clone.info.name = name
        geometry.insert(target, clone)
        for row in bindings:
            if operation == 'add':
                row.insert(target, copy_graph(donor, rcol.rsz, [1]).roots[0])
            else:
                root = row[position]
                row.insert(target, copy_graph(rcol.rsz, rcol.rsz, [root]).roots[0] if root else 0)
    elif operation == 'delete':
        for row in [geometry, *bindings]:
            del row[position]
    elif operation == 'move':
        target = index(at, len(geometry))
        for row in [geometry, *bindings]:
            row.insert(target, row.pop(position))
    else:
        raise ValueError(f'Unknown shape operation {operation}')
    _rebind_slots(rcol, roots, shapes, inactive, extras)
    return affected


def insert_request_root(rcol, index, instance):
    """Insert an object-table root, preserving every effective shape binding."""
    if not 0 <= index <= len(rcol.rsz.object_table):
        raise ValueError('Request root insertion is outside the object table')
    legacy = []
    if rcol.layout_version < 25:
        for request in rcol.request_sets:
            group = rcol.groups[request.info.group_index]
            if group.shapes:
                base = min(shape.info.user_data_index for shape in group.shapes)
                legacy.append((request, base, base + request.info.shape_offset))
    rcol.rsz.object_table.insert(index, instance)
    if rcol.layout_version < 25:
        for group in rcol.groups:
            for shape in group.shapes:
                if shape.info.user_data_index >= index:
                    shape.info.user_data_index += 1
        for request, base, start in legacy:
            if base < index <= start:
                request.info.shape_offset += 1
    else:
        for request in rcol.request_sets:
            if request.info.request_set_userdata_index >= index:
                request.info.request_set_userdata_index += 1
            if request.info.group_userdata_index_start >= index:
                request.info.group_userdata_index_start += 1


def clone_request_set(rcol, template_index, name, *, field0=None):
    """Copy request/shape userdata independently, retaining the native shape group."""
    if not 0 <= template_index < len(rcol.request_sets):
        raise ValueError('Request template index is outside the table')
    template = rcol.request_sets[template_index]
    group = rcol.groups[template.info.group_index]
    native = rcol.rsz
    used = {request.info.field0 for request in rcol.request_sets}
    field0 = max(used, default=-1) + 1 if field0 is None else field0
    identity = max((request.info.id for request in rcol.request_sets), default=-1) + 1
    if type(field0) is not int or not 0 <= field0 <= 0xFFFFFFFF or field0 in used:
        raise ValueError('New field0 must be an unused unsigned 32-bit hit reference')
    if identity > 0xFFFFFFFF:
        raise ValueError('Request identities are exhausted')
    root_slot = request_slot(rcol, template_index)
    bases = [shape.info.user_data_index for shape in group.shapes]
    if rcol.layout_version < 25:
        shape_slots = list(range(min(bases) + template.info.shape_offset,
                                 max(bases) + template.info.shape_offset + 1)) if bases else []
    else:
        start = template.info.group_userdata_index_start
        shape_slots = list(range(start, start + len(group.shapes)))
    slots = [root_slot, *shape_slots]
    if any(not 0 <= slot < len(native.object_table) for slot in slots):
        raise ValueError('Request userdata references an invalid object slot')
    roots = [native.object_table[slot] for slot in slots]
    if any(not root for root in roots):
        raise ValueError('Request template has a null userdata root')
    copied = copy_graph(native, native, roots)
    request = RequestSet(len(rcol.request_sets), deepcopy(template.info))
    request.info.id = request.info.request_set_index = identity
    request.info.field0 = field0
    request.info.name = name
    request.instance = copied.roots[0]
    request.group = group
    request.shape_userdata = [deepcopy(item) for item in template.shape_userdata if isinstance(item, (bytes, bytearray))]
    fields = native.parsed_elements[request.instance]
    if 'Name' in fields:
        fields['Name'].value = name
    if rcol.layout_version < 25:
        insert_request_root(rcol, request.index, request.instance)
        request.info.shape_offset = (len(native.object_table) - min(shape.info.user_data_index for shape in group.shapes)
                                     if group.shapes else 0)
    else:
        request.info.request_set_userdata_index = len(native.object_table)
        native.object_table.append(request.instance)
        request.info.group_userdata_index_start = len(native.object_table)
    native.object_table.extend(copied.roots[1:])
    rcol.request_sets.append(request)
    rcol.setup_references(rcol.layout_version)
    return request.index


def resolve_requests(rcol):
    """Snapshot requests and their complete graphs independently of instance IDs."""
    from file_handlers.rsz.inspection import graph_value
    native, result = rcol.rsz, {}
    for index, request in enumerate(rcol.request_sets):
        group = rcol.groups[request.info.group_index]
        root = request_slot(rcol, index)
        shapes = []
        for slot, shape in zip(shape_slots(rcol, request.info), group.shapes):
            shapes.append((str(shape.info.guid), graph_value(native, instance_at(rcol, slot))))
        if request.info.id in result:
            raise ValueError(f'Duplicate request authoring ID: {request.info.id}')
        result[request.info.id] = {
            'name': request.info.name, 'field0': request.info.field0, 'group': str(group.info.guid),
            'root': graph_value(native, instance_at(rcol, root)), 'shapes': shapes}
    return result
