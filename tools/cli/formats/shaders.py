"""Program inspection and explicit template-based material adaptation."""
import argparse
from pathlib import Path

from services.resource_edits import index, json_value, verify_values
from services.visual_edits import Materials
from tools.cli.runtime import EditResult, integer, mutation_parser, read_parser


def register(domains):
    group = domains.add_parser('mmtr', help='Inspect SDF shader programs and compare reflected interfaces')
    group.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    commands = group.add_subparsers(dest='command', required=True)
    for name in ('query', 'validate', 'compare', 'replace'):
        if name == 'replace':
            sub = mutation_parser(commands, name, 'Experimental replacement of one program-local shader')
            sub.add_argument('--experimental', action='store_true', required=True,
                             help='Experimental shader replacement. Verify in game.')
            sub.set_defaults(run=programs, extra_inputs=lambda args: (args.donor,))
        else:
            sub = read_parser(commands, name, f'{name.title()} native SDF program data')
            sub.set_defaults(inspect=programs)
        if name == 'query':
            sub.add_argument('--record', type=integer, help='physical program record index')
            sub.add_argument('--offset', type=integer, default=0)
            sub.add_argument('--limit', type=integer, default=10)
        elif name in ('compare', 'replace'):
            sub.add_argument('--record', type=integer, required=True)
            sub.add_argument('--slot', type=integer, required=True)
            sub.add_argument('--donor', type=Path, required=True)
            sub.add_argument('--from', dest='from_record', type=integer, required=True)


def material_commands(commands):
    sub = mutation_parser(commands, 'adapt', 'Map donor values into a native target material by binding name')
    sub.add_argument('--donor', type=Path, required=True)
    sub.add_argument('--from', dest='from_index', type=integer, required=True)
    sub.add_argument('--to', type=integer, required=True)
    sub.add_argument('--map', dest='aliases', type=json_value, default={},
                     help='JSON maps of donor to target parameters, textures or gpu_buffers')
    sub.add_argument('--allow-unmapped', action='store_true', help='keep target defaults for reported omissions')
    sub.set_defaults(run=adapt, extra_inputs=lambda args: (args.donor,))


def programs(args):
    from file_handlers.mmtr.programs import Programs, compare, replace_shader
    doc = Programs(args.source.read_bytes())
    if args.command == 'validate':
        return dict(valid=True, **doc.summary())
    if args.command == 'query':
        if args.offset < 0 or args.limit <= 0:
            raise ValueError('Expected a positive limit and nonnegative offset')
        end = min(args.offset + args.limit, len(doc.records))
        if args.record is not None:
            i = index(args.record, len(doc.records))
            return dict(**doc.summary(), record=i, slots={key: s.summary() for key, s in doc.records[i].items()})
        return dict(**doc.summary(), next_offset=end if end < len(doc.records) else None,
                    rows=[dict(record=i, slots={k: s.summary()['stage'] for k, s in doc.records[i].items()})
                          for i in range(args.offset, end)])
    donor = Programs(args.donor.read_bytes())
    if args.command == 'compare':
        a = doc.get(args.record, args.slot)
        b = donor.get(args.from_record, args.slot)
        return dict(target=a.summary(), donor=b.summary(), **compare(a, b))
    data, report = replace_shader(doc, args.record, args.slot, donor, args.from_record)
    return EditResult(data, report)


def _bindings(items, key):
    result = {}
    for item in items:
        name = key(item)
        if name in result:
            raise ValueError(f'Ambiguous binding name {name!r}')
        result[name] = item
    return result


def adapt(args):
    target = Materials('mdf', args.source.read_bytes(), args.source)
    donor = Materials('mdf', args.donor.read_bytes(), args.donor)
    src = donor.doc.materials[index(args.from_index, len(donor.doc.materials))]
    dest = target.doc.materials[index(args.to, len(target.doc.materials))]
    keys = {'parameters': lambda p: p.name, 'textures': lambda t: t.tex_type, 'gpu_buffers': lambda pair: pair[0].name}
    if not isinstance(args.aliases, dict) or args.aliases.keys() - keys.keys():
        raise ValueError('Expected maps for parameters, textures or gpu_buffers')
    mapped, omitted, defaults = {}, {}, {}
    for section, key in keys.items():
        left = _bindings(getattr(src, section), key)
        right = _bindings(getattr(dest, section), key)
        aliases = args.aliases.get(section, {})
        if (not isinstance(aliases, dict) or aliases.keys() - left.keys() or
                any(not isinstance(n, str) or n not in right for n in aliases.values())):
            raise ValueError(f'Unknown {section} mapping or target')
        mapped[section], omitted[section] = {}, []
        used = set()
        for name, old in left.items():
            other = aliases.get(name, name)
            if other not in right:
                omitted[section].append(name)
                continue
            if other in used:
                raise ValueError(f'Multiple donor fields map to {section}/{other}')
            new = right[other]
            if section == 'parameters':
                if new.component_count != old.component_count:
                    raise ValueError(f'Parameter width mismatch: {name} -> {other}')
                new.parameter = tuple(old.parameter)
            elif section == 'textures':
                new.tex_path = old.tex_path
            else:
                new[1].name = old[1].name
            used.add(other)
            mapped[section][name] = other
        defaults[section] = sorted(right.keys() - used)
    if any(omitted.values()) and not args.allow_unmapped:
        raise ValueError(f'Unmapped donor bindings: {omitted}')
    if not any(mapped.values()):
        raise ValueError('No compatible bindings')
    expected = target.snapshot()
    raw = target.write()
    check = Materials('mdf', raw, args.source)
    verify_values(expected, check.snapshot())
    if check.write() != raw:
        raise ValueError('MDF2 candidate is not stable on reopen')
    return EditResult(raw, dict(source_shader=src.header.mmtr_path, target_shader=dest.header.mmtr_path,
                                mapped=mapped, omitted=omitted, defaults=defaults))
