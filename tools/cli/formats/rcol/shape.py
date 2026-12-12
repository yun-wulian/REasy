"""Geometry and joint edits to an explicit RCOL group, including shared groups."""
from pathlib import Path

from file_handlers.rcol.rcol_handler import RcolHandler
from file_handlers.rcol.shape_types import ShapeType
from file_handlers.rsz.authoring import snapshot
from services.resource_edits import index, json_value, typed_value, verify_values
from tools.cli.runtime import EditResult, MHR_REGISTRY, integer


def configure(parser):
    parser.add_argument('--registry', type=Path, default=MHR_REGISTRY)
    parser.add_argument('--group', type=integer, required=True, help='group index from rcol query')
    parser.add_argument('--shape', type=integer, required=True, help='index within this group')
    parser.add_argument('--mirror', action='store_true', help='use the mirror table on RCOL 25+')
    parser.add_argument('--value', type=json_value, required=True, help='JSON geometry fields, joint or secondary_joint')


def geometry(shape):
    return {k: v for k, v in vars(shape.shape).items() if k != 'padding'}


def describe(shape):
    return dict(type=ShapeType(shape.info.shape_type).name,
                status=shape.info.status, layer_index=shape.info.layer_index, attribute=shape.info.attribute,
                skip_id_bits=shape.info.skip_id_bits, ignore_tag_bits=shape.info.ignore_tag_bits,
                joint=shape.info.primary_joint_name_str, secondary_joint=shape.info.secondary_joint_name_str,
                geometry=geometry(shape))


def _state(doc):
    return dict(groups=[[dict(name=s.info.name, **describe(s)) for s in (*g.shapes, *g.extra_shapes)] for g in doc.groups],
                requests=[r.info.group_index for r in doc.request_sets], userdata=snapshot(doc.rsz))


def _read(args, raw):
    handler = RcolHandler()
    handler.filepath = str(args.source)
    handler.init_type_registry(str(args.registry))
    handler.read(raw)
    return handler


def run(args):
    handler = _read(args, args.source.read_bytes())
    doc = handler.rcol
    group = doc.groups[index(args.group, len(doc.groups))]
    if args.mirror and doc.layout_version < 25:
        raise ValueError('Mirror shapes require RCOL 25+')
    rows = group.extra_shapes if args.mirror else group.shapes
    shape = rows[index(args.shape, len(rows))]
    if not isinstance(args.value, dict) or not args.value:
        raise ValueError('Supply one or more geometry or joint fields')
    before = dict(name=shape.info.name, **describe(shape))
    if 'type' in args.value:
        from file_handlers.rcol.shape_types import create_shape, SHAPE_MAP
        kind = ShapeType[typed_value('', args.value['type'])]
        if kind not in SHAPE_MAP:
            raise ValueError('Unknown shape geometry')
        if kind != shape.info.shape_type:
            shape.info.shape_type = kind
            shape.shape = create_shape(kind)
    original = geometry(shape)
    for key, value in args.value.items():
        if key == 'type':
            continue
        if key in ('name', 'status', 'layer_index', 'attribute', 'skip_id_bits', 'ignore_tag_bits'):
            setattr(shape.info, key, typed_value(before[key], value))
        elif key in ('joint', 'secondary_joint'):
            attr = 'primary_joint_name_str' if key == 'joint' else 'secondary_joint_name_str'
            setattr(shape.info, attr, typed_value('', value))
        elif key in original:
            setattr(shape.shape, key, typed_value(original[key], value))
        else:
            raise ValueError(f'Unknown {before["type"]} field {key}')
    values = geometry(shape)
    if values.get('radius', 0) < 0 or any(x < 0 for x in values.get('extent', [])):
        raise ValueError('Radius and extent must be nonnegative')
    if 'min' in values and any(a > b for a, b in zip(values['min'], values['max'])):
        raise ValueError('Inverted box bounds')
    expected = _state(doc)
    raw = handler.rebuild()
    check = _read(args, raw)
    verify_values(expected, _state(check.rcol))
    if check.rebuild() != raw:
        raise ValueError('Unstable RCOL output')
    saved = check.rcol.groups[args.group]
    selected = (saved.extra_shapes if args.mirror else saved.shapes)[args.shape]
    return EditResult(bytes(raw), dict(group=args.group, shape=args.shape, mirror=args.mirror, before=before,
                                       after=dict(name=selected.info.name, **describe(selected)),
                                       request_indices=[i for i, group in enumerate(expected['requests'])
                                                        if group == args.group]))
