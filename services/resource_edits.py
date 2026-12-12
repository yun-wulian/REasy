"""Path and verification primitives shared by headless resource editors."""
from copy import deepcopy
import json
import math
import re
import struct


def json_value(text):
    def number(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError('Expected a finite number')
        return value
    return json.loads(text, parse_constant=number, parse_float=number)


def parts(path):
    if not isinstance(path, str) or not path or path == '/':
        return []
    if re.search(r'~(?![01])', path):
        raise ValueError('Invalid JSON pointer escape')
    return [key.replace('~1', '/').replace('~0', '~') for key in path.removeprefix('/').split('/')]


def pointer(path):
    return ''.join('/' + str(k).replace('~', '~0').replace('/', '~1') for k in path)


def index(value, length, *, insert=False):
    if insert and value in (None, '-'):
        return length
    if not re.fullmatch(r'0|[1-9]\d*', str(value)) or int(value) >= length + int(insert):
        raise ValueError(f'Invalid index {value} for length {length}')
    return int(value)


def resolve(data, path):
    for key in path:
        if isinstance(data, list):
            data = data[index(key, len(data))]
        elif isinstance(data, dict) and key in data:
            data = data[key]
        else:
            raise ValueError(f'Unknown path component {key!r}')
    return data


def edit(data, op, path, *, value=None, at=None, source=None):
    if not path:
        raise ValueError('Specify a field or array path')
    if op in ('set', 'delete'):
        parent = resolve(data, path[:-1])
        key = path[-1]
        if isinstance(parent, list):
            key = index(key, len(parent))
        elif not isinstance(parent, dict) or key not in parent or op == 'delete':
            raise ValueError('Expected an existing field or array element')
        if op == 'delete':
            del parent[key]
        else:
            parent[key] = value
    else:
        array = resolve(data, path)
        if not isinstance(array, list):
            raise ValueError('Expected an array path')
        if op == 'move':
            value = array.pop(index(source, len(array)))
        elif op == 'copy':
            value = deepcopy(array[index(source, len(array))])
        elif op != 'insert':
            raise ValueError(f'Unknown edit {op}')
        array.insert(index(at, len(array), insert=True), value)


def edit_array(items, op, at=None, source=None, value=None):
    if op not in ('insert', 'move', 'copy', 'delete'):
        raise ValueError('Expected an array operation')
    path = ['items', at] if op == 'delete' else ['items']
    edit({'items': items}, op, path, at=at, source=source, value=value)


def differences(before, after, path=(), *, storage=False):
    """Report changed leaves. Permit exact binary32 quantization only on write verification."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            if key in before and key in after:
                yield from differences(before[key], after[key], (*path, key), storage=storage)
            else:
                yield dict(path=pointer((*path, key)), change='insert' if key in after else 'delete',
                           value=before[key] if key in before else after[key])
    elif isinstance(before, (list, tuple)) and type(before) is type(after):
        for i in range(min(len(before), len(after))):
            yield from differences(before[i], after[i], (*path, i), storage=storage)
        for i in range(min(len(before), len(after)), max(len(before), len(after))):
            added = i >= len(before)
            yield dict(path=pointer((*path, i)), change='insert' if added else 'delete',
                       value=(after if added else before)[i])
    elif type(before) is not type(after) or before != after:
        if isinstance(before, float) and isinstance(after, float) and math.isnan(before) and math.isnan(after):
            return
        if storage and type(before) in (int, float) and type(after) is float:
            if after == struct.unpack('<f', struct.pack('<f', before))[0]:
                return
        yield dict(path=pointer(path), change='set', before=before, after=after)


def verify_values(expected, actual):
    change = next(differences(expected, actual, storage=True), None)
    if change:
        raise ValueError(f'Reopened resource differs at {change["path"]}')


def typed_value(template, value):
    """Keep native scalar types and vector/matrix dimensions."""
    if type(template) is float and type(value) in (float, int) and math.isfinite(value):
        return float(value)
    if isinstance(template, list) and isinstance(value, list) and len(template) == len(value):
        return [typed_value(old, new) for old, new in zip(template, value)]
    if type(template) is int and type(value) is int:
        return value
    if isinstance(template, str) and isinstance(value, str) and '\0' not in value:
        return value
    if isinstance(template, bool) and isinstance(value, bool):
        return value
    raise ValueError(f'Expected a matching {type(template).__name__} field or component layout')
