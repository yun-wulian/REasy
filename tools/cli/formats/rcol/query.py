"""Resolve RCOL request IDs through their native object-table slots."""
from file_handlers.rcol.rcol_handler import RcolHandler
from file_handlers.rcol.editing import instance_at, request_slot, shape_slots
from file_handlers.rsz.inspection import fields_record
from utils.hex_util import guid_le_to_str
from .selection import select
from .shape import describe
from file_handlers.rcol.auxiliary import tables


def run(args):
    handler = RcolHandler()
    handler.filepath = str(args.source)
    handler.init_type_registry(str(args.registry))
    handler.read(args.source.read_bytes())
    rcol, rows, enums = handler.rcol, [], {}
    for index in select(rcol, args):
        request = rcol.request_sets[index]
        info = request.info
        group = rcol.groups[info.group_index]
        slot = request_slot(rcol, index)
        root = instance_at(rcol, slot)
        shapes = []
        for shape, shape_slot in zip(group.shapes, shape_slots(rcol, info)):
            instance = instance_at(rcol, shape_slot)
            item = dict(name=shape.info.name, guid=guid_le_to_str(shape.info.guid), slot=shape_slot,
                        instance=instance, **describe(shape))
            if args.userdata:
                item['fields'] = fields_record(rcol.rsz.parsed_elements[instance], rcol.rsz.type_registry, enums)
            shapes.append(item)
        rows.append({'index': index, 'id': info.id, 'field0': info.field0, 'name': info.name,
                     'group_index': info.group_index, 'group_name': group.info.name,
                     'shape_offset': info.shape_offset, 'key_name': info.key_name, 'status': info.status,
                     'slot': slot, 'instance': root,
                     'fields': fields_record(rcol.rsz.parsed_elements[root], rcol.rsz.type_registry, enums),
                     'shapes': shapes})
    groups = [dict(index=i, name=g.info.name, layer_index=g.info.layer_index, mask_bits=g.info.mask_bits,
                   shape_count=len(g.shapes), mirrors=[dict(name=s.info.name, **describe(s)) for s in g.extra_shapes])
              for i, g in enumerate(rcol.groups)]
    return dict(source=str(args.source.resolve()), request_count=len(rcol.request_sets), requests=rows,
                groups=groups, enums=enums, **tables(rcol))
