"""Native UVAR expression editing with node ID, port and output remapping."""
from copy import deepcopy
from uuid import UUID

from services.resource_edits import edit, index, typed_value
from .node_parameter import NodeParameter, FORMATS
from .uvar_expression import UvarExpression
from .uvar_node import UvarNode
from .uvar_types import NodeConnection, ParamType


def snapshot(expr):
    if expr is None:
        return None
    return dict(output_node_id=expr.root, nodes=[
        dict(id=node.node_id, name=node.name, class_name_hash=node.class_name_hash, node_type=node.node_type, parameters=[
            dict(hash=p.name_hash, type=int(p.type), attribute=p.attribute,
                 value=str(p.value) if isinstance(p.value, UUID) else p.value) for p in node.parameters])
        for node in expr.nodes], relations=[
            dict(src_node=r.output_node, src_port=r.output_pin, dst_node=r.input_node, dst_port=r.input_pin)
            for r in expr.relations])


def _integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label} must be an integer in {minimum}..{maximum}')
    return value


def _parameter(item):
    if not isinstance(item, dict) or item.keys() - {'attribute'} != {'hash', 'type', 'value'}:
        raise ValueError('Expected hash, type and value for a node parameter')
    p = NodeParameter()
    p.name_hash = _integer(item['hash'], 0, 0xffffffff, 'Parameter hash')
    p.attribute = _integer(item.get('attribute', 0), 0, 255, 'Attribute')
    p.type = ParamType(_integer(item['type'], 0, 255, 'Type code'))
    if p.type not in FORMATS and p.type != ParamType.Guid:
        raise ValueError(f'Unsupported parameter type {p.type.name}')
    value = item['value']
    if p.type == ParamType.Guid:
        p.value = UUID(str(value))
    elif p.type == ParamType.F32:
        p.value = typed_value(0., value)
    elif p.type == ParamType.S32:
        p.value = _integer(value, -0x80000000, 0x7fffffff, 'Int32')
    else:
        p.value = _integer(value, 0, 0xffffffff, 'UInt32')
    return p


def build(data):
    if data is None:
        return None
    if (not isinstance(data, dict) or data.keys() - {'output_node_id', 'nodes', 'relations'}
            or not isinstance(data.get('nodes'), list) or not isinstance(data.get('relations', []), list)):
        raise ValueError('Expected nodes and optional relations and output_node_id')
    expr = UvarExpression()
    ids = set()
    _integer(len(data['nodes']), 1, 0x7fff, 'Node count')
    for i, record in enumerate(data['nodes']):
        if (not isinstance(record, dict) or record.keys() - {'id', 'name', 'parameters', 'class_name_hash', 'node_type'}
                or not isinstance(record.get('parameters', []), list)):
            raise ValueError('Expected a node name and optional id and parameters')
        node = UvarNode()
        node.class_name_hash = _integer(record.get('class_name_hash', 0), 0, 0xffffffff, 'Class name hash')
        node.node_type = _integer(record.get('node_type', 0), 0, 255, 'Node type')
        node.node_id = _integer(record.get('id', i), 0, 0x7fff, 'Node ID')
        if node.node_id in ids:
            raise ValueError(f'Duplicate expression node ID {node.node_id}')
        ids.add(node.node_id)
        node.name = typed_value('', record.get('name'))
        if not node.name or not node.name.isascii():
            raise ValueError('Node names must be nonempty ASCII')
        _integer(len(record.get('parameters', [])), 0, 0x7fff, 'Parameter count')
        node.parameters = [_parameter(p) for p in record.get('parameters', [])]
        expr.nodes.append(node)
    expr.root = _integer(data.get('output_node_id', expr.nodes[0].node_id), 0, 0x7fff, 'Output node')
    if expr.root not in ids:
        raise ValueError('Missing output node')
    _integer(len(data.get('relations', [])), 0, 0x7fff, 'Connection count')
    for r in data.get('relations', []):
        if not isinstance(r, dict) or set(r) != {'src_node', 'src_port', 'dst_node', 'dst_port'}:
            raise ValueError('Expected src_node, src_port, dst_node and dst_port')
        for key, value in r.items():
            _integer(value, 0, 0x7fff, key)
        if r['src_node'] not in ids or r['dst_node'] not in ids:
            raise ValueError('Connection references a missing node')
        expr.relations.append(NodeConnection(r['dst_node'], r['dst_port'], r['src_node'], r['src_port']))
    return expr


def _nodes(data, op, value, at, source):
    nodes = data['nodes']
    if op == 'delete':
        deleted = nodes.pop(index(at, len(nodes)))['id']
        if deleted == data['output_node_id']:
            raise ValueError('Select a different output first or clear the entire expression')
        data['relations'] = [r for r in data['relations'] if deleted not in (r['src_node'], r['dst_node'])]
    elif op in ('copy', 'insert'):
        if op == 'copy':
            value = deepcopy(nodes[index(source, len(nodes))])
        elif not isinstance(value, dict) or 'id' in value:
            raise ValueError('Inserted nodes receive their ID automatically')
        nodes.insert(index(at, len(nodes), insert=True), dict(value, id=-1))
    else:
        edit(data, op, ['nodes'], source=source, at=at)
    mapping = {node['id']: i for i, node in enumerate(nodes)}
    for node in nodes:
        node['id'] = mapping[node['id']]
    data['output_node_id'] = mapping[data['output_node_id']]
    for r in data['relations']:
        for key in ('src_node', 'dst_node'):
            r[key] = mapping[r[key]]


def change(var, op, path, *, value, at, source):
    if not path:
        if op != 'set':
            raise ValueError('Use set to create, replace or clear an expression')
        var.expression = build(value)
        return
    data = snapshot(var.expression)
    if data is None:
        raise ValueError('Create an expression before editing its nodes')
    if op == 'set':
        if path[0] == 'nodes' and (len(path) < 3 or path[2] == 'id'):
            raise ValueError('Node IDs are managed by structural edits')
        edit(data, op, path, value=value)
    elif path == ['nodes']:
        _nodes(data, op, value, at, source)
    elif path == ['relations'] or len(path) == 3 and path[0] == 'nodes' and path[2] == 'parameters':
        edit(data, op, [*path, at] if op == 'delete' else path, value=value, at=at, source=source)
    else:
        raise ValueError('Expected nodes, relations or a node parameters array')
    var.expression = build(data)
