"""Command adapters for `fsm query` and `fsm dump`."""
from file_handlers.motfsm.query import query_nodes
from file_handlers.motfsm.scalar_editing import open_document


def transitions(args):
    from collections import defaultdict
    from file_handlers.motfsm.motfsm_file import MotfsmFile
    from file_handlers.motfsm.transitions import TransitionTables
    from file_handlers.motfsm.selection import resolve_node
    doc = MotfsmFile()
    if args.registry:
        doc.set_rsz_type_info_path(args.registry)
    raw = args.source.read_bytes()
    doc.read(raw)
    tables = TransitionTables(doc)
    owners = defaultdict(list)
    all_owners = defaultdict(list)
    links = defaultdict(list)
    for key, (_, data) in tables.maps.items():
        links[data].append(key)
    for i, node in enumerate(doc.bhvt.nodes):
        for position, state in enumerate(node.states):
            tables.resolve(state.TransitionMaps)
            owners[state.TransitionMaps].append(dict(node=i, name=node.name, state=position))
        for position, state in enumerate(node.all_states):
            tables.resolve(state.mAllTransitionID)
            all_owners[state.mAllTransitionID].append(dict(node=i, name=node.name, all_state=position))
    if args.command == 'validate':
        rebuilt = doc.build_validated()
        return dict(valid=True, identical=rebuilt == raw, nodes=len(doc.bhvt.nodes),
                    maps=len(tables.maps), records=doc.transition_data_count)
    node_id = resolve_node(doc, args.node) if args.node else None
    if args.map_id is not None and args.map_id not in tables.maps:
        raise ValueError(f'Unknown transition map {args.map_id}')
    compact = getattr(args, 'compact', False)
    limit = 5 if compact and args.limit is None else args.limit
    detail_limit = 5 if compact and args.detail_limit is None else args.detail_limit
    if min(args.offset, args.detail_offset) < 0 or any(n is not None and n <= 0 for n in (limit, detail_limit)):
        raise ValueError('Expected nonnegative offsets and positive limits')

    def details(values):
        end = args.detail_offset + detail_limit if detail_limit else None
        return values[args.detail_offset:end]

    rows, matched = [], 0
    for key, (position, data) in tables.maps.items():
        if args.map_id is not None and args.map_id != key:
            continue
        if node_id is not None and not any(o['node'] == node_id for group in (owners[key], all_owners[key]) for o in group):
            continue
        matched += 1
        if matched <= args.offset or limit is not None and len(rows) >= limit:
            continue
        if node_id is not None:
            for group in (owners[key], all_owners[key]):
                group.sort(key=lambda o: o['node'] != node_id)
        end = args.detail_offset + (detail_limit or 0)
        counts = dict(owners=len(owners[key]), all_state_owners=len(all_owners[key]), maps_using_data=len(links[data]))
        rows.append(dict(id=key, index=position, data_index=data, owners=details(owners[key]),
                         all_state_owners=details(all_owners[key]), maps_using_data=details(links[data]),
                         counts=counts, detail_offset=args.detail_offset,
                         next_detail_offset=end if detail_limit and end < max(counts.values()) else None,
                         start_record=doc.start_transition_data_index == data,
                         fields={f.name: f.value for f in tables.fields(data)}))
    end = args.offset + len(rows)
    result = dict(maps=rows, map_count=len(tables.maps), record_count=doc.transition_data_count,
                  matched=matched, offset=args.offset, next_offset=end if end < matched else None)
    if limit is None and not args.offset:
        result['unused_records'] = [i for i in range(doc.transition_data_count)
                                    if i not in links and i != doc.start_transition_data_index]
    return result


def inspect(args):
    result = query_nodes(open_document(args.source, args.registry), selectors=args.node or (), name_contains=args.name,
                         motion_id=args.motion, action_class=args.klass, derives_to=args.derives_to,
                         include_actions=args.actions, include_states=args.states, limit=args.limit,
                         detail=args.command == 'dump')
    return {'source': str(args.source.resolve()), **result}


def render(result):
    print(f'{result["matched"]} match(es) of {result["total_nodes"]} nodes')
    for node in result['nodes']:
        print(f'[{node["index"]}] {node["path"]}  {node["identity"]}  motion={node["motion_ids"]}')
        for action in node.get('actions', []):
            instance = action['instance']
            print(f'  action[{action["position"]}] {action["identity"]} {instance["class"] if instance else "None"}')
            if instance:
                for name, value in instance['fields'].items():
                    detail = instance['field_details'][name]
                    label = detail.get('enum_name')
                    print(f'    {name} = {label} ({value})' if label is not None else f'    {name} = {value}')
        for edge in node.get('relations', []):
            condition = edge['condition_instance']
            print(f'  {edge["kind"]}[{edge["position"]}] -> {edge["target_path"]} '
                  f'condition={condition["class"] if condition else "always"}')
        for issue in node['issues']:
            print(f'  issue: {issue}')
