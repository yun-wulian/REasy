"""Field descriptions using the same native bindings and selectors as scalar writes."""
from pathlib import Path

from file_handlers.motfsm import scalar_editing as native
from file_handlers.motfsm.selection import resolve_node
from file_handlers.rsz.rsz_data_types import UserDataData

SELECTORS = {
    'action-edit': ['--node', '--class', '--exact', '--position'],
    'condition-edit': ['--node', '--states'],
    'event-edit': ['--node', '--class', '--states', '--incoming'],
}


def _describe(instance, field):
    binding = field.binding
    entry = dict(type=field.type_name, native_type=field.native_type, editable=False)
    if field.is_array:
        entry['count'] = len(field.data.values)
        return entry
    if binding is None:
        return entry
    typ = binding.type_name
    entry.update(type=typ, value=binding.value, editable=not native.identity_field(instance, field))
    if not entry['editable']:
        entry['constraint'] = 'BHVT action identity'
    if field.reference:
        block = field.block.file
        entry.update(reference='userdata' if isinstance(field.data, UserDataData) else 'object',
                     expected_type=field.native_type, minimum=0, maximum=len(block.instance_infos) - 1,
                     nullable=True, block=field.block.name)
    elif typ == 'bool':
        entry['choices'] = [True, False]
    elif typ.startswith(('u', 's')):
        signed = typ.startswith('s')
        width = binding.size * 8
        entry.update(minimum=-(1 << (width - 1)) if signed else 0, maximum=(1 << (width - signed)) - 1)
        if field.enum_values:
            entry['enum'] = {member['name']: member['value'] for member in field.enum_values}
    if binding.layout_mask:
        entry['fixed_mask'] = binding.layout_mask
    return entry


def _selection(doc, args, command):
    if command == 'action-edit':
        owner = resolve_node(doc, args.node)
        node = doc.bhvt.nodes[owner]
        targets = native.action_targets(doc, node, args.klass or '', args.exact, args.position)
        identities = doc.references.action_identities()
        selected = {(instance.block.name, instance.index): set() for instance in targets}
        for n, row in enumerate(doc.bhvt.nodes):
            for position, ref in enumerate(row.actions):
                key = identities.get((ref.id_hash, ref.ex_id))
                if key in selected and (n != owner or args.position is not None and args.position != position):
                    selected[key].add((n, 'action', position))
        return [(instance, selected[instance.block.name, instance.index]) for instance in targets]
    states = str(args.state) if args.state is not None else args.states
    if not (states or args.incoming):
        raise ValueError('Select --state N or --states RANGE for this operation')
    if command == 'condition-edit':
        return native.condition_targets(doc, args.node, states)
    return native.event_targets(doc, args.node, args.klass, states=states, incoming=args.incoming)


def describe(command, args):
    selectors = SELECTORS[command]
    for key, value in (('--class', args.klass), ('--position', args.position), ('--states', args.states),
                       ('--states', args.state), ('--incoming', args.incoming or None), ('--exact', args.exact or None)):
        if value is not None and key not in selectors:
            raise ValueError(f'{key} is unavailable for {command}')
    if args.exact and not args.klass:
        raise ValueError('Use --exact with --class')
    if not args.source:
        if any(v is not None for v in (args.node, args.klass, args.state, args.states, args.position,
                                       args.field_path, args.registry)) or args.incoming:
            raise ValueError('Provide --source for native field selection')
        return dict(selectors=['--source', '--registry', *selectors, '--field-path'],
                    assignment='--set FIELD=VALUE', lookup=['fsm', 'query', 'sample.motfsm2.43', '--limit', '5'])
    if not args.node:
        raise ValueError('Select --node NAME or --node index:N from fsm query')
    doc = native.open_document(args.source, args.registry)
    targets = _selection(doc, args, command)
    end = args.offset + args.limit
    result = dict(registry=Path(doc.type_registry.json_path).name, matched=len(targets), offset=args.offset,
                  next_offset=end if end < len(targets) else None, targets=[],
                  shared=any(shared for _, shared in targets))
    if result['shared']:
        result['shared_behavior'] = ('edits all owners' if command == 'action-edit' else 'requires --allow-shared')
    for instance, shared in targets[args.offset:end]:
        values = {f.name: _describe(instance, f) for f in instance.fields
                  if not args.field_path or f.name == args.field_path}
        row = dict(instance=instance.index, block=instance.block.name, class_name=instance.class_name,
                   shared_count=len(shared), other_owners=sorted(shared)[:5])
        if len(targets) == 1:
            if args.field_path and not values:
                raise ValueError(f'Unknown field {args.field_path} in {instance.class_name}')
            result['fields'] = values
        else:
            row['fields'] = values
        result['targets'].append(row)
    return result
