"""Explicit, registry-aware RSZ and MDF value transfers."""
from pathlib import Path

from ..runtime import EditResult, MHR_REGISTRY, integer, mutation_parser, read_parser


def configure(commands, domain):
    if domain == 'mdf':
        sub = read_parser(commands, 'query', 'List materials, parameters and texture slots')
        sub.set_defaults(inspect=query)
    for name, parser, help_text in (('compare', read_parser, 'Report incoming, local and conflicting values'),
                                    ('transfer', mutation_parser, 'Transfer selected values into a verified candidate')):
        sub = parser(commands, name, help_text)
        sub.add_argument('--donor', type=Path, required=True)
        sub.add_argument('--base', type=Path, help='common ancestor for three-way transfer')
        if domain == 'rsz':
            sub.add_argument('--instance', type=integer, required=True)
            sub.add_argument('--donor-instance', type=integer)
            sub.add_argument('--base-instance', type=integer)
            sub.add_argument('--registry', type=Path, default=MHR_REGISTRY)
            sub.add_argument('--donor-registry', type=Path)
            sub.add_argument('--base-registry', type=Path)
            sub.add_argument('--field', action='append', required=True, help='exact scalar field, repeatable')
        else:
            sub.add_argument('--material', required=True)
            sub.add_argument('--donor-material')
            sub.add_argument('--parameter', action='append', default=[])
            sub.add_argument('--texture', action='append', default=[])
        run = rsz_transfer if domain == 'rsz' else mdf_transfer
        if name == 'transfer':
            sub.set_defaults(run=run, extra_inputs=inputs)
        else:
            sub.set_defaults(inspect=run)


def inputs(args):
    yield args.donor
    yield args.base
    if args.domain == 'rsz':
        yield args.registry
        yield args.donor_registry
        yield args.base_registry


def query(args):
    from file_handlers.mdf.transfer import inspect_materials, read
    return inspect_materials(read(args.source.read_bytes(), args.source))


def mdf_transfer(args):
    from file_handlers.mdf.transfer import apply_material, plan_material, read
    raw = args.source.read_bytes()
    plan = plan_material(read(raw, args.source), read(args.donor.read_bytes(), args.donor), args.material,
                         donor_material=args.donor_material,
                         base=read(args.base.read_bytes(), args.base) if args.base else None,
                         parameters=args.parameter, textures=args.texture)
    if args.command == 'compare':
        return plan.report()
    return EditResult(apply_material(raw, args.source, plan), plan.report())


def rsz_transfer(args):
    from file_handlers.rsz.inspection import load_rsz
    from file_handlers.rsz.scalar_editing import apply_transfer, plan_transfer
    from utils.type_registry import TypeRegistry
    if not args.base and (args.base_instance is not None or args.base_registry):
        raise ValueError('Use --base with --base-instance or --base-registry')
    registries = {}

    def load(path, registry, index):
        key = str((registry or args.registry).resolve())
        if key not in registries:
            registries[key] = TypeRegistry(key)
        return load_rsz(path, registries[key]), args.instance if index is None else index

    target = load(args.source, args.registry, args.instance)
    donor = load(args.donor, args.donor_registry, args.donor_instance)
    base = load(args.base, args.base_registry, args.base_instance) if args.base else None
    plan = plan_transfer(target, donor, args.field, base=base)
    if args.command == 'compare':
        return plan.report()
    data = apply_transfer(target[0], plan) if plan.changes else args.source.read_bytes()
    return EditResult(data, plan.report())
