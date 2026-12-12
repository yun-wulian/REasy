"""Use the visual graph document for Rise variable and expression commands."""
from pathlib import Path

from tools.cli.runtime import EditResult, MHR_REGISTRY, mutation_parser, read_parser


def configure(commands):
    for command, title in (('variables', 'Inspect Rise variables, expression links and callback targets'),
                           ('callback-add', 'Add a condition callback to a Rise Boolean variable'),
                           ('callback-remove', 'Remove a condition and collapse its binary operator'),
                           ('logic-not', 'Wrap a Boolean expression in NOT or remove a selected NOT'),
                           ('logic-set', 'Set the AND/OR operator of a Rise expression node')):
        writing = command != 'variables'
        parser = (mutation_parser if writing else read_parser)(commands, command, title)
        parser.add_argument('--registry', type=Path, default=MHR_REGISTRY)
        parser.add_argument('--bank', type=int, default=0 if writing else None,
                            help='0 for local variables, 1 and up for base variable banks')
        parser.add_argument('--variable', required=writing, help='exact variable name')
        if command == 'callback-add':
            parser.add_argument('--condition', required=True, help='full RSZ condition class name')
            parser.add_argument('--join', choices=('and', 'or'), default='and')
        if command == 'logic-set':
            parser.add_argument('--operator', choices=('and', 'or'), required=True)
        if writing:
            parser.add_argument('--node', type=int, required=command == 'callback-remove',
                                help='expression node index, defaults to the root except for removal')
            parser.set_defaults(run=edit, extra_inputs=lambda args: (args.registry,))
        else:
            parser.set_defaults(inspect=query)


def _document(args, data):
    from file_handlers.bhvt.document import BhvtDocument
    from file_handlers.bhvt.rsz_blocks import RszBlocks
    from utils.registry_manager import RegistryManager
    if data[:4] != (43).to_bytes(4, 'little') or data[4:8] != b'mfs2':
        raise ValueError('Expected a Rise MOTFSM2 .43 document')
    registry = RegistryManager.instance().get_registry(str(args.registry.resolve()))
    path = str(args.source)
    return BhvtDocument.read(data, path, RszBlocks(registry, 'MHRise', path))


def _matches(args, tree):
    banks = [tree.variable, *tree.base_variables]
    if args.bank is not None and not 0 <= args.bank < len(banks):
        raise ValueError('Variable bank index out of range')
    found = [(i, v) for i, bank in enumerate(banks) if args.bank is None or i == args.bank
             for v in bank.variables if args.variable is None or args.variable == v.name]
    if args.variable is not None and not found:
        raise ValueError(f'Unknown variable {args.variable!r}')
    return found


def _describe(tree, variables):
    from file_handlers.bhvt.graph_edits import boolean_branches, logic_operator
    from file_handlers.bhvt.references import callbacks
    from file_handlers.bhvt.summaries import type_name
    calls = {id(node): [{'block': block, 'index': i, 'class': type_name(tree, block, i)}
                        for block, i in refs] for node, refs in callbacks(tree)}
    result = []
    for bank, v in variables:
        row = dict(bank=bank, name=v.name, type=v.type.name, guid=str(v.guid))
        if (expr := v.expression) is not None:
            logic = logic_operator(v)
            branches = boolean_branches(v) if v.type.name == 'Boolean' else []
            row.update(root=expr.root, operator=('and', 'or')[logic.value] if logic is not None else None,
                       nodes=[dict(index=i, name=n.name, callbacks=calls.get(id(n), []), branch=i in branches,
                                   operator=('and', 'or')[op.value] if (op := logic_operator(v, i)) else None)
                              for i, n in enumerate(expr.nodes)],
                       links=[dict(input=[link.input_node, link.input_pin], output=[link.output_node, link.output_pin])
                              for link in expr.relations])
        result.append(row)
    return result


def query(args):
    tree = _document(args, args.source.read_bytes()).resource.model.tree
    return {'variables': _describe(tree, _matches(args, tree))}


def edit(args):
    from file_handlers.bhvt.graph_edits import add_condition, negate_branch, remove_condition, set_logic
    from file_handlers.bhvt.references import slot_base, slot_types
    original = args.source.read_bytes()
    document = _document(args, original)
    tree = document.resource.model.tree
    matches = _matches(args, tree)
    if len(matches) != 1 or matches[0][1].type.name != 'Boolean':
        raise ValueError('Select one Boolean variable by name and bank')
    variable = matches[0][1]
    if document.write() != original:
        raise ValueError('The graph editor cannot reproduce the source file')
    if args.command == 'callback-add':
        block = 'expression_tree_conditions'
        if args.condition not in slot_types(tree.blocks[block], slot_base(tree, block)):
            raise ValueError(f'Unknown callback condition type {args.condition!r}')
        at = len(variable.expression.nodes) if variable.expression else 0
        add_condition(document, tree, variable, args.condition, branch=args.node, join=args.join.title())
    elif args.command == 'callback-remove':
        remove_condition(document, tree, variable, args.node)
    elif args.command == 'logic-not':
        negate_branch(document, variable, args.node)
    else:
        set_logic(document, variable, int(args.operator == 'or'), args.node)
    expected = _describe(tree, matches)[0]
    data = document.write()
    reopened = _document(args, data)
    model = reopened.resource.model.tree
    if reopened.write() != data or _describe(model, _matches(args, model)) != [expected]:
        raise ValueError('The edited expression changed on reopen')
    if args.command == 'callback-add':
        refs = expected['nodes'][at]['callbacks']
        if len(refs) != 1 or refs[0]['class'] != args.condition:
            raise ValueError('The new callback did not resolve to its condition')
    return EditResult(data, expected)
