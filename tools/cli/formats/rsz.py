"""Structured RSZ inspection without presentation-layer parsing."""
from collections import Counter
from services.resource_edits import json_value
from pathlib import Path

from file_handlers.rsz.inspection import instance_records, load_rsz, type_name
from file_handlers.rsz.scalar_editing import set_scalar_fields
from utils.type_registry import TypeRegistry
from tools.cli.runtime import integer
from tools.cli.runtime import MHR_REGISTRY, EditResult, read_parser, mutation_parser


def register(commands):
    for op, description in [('types', 'Find registry classes by name, parent type or field'),
                            ('targets', 'List compatible existing or donor references'),
                            ('graph', 'Inspect incoming, outgoing and object-table references')]:
        if op == 'types':
            import argparse
            sub = commands.add_parser(op, help=description, description=description)
            sub.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
            sub.add_argument('--base', help='assignable to this class')
            sub.add_argument('--find', default='', help='name or field substring')
            sub.add_argument('--class', dest='klass', help='include definitions of this exact class')
        else:
            sub = read_parser(commands, op, description)
            sub.add_argument('--instance', required=True, type=integer)
            if op == 'targets':
                sub.add_argument('--path', required=True, help='object or userdata reference or array')
                sub.add_argument('--donor', type=Path, help='restrict to possible import roots')
            else:
                sub.add_argument('--direction', choices=('in', 'out', 'both'), default='both')
        sub.add_argument('--registry', type=Path, default=MHR_REGISTRY)
        sub.add_argument('--limit', type=integer, default=20)
        sub.add_argument('--offset', type=integer, default=0)
        sub.set_defaults(kind='read', inspect=inspect_graph)
    for op in ('schema', 'get', 'dump', 'validate', 'diff', 'dependencies'):
        sub = read_parser(commands, op, f'{op.title()} typed RSZ data')
        sub.add_argument('--registry', type=Path, default=MHR_REGISTRY)
        if op in ('schema', 'get'):
            sub.add_argument('--instance', type=integer, required=op == 'get')
            sub.add_argument('--path', default='', help='field/array-index/subfield')
        if op == 'diff':
            sub.add_argument('--other', required=True, type=Path)
        if op == 'dependencies':
            sub.add_argument('--root', type=Path, help='resolve references under a loose resource root')
            sub.add_argument('--recursive', action='store_true', help='follow unique PFB, SCN and USER matches')
        sub.set_defaults(inspect=inspect_resource)
    for op in ('set', 'link', 'insert', 'move', 'delete', 'copy', 'new', 'import'):
        sub = mutation_parser(commands, op, f'{op.title()} an RSZ field, array item or object')
        sub.add_argument('--registry', type=Path, default=MHR_REGISTRY)
        sub.add_argument('--instance', required=True, type=integer)
        sub.add_argument('--path', required=True, help='field/array-index/subfield')
        if op in ('set', 'link', 'insert', 'new'):
            sub.add_argument('--value', type=json_value, required=op != 'new', default={})
        if op in ('insert', 'move', 'delete', 'copy', 'new', 'import'):
            sub.add_argument('--index', type=integer, required=op in ('delete', 'move'))
        if op in ('move', 'copy'):
            sub.add_argument('--from', dest='from_index', type=integer, required=op == 'move')
        if op == 'import':
            sub.add_argument('--donor', type=Path, required=True)
            sub.add_argument('--from-instance', dest='from_index', type=integer, required=True)
        if op == 'new':
            sub.add_argument('--class', dest='klass', required=True)
        sub.set_defaults(run=edit, extra_inputs=lambda a: (a.registry, getattr(a, 'donor', None)))


def inspect_graph(args):
    from file_handlers.rsz.authoring_info import graph, targets, types
    if args.offset < 0 or args.limit < 1:
        raise ValueError('Expected nonnegative offset and positive limit')
    registry = TypeRegistry(str(args.registry))
    result = {'registry': str(args.registry.resolve())}
    if args.command == 'types':
        rows = types(registry, find=args.find, base=args.base, klass=args.klass)
    else:
        doc = load_rsz(args.source, registry)
        if args.command == 'graph':
            rows = (edge for edge in graph(doc, args.instance)
                    if args.direction == 'both' or edge['owner' if args.direction == 'out' else 'target'] == args.instance)
            result.update(object_slots=[s for s, i in enumerate(doc.object_table) if i == args.instance],
                          class_name=type_name(doc, args.instance) if 0 < args.instance < len(doc.instance_infos) else None)
        else:
            donor = load_rsz(args.donor, registry) if args.donor else None
            rows = targets(doc, args.instance, args.path, donor)
    total, items = 0, []
    for row in rows:
        if args.offset <= total < args.offset + args.limit:
            items.append(row)
        total += 1
    end = args.offset + args.limit
    result.update(total=total, offset=args.offset, next_offset=end if end < total else None, results=items)
    return result


def inspect_resource(args):
    from file_handlers.rsz.authoring import locate, snapshot, verify
    from file_handlers.rsz.inspection import field_record
    from services.resource_edits import differences
    doc = load_rsz(args.source, TypeRegistry(str(args.registry)))
    if args.command == 'get' or args.command == 'schema' and args.path:
        if args.instance is None:
            raise ValueError('A field path requires --instance')
        _, _, field = locate(doc, args.instance, args.path)
        enums = {}
        result = field_record(field, doc.type_registry, enums)
        return {'instance': args.instance, 'path': args.path, 'field': result, 'enums': enums}
    if args.command == 'schema':
        types = {}
        for i in range(1, len(doc.instance_infos)):
            if args.instance is not None and args.instance != i:
                continue
            name = type_name(doc, i)
            if name not in types:
                definition = doc.type_registry.get_type_info(doc.instance_infos[i].type_id)
                types[name] = {'instances': [], 'fields': [
                    {key: value for key, value in field.items() if not key.startswith('_')}
                    for field in definition['fields']]}
            types[name]['instances'].append(i)
        if args.instance is not None and not types:
            raise ValueError('No such instance')
        return {'types': types}
    if args.command == 'validate':
        data = verify(doc)
        return dict(valid=True, identical=data == args.source.read_bytes(), instances=len(doc.instance_infos)-1)
    if args.command == 'dependencies':
        from file_handlers.rsz.rsz_instance_operations import RszInstanceOperations
        from services.rsz.dependencies import graph, resources, userdata
        if args.recursive and args.root is None:
            raise ValueError('--recursive requires --root')
        result = dict(resources=resources(doc), userdata=userdata(doc), references=[
            dict(owner=i, field=k, index=j, target=ref.value) for i, k, ref, j in
            RszInstanceOperations.iter_instance_references(doc.parsed_elements) if ref.value])
        if args.root:
            result['graph'] = graph(args.source, doc, args.root, args.recursive)
        return result
    if args.command == 'diff':
        other = load_rsz(args.other, doc.type_registry)
        return {'changes': list(differences(snapshot(doc), snapshot(other)))}
    return snapshot(doc)


def edit(args):
    from file_handlers.rsz.authoring import change, verify
    doc = load_rsz(args.source, TypeRegistry(str(args.registry)))
    donor = load_rsz(args.donor, doc.type_registry) if args.command == 'import' else None
    result = change(doc, args.command, args.instance, args.path, value=getattr(args, 'value', None),
                    at=getattr(args, 'index', None), source=getattr(args, 'from_index', None),
                    donor=donor, class_name=getattr(args, 'klass', None))
    return EditResult(verify(doc), result)


def configure_query(parser):
    parser.add_argument('--registry', type=Path, default=MHR_REGISTRY)
    parser.add_argument('--class', dest='klass', help='class name substring')
    parser.add_argument('--type-id', type=integer)
    parser.add_argument('--instance', type=integer)
    parser.add_argument('--field', help='exact field name')
    parser.add_argument('--strings', help='regular expression matched against string values')
    parser.add_argument('--limit', type=integer, default=40)


def records(rsz, args, enums):
    if args.limit < 0:
        raise ValueError('--limit must be nonnegative')
    return instance_records(rsz, enums, class_contains=args.klass, type_id=args.type_id, instance=args.instance,
                            field=args.field, strings=args.strings)


def query(args):
    rsz = load_rsz(args.source, TypeRegistry(str(args.registry)))
    enums = {}
    found = records(rsz, args, enums)
    return {'source': str(args.source.resolve()), 'instance_count': len(rsz.instance_infos),
            'object_table': list(rsz.object_table),
            'types': dict(Counter(type_name(rsz, i) for i in range(1, len(rsz.instance_infos)))),
            'matched': len(found), 'instances': found[:args.limit], 'enums': enums}


def scan(args):
    from services.rsz.rsz_field_value_finder import is_rsz_path
    if args.source.is_file():
        paths = [args.source]
    elif args.source.is_dir():
        paths = sorted(p for p in (args.source.rglob('*') if args.recursive else args.source.iterdir())
                       if p.is_file() and is_rsz_path(p))
    else:
        raise ValueError(f'Input does not exist: {args.source}')
    registry = TypeRegistry(str(args.registry))
    matched, found, enums = 0, [], {}
    for path in paths:
        rows = records(load_rsz(path, registry), args, enums)
        matched += len(rows)
        found.extend(dict(row, file=str(path.resolve())) for row in rows[:max(0, args.limit - len(found))])
    return {'source': str(args.source.resolve()), 'files_scanned': len(paths), 'matched': matched, 'instances': found, 'enums': enums}


def elements(args):
    rsz = load_rsz(args.source, TypeRegistry(str(args.registry)))
    from file_handlers.rsz.effect_inspection import effect_catalog
    catalog = effect_catalog(rsz, root=getattr(args, 'root', None), element_id=args.element_id, include_fields=True)
    roots = [container['instance'] for container in catalog['containers']]
    if not roots:
        raise ValueError('No EPV element containers found')
    if len(roots) == 1:
        catalog['elements'] = [{key: row[key] for key in ('position', 'instance', 'id', 'fields')}
                               for row in catalog['elements']]
    return {'source': str(args.source.resolve()), 'root': roots[0] if len(roots) == 1 else None,
            'roots': roots, **catalog}


def effects(args):
    from file_handlers.rsz.effect_inspection import effect_catalog
    from services.rsz.rsz_field_value_finder import is_rsz_path
    if args.source.is_file():
        paths = [args.source]
    elif args.source.is_dir():
        paths = sorted(p for p in (args.source.rglob('*') if args.recursive else args.source.iterdir())
                       if p.is_file() and is_rsz_path(p))
    else:
        raise ValueError(f'Input does not exist: {args.source}')
    registry = TypeRegistry(str(args.registry))
    files = []
    for path in paths:
        rsz = load_rsz(path, registry)
        catalog = effect_catalog(rsz, root=args.root, element_id=args.element_id,
                                  fixed_id=args.fixed_id, include_fields=args.fields)
        files.append({'source': str(path.resolve()), **catalog})
    return {'source': str(args.source.resolve()), 'registry': str(args.registry.resolve()),
            'files_scanned': len(paths), 'element_count': sum(len(f['elements']) for f in files), 'files': files}


def references(args):
    from collections import defaultdict
    from services.rsz.pfb_refinfos_extractor import iter_pfb_like_files, build_property_map_for_file, _serialize_mapping
    registry = TypeRegistry(str(args.registry))
    if not args.source.exists():
        raise ValueError(f'Input does not exist: {args.source}')
    mapping = defaultdict(lambda: defaultdict(lambda: {'files': set(), 'array_ids': set()}))
    files = iter_pfb_like_files(str(args.source))
    for path in files:
        for name, property_id, array_index in build_property_map_for_file(path, registry):
            mapping[name][property_id]['files'].add(path)
            mapping[name][property_id]['array_ids'].add(array_index)
    return {'source': str(args.source.resolve()), 'files_scanned': len(files), 'references': _serialize_mapping(mapping)}


def field_edit(args):
    rsz = load_rsz(args.source, TypeRegistry(str(args.registry)))
    return set_scalar_fields(rsz, args.instance, args.assignments)
