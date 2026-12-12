"""UVAR edits on native variables, including embedded blocks and expression references."""
from copy import deepcopy
from dataclasses import astuple, is_dataclass
import uuid

from services.resource_edits import index, edit
from .uvar_file import UVarFile
from .uvar_types import TypeKind, UVAR_MAGIC
from . import expression_edits


def _plain(value):
    if isinstance(value, uuid.UUID):
        return str(value)
    if is_dataclass(value):
        return list(astuple(value))
    return list(value) if isinstance(value, tuple) else value


def _snapshot(doc):
    return dict(name=doc.header.name, version=doc.header.version,
                variables=[dict(name=v.name, guid=str(v.guid), type=v.type.name, flags=v.flags,
                                value=_plain(v.value), expression=expression_edits.snapshot(v.expression))
                           for v in doc.variables],
                embedded=[_snapshot(child) for child in doc.embedded_uvars])


def _variables(doc):
    yield from doc.variables
    for child in doc.embedded_uvars:
        yield from _variables(child)


def _value(var, value):
    kind = var.value_type
    if kind is None:
        raise ValueError(f'Unsupported variable type or flags: {var.type.name}')
    if kind is uuid.UUID and isinstance(value, str):
        return uuid.UUID(value)
    if kind is float and type(value) in (int, float):
        return float(value)
    if var.is_vec3 or var.type in (TypeKind.Vec2, TypeKind.Vec3, TypeKind.Vec4, TypeKind.Matrix):
        if var.type == TypeKind.Matrix:
            if (not isinstance(value, list) or len(value) != 4 or
                    any(not isinstance(row, list) or len(row) != 4 or
                        any(type(x) not in (float, int) for x in row) for row in value)):
                raise ValueError('Expected a 4x4 numeric matrix')
            return value
        count = {TypeKind.Vec2: 2, TypeKind.Vec4: 4}.get(var.type, 3)
        allowed = (int,) if var.is_vec3 and var.type not in (TypeKind.Single, TypeKind.Double) else (int, float)
        if not isinstance(value, list) or len(value) != count or any(type(x) not in allowed for x in value):
            raise ValueError(f'Expected {count} numeric components of {var.type.name}')
        return kind(value) if kind in (list, tuple) else kind(*value)
    if type(value) is not kind:
        raise ValueError(f'Expected {var.type.name}')
    return value


def _name(doc, name, current=None):
    if not isinstance(name, str) or not name or '\0' in name:
        raise ValueError('Expected a nonempty variable name')
    if any(v is not current and v.name == name for v in doc.variables):
        raise ValueError(f'Duplicate variable name: {name}')
    return name


class Variables:
    def __init__(self, domain, raw, path):
        if int.from_bytes(raw[4:8], 'little') != UVAR_MAGIC:
            raise ValueError('Invalid UVAR header')
        self.doc = UVarFile(raw)

    def snapshot(self):
        return _snapshot(self.doc)

    def change(self, op, path, *, value, at, source):
        doc = self.doc
        while len(path) >= 2 and path[0] == 'embedded':
            doc = doc.embedded_uvars[index(path[1], len(doc.embedded_uvars))]
            path = path[2:]
        vs = doc.variables
        if len(path) >= 3 and path[0] == 'variables' and path[2] == 'expression':
            if op == 'copy' and value is not None:
                raise ValueError('--name only applies to variable copies')
            return expression_edits.change(vs[index(path[1], len(vs))], op, path[3:], value=value, at=at, source=source)
        if op == 'set':
            if len(path) < 3 or path[0] != 'variables':
                raise ValueError('Expected variables/index/name or variables/index/value')
            var = vs[index(path[1], len(vs))]
            if path[2:] == ['name']:
                var.name = _name(doc, value, var)
            elif path[2] == 'value':
                record = {'value': deepcopy(_plain(var.value))}
                edit(record, 'set', path[2:], value=value)
                var.value = _value(var, record['value'])
            else:
                raise ValueError('Only variable names and values can be set')
            return
        if path != ['variables']:
            raise ValueError('Expected a variables path')
        if op == 'delete':
            pos = index(at, len(vs))
            target = vs[pos]
            for var in _variables(self.doc):
                if var is not target and var.expression and any(
                        param.value == target.guid for node in var.expression.nodes for param in node.parameters):
                    raise ValueError(f'GUID used by {var.name}')
            doc.remove_variable(pos)
            return
        if op == 'move':
            pos = index(at, len(vs))
            vs.insert(pos, vs.pop(index(source, len(vs))))
            return
        pos = index(at, len(vs), insert=True)
        if op == 'copy':
            var = deepcopy(vs[index(source, len(vs))])
            var.name = _name(doc, value)
            var.guid = uuid.uuid4()
        else:
            if (not isinstance(value, dict) or not {'name', 'type', 'value'} <= value.keys()
                    or value.keys() - {'name', 'type', 'value', 'flags', 'guid'}):
                raise ValueError('Supply name, type, value and optional flags or guid')
            if not isinstance(value['type'], str) or value['type'] not in TypeKind.__members__:
                raise ValueError('Expected a TypeKind name')
            var = doc.add_variable(_name(doc, value['name']), TypeKind[value['type']])
            vs.pop()
            var.flags = value.get('flags', 0)
            if type(var.flags) is not int or not 0 <= var.flags <= 255:
                raise ValueError('Expected byte flags')
            if 'guid' in value:
                var.guid = uuid.UUID(str(value['guid']))
                if not var.guid.int or any(v.guid == var.guid for v in _variables(self.doc)):
                    raise ValueError('Expected a unique nonzero GUID')
            var.value = _value(var, value['value'])
        vs.insert(pos, var)

    def write(self):
        for v in _variables(self.doc):
            if v.expression and any(n.ukn_count or n.ukn_offset for n in v.expression.nodes):
                raise ValueError('Unsupported UVAR node extension')
        return self.doc.write()
