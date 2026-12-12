"""Ignore tags and generated joints with index-preserving structural edits."""
from services.resource_edits import edit_array, index, typed_value
from .request_set import IgnoreTag, calc_hash


def tables(doc):
    joints = []
    for i, name in enumerate(doc.auto_generate_joint_descs or []):
        row = {'name': name}
        if doc.layout_version >= 20:
            for key, value in doc.auto_generate_joint_entry_meta[i].items():
                if key not in ('name_hash', 'padding'):
                    row[key] = list(value) if isinstance(value, tuple) else value
        joints.append(row)
    return dict(ignore_tags=[x.tag for x in doc.ignore_tags or []], joints=joints)


def edit_table(doc, table, operation, position, value, source=None):
    if (operation == 'move') != (source is not None):
        raise ValueError('Only move requires --from')
    if operation in ('move', 'delete') and value is not None:
        raise ValueError('A move or deletion takes no value')
    if table == 'ignore_tags':
        tags = list(doc.ignore_tags or [])
        before = list(tags)
        if operation in ('insert', 'set'):
            item = IgnoreTag() if operation == 'insert' else tags[index(position, len(tags))]
            item.tag = typed_value('', value)
            item.hash = calc_hash(item.tag)
            if operation == 'insert':
                edit_array(tags, 'insert', at=position, value=item)
        else:
            edit_array(tags, operation, position, source)
        width = 64 if doc.layout_version >= 27 else 32
        if len(tags) > width:
            raise ValueError('Ignore tags exceed the shape mask width')
        positions = {id(tag): i for i, tag in enumerate(tags)}
        for group in doc.groups:
            for shape in (*group.shapes, *group.extra_shapes):
                mask = shape.info.ignore_tag_bits
                new = mask & ~((1 << len(before)) - 1)
                for i, old in enumerate(before):
                    if mask & (1 << i) and id(old) in positions:
                        new |= 1 << positions[id(old)]
                shape.info.ignore_tag_bits = new
        doc.ignore_tags = tags
        return
    names = list(doc.auto_generate_joint_descs or [])
    meta = doc.auto_generate_joint_entry_meta
    order = list(range(len(names)))
    if operation in ('insert', 'set'):
        if not isinstance(value, dict) or not value:
            raise ValueError('Supply a generated joint object')
        if operation == 'insert':
            if 'name' not in value:
                raise ValueError('New joints require a name')
            defaults = {}
            if doc.layout_version >= 20:
                defaults = dict(parent_index=-1, symmetry_index=-1, quaternion=[0., 0., 0., 1.],
                                position=[0., 0., 0.], scale=[1., 1., 1.], segment_scale=0, padding=0)
            position = index(position, len(names), insert=True)
            for rows, item in ((names, ''), (meta, defaults), (order, None)):
                edit_array(rows, 'insert', position, value=item)
        else:
            position = index(position, len(names))
    else:
        for rows in (names, meta, order):
            edit_array(rows, operation, position, source)
    remapped = {old: i for i, old in enumerate(order) if old is not None}
    for row in meta:
        for field in ('parent_index', 'symmetry_index'):
            old = row.get(field, -1)
            if old >= 0:
                if old not in remapped:
                    raise ValueError(f'Joint still referenced by {field}')
                row[field] = remapped[old]
    if operation in ('insert', 'set'):
        row = meta[position]
        for field, item in value.items():
            if field == 'name':
                names[position] = typed_value('', item)
            elif field in row and field not in ('name_hash', 'padding'):
                previous = row[field]
                new = typed_value(list(previous) if isinstance(previous, tuple) else previous, item)
                if field in ('parent_index', 'symmetry_index') and new != -1:
                    index(new, len(names))
                row[field] = new
            else:
                raise ValueError(f'Unsupported joint field {field}')
    doc.auto_generate_joint_descs = names
    doc.auto_generate_joint_entry_size = 64 if doc.layout_version >= 20 else 8
