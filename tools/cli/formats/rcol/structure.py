"""Verified group, shape topology and per-request userdata edits."""
from pathlib import Path

from file_handlers.rcol.editing import (delete_group, detach_group, edit_requests, edit_shape_list, instance_at, request_slot,
                                        resolve_requests, shape_slots)
from file_handlers.rsz.authoring import change, snapshot
from file_handlers.rcol.auxiliary import edit_table, tables
from services.resource_edits import index, json_value, typed_value, verify_values
from tools.cli.runtime import EditResult, MHR_REGISTRY, integer, mutation_parser
from . import selection
from .shape import _read, describe


def register(commands):
    sub = mutation_parser(commands, 'table-edit', 'Edit ignore tags or generated joints and reindex references')
    sub.add_argument('--registry', type=Path, default=MHR_REGISTRY)
    sub.add_argument('--table', choices=('ignore_tags', 'joints'), required=True)
    sub.add_argument('--operation', choices=('set', 'insert', 'delete', 'move'), required=True)
    sub.add_argument('--index', type=integer, required=True)
    sub.add_argument('--from', dest='from_index', type=integer)
    sub.add_argument('--value', type=json_value)
    sub.set_defaults(run=run, extra_inputs=lambda a: (a.registry,))
    for name, description in [
        ('request-delete', 'Unlink one request and its shape slots without renumbering authoring IDs'),
        ('request-move', 'Reorder a request and its native userdata slots'),
        ('request-info', 'Edit request metadata or assign a group with matching shape count'),
        ('group-add', 'Append an empty shape group'),
        ('group-delete', 'Remove an unused group and remap group indices'),
        ('group-edit', 'Edit group name, layer index or mask bits'),
        ('group-detach', 'Give a selected request private geometry from a shared group'),
        ('shape-add', 'Add a sphere with independent typed userdata or a mirrored sphere'),
        ('shape-copy', 'Duplicate geometry and its per-request shape userdata'),
        ('shape-move', 'Reorder group geometry and its per-request shape userdata'),
        ('shape-delete', 'Remove geometry and its per-request shape slots'),
        ('userdata-edit', 'Edit a typed RSZ field, array or reference under one request or shape'),
    ]:
        sub = mutation_parser(commands, name, description)
        sub.add_argument('--registry', type=Path, default=MHR_REGISTRY)
        sub.set_defaults(run=run, extra_inputs=lambda a: (a.registry,))
        if name in ('group-add', 'group-delete', 'group-edit'):
            if name == 'group-add':
                sub.add_argument('--name', required=True)
            else:
                sub.add_argument('--group', type=integer, required=True)
                if name == 'group-edit':
                    sub.add_argument('--value', type=json_value, required=True, help='JSON name, layer_index, mask_bits')
        elif name.startswith('shape-'):
            sub.add_argument('--group', type=integer, required=True)
            sub.add_argument('--mirror', action='store_true', help='target the mirror table on RCOL 25+')
            if name != 'shape-add':
                sub.add_argument('--shape', type=integer, required=True, help='zero-based shape index')
            else:
                sub.add_argument('--name', required=True)
                sub.add_argument('--class', dest='klass', help='RSZ type required when new shape slots are allocated')
            if name != 'shape-delete':
                sub.add_argument('--to', type=integer, required=name == 'shape-move', help='new position')
            if name == 'shape-copy':
                sub.add_argument('--name', help='name for the copy')
        else:
            selection.configure(sub, required=True)
            if name == 'group-detach':
                sub.add_argument('--name', required=True)
            elif name == 'request-info':
                sub.add_argument('--value', type=json_value, required=True, help='JSON name, key_name, status, group_index')
            elif name == 'request-move':
                sub.add_argument('--to', type=integer, required=True)
            elif name == 'userdata-edit':
                sub.add_argument('--shape', type=integer, help='select this shape userdata instead of the request root')
                sub.add_argument('--path', required=True, help='RSZ field path within the selected userdata')
                sub.add_argument('--operation', default='set',
                                 choices=('set', 'insert', 'link', 'delete', 'move', 'copy', 'new'))
                sub.add_argument('--value', type=json_value)
                sub.add_argument('--class', dest='klass')
                sub.add_argument('--item', type=integer, help='array position')
                sub.add_argument('--from', dest='from_index', type=integer)


def userdata_root(doc, position, shape):
    if shape is None:
        slot = request_slot(doc, position)
    else:
        slots = shape_slots(doc, doc.request_sets[position].info)
        slot = slots[index(shape, len(slots))]
    return instance_at(doc, slot)


def _snapshot(doc):
    return dict(requests=resolve_requests(doc), objects=snapshot(doc.rsz), **tables(doc),
                order=[(r.info.id, r.info.key_name, r.info.status, r.info.group_index) for r in doc.request_sets], groups=[
        dict(name=group.info.name, guid=group.info.guid, layer_index=group.info.layer_index,
             mask_bits=group.info.mask_bits, mirror_count=len(group.extra_shapes), shapes=[
            dict(name=s.info.name, guid=s.info.guid, **describe(s)) for s in (*group.shapes, *group.extra_shapes)])
        for group in doc.groups])


def verified(args, handler, details):
    expected = _snapshot(handler.rcol)
    raw = bytes(handler.rebuild())
    check = _read(args, raw)
    verify_values(expected, _snapshot(check.rcol))
    if check.rebuild() != raw:
        raise ValueError('RCOL candidate is not stable on reopen')
    return EditResult(raw, details)


def run(args):
    handler = _read(args, args.source.read_bytes())
    doc = handler.rcol
    if args.command == 'table-edit':
        edit_table(doc, args.table, args.operation, args.index, args.value, args.from_index)
        return verified(args, handler, dict(table=args.table, index=args.index, operation=args.operation))
    if args.command == 'userdata-edit':
        i = selection.resolve(doc, args)
        root = userdata_root(doc, i, args.shape)
        op = args.operation
        if op in ('delete', 'move') and args.item is None:
            raise ValueError('Supply --item for delete or move')
        if op == 'new' and not args.klass:
            raise ValueError('Supply --class for new')
        if op in ('set', 'insert', 'link') and args.value is None:
            raise ValueError('Supply --value for set, insert or link')
        if args.item is not None and op in ('set', 'link') or args.from_index is not None and op not in ('copy', 'move'):
            raise ValueError('Unexpected array selector')
        if args.klass and op != 'new' or args.value is not None and op in ('copy', 'move', 'delete'):
            raise ValueError('Unexpected value or class for this operation')
        value = {} if op == 'new' and args.value is None else args.value
        result = change(doc.rsz, op, root, args.path, value=value, source=args.from_index, at=args.item,
                        class_name=args.klass)
        result.update(request=i, shape=args.shape)
        return verified(args, handler, result)
    before = resolve_requests(doc)
    if args.command.startswith('request-'):
        i = selection.resolve(doc, args)
        req = doc.request_sets[i]
        if args.command == 'request-info':
            _assign(req.info, args.value, {'name', 'key_name', 'status', 'group_index'}, doc, i)
        else:
            edit_requests(doc, i, remove=args.command == 'request-delete', to=getattr(args, 'to', None))
        after = resolve_requests(doc)
        for identity, item in before.items():
            if identity != req.info.id and after.get(identity) != item:
                raise ValueError(f'Changed unrelated request {identity}')
        return verified(args, handler, dict(index=i, id=req.info.id, request_count=len(doc.request_sets)))
    if args.command == 'group-add':
        import uuid
        from file_handlers.rcol.rcol_structures import RcolGroup
        group = len(doc.groups)
        new = RcolGroup()
        if not args.name:
            raise ValueError('Expected a group name')
        new.info.name = typed_value('', args.name)
        new.info.guid = uuid.uuid4().bytes_le
        new.info.layer_guid = bytes(16)
        new.info.mask_guids = []
        doc.groups.append(new)
        affected = []
    elif args.command in ('group-delete', 'group-edit'):
        group = index(args.group, len(doc.groups))
        if args.command == 'group-delete':
            delete_group(doc, group)
            verify_values(before, resolve_requests(doc))
            return verified(args, handler, dict(group=group, group_count=len(doc.groups)))
        _assign(doc.groups[group].info, args.value, {'name', 'layer_index', 'mask_bits'})
        affected = [i for i, r in enumerate(doc.request_sets) if r.info.group_index == group]
    elif args.command == 'group-detach':
        i = selection.resolve(doc, args)
        group = detach_group(doc, i, args.name)
        affected = [i]
    else:
        group = args.group
        affected = edit_shape_list(doc, group, args.command.removeprefix('shape-'), getattr(args, 'shape', None),
                                   at=getattr(args, 'to', None), name=getattr(args, 'name', None),
                                   klass=getattr(args, 'klass', None), mirror=args.mirror)
    after = resolve_requests(doc)
    for i, request in enumerate(doc.request_sets):
        key = request.info.id
        if i not in affected and before[key] != after[key]:
            raise ValueError(f'Changed unrelated request {key}')
        if before[key]['root'] != after[key]['root']:
            raise ValueError(f'Changed request {key} userdata')
    return verified(args, handler, dict(group=group, request_indices=affected, shapes=len(doc.groups[group].shapes)))


def _assign(target, fields, allowed, doc=None, position=None):
    if not isinstance(fields, dict) or not fields or fields.keys() - allowed:
        raise ValueError('Expected one or more of ' + ', '.join(sorted(allowed)))
    for key, new in fields.items():
        value = typed_value(getattr(target, key), new)
        if key == 'group_index':
            edit_requests(doc, position, group=value)
        else:
            setattr(target, key, value)
