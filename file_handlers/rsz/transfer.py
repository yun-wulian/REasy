"""Transfer scalar values, array elements and object graphs between loaded RSZ files."""
from copy import deepcopy
from hashlib import sha256
import json
import re

from services.field_transfer import TransferPlan
from .graph_copy import copy_graph
from .inspection import element_type, graph_value, scalar, type_name
from .rsz_data_types import ArrayData, ObjectData, StructData, UserDataData
from .rsz_instance_operations import RszInstanceOperations
from .scalar_editing import verified_bytes
from .utils.rsz_field_utils import VALUE_COMPONENTS, update_references_with_mapping

_REF = (ObjectData, UserDataData)


def _select(fields, name):
    if name in fields:
        return fields[name]
    match = re.fullmatch(r'(.+)\[(\d+)\]', name)
    if match and isinstance(array := fields.get(match[1]), ArrayData):
        index = int(match[2])
        if index < len(array.values):
            return array.values[index]
        raise ValueError(f'Array index out of range: {name}')
    raise ValueError(f'Unknown field {name!r}')


def _signature(item):
    native = getattr(item, 'orig_type', '') or ''
    if isinstance(item, (ArrayData, ObjectData, UserDataData)):
        native = element_type(native)
    return type(item), native, getattr(item, 'element_class', None)


def _refs(fields):
    return [ref.value for _, _, ref, _ in RszInstanceOperations.iter_instance_references({0: fields})
            if ref.value]


def _link_array(item, kind=_REF):
    return (isinstance(item, ArrayData) and isinstance(item.element_class, type)
            and issubclass(item.element_class, kind))


def _summary(doc, item):
    if isinstance(item, _REF):
        value = graph_value(doc, item.value)
    elif _link_array(item):
        # The alias labels distinguish two identical objects from two references to one object.
        seen = {}
        value = [(seen.setdefault(v.value, len(seen)), graph_value(doc, v.value)) for v in item.values]
    elif isinstance(item, (ArrayData, StructData)):
        if _refs({'value': item}):
            raise ValueError('Inline structures with object links require explicit object fields')
        value = scalar(item)
        if len(value) <= 32:
            return value
    elif type(item).__name__ in VALUE_COMPONENTS:
        return scalar(item)
    else:
        if type(getattr(item, 'value', None)) not in (int, float, str, bool):
            raise ValueError(f'Unsupported field type {type(item).__name__}')
        return item.value
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    return dict(kind=type(item).__name__, count=len(item.values) if isinstance(item, ArrayData) else int(bool(item.value)),
                sha256=sha256(encoded).hexdigest())


class FieldTransfer:
    """Plan all writes before changing the target. Only the caller's isolated candidate is edited."""

    def __init__(self, target, donor, fields, *, base=None, donor_field=None, base_field=None, merge_objects=False):
        self.documents = [target, donor] + ([base] if base else [])
        self.target, self.index = target
        self.donor = donor[0]
        self._plan = TransferPlan()
        self.pending = []
        self.skipped = []
        self.pairs = {}
        self.reverse = {}
        if (donor_field or base_field) and len(fields) != 1:
            raise ValueError('Use one --field when selecting a different donor or base field')
        if base_field and not base:
            raise ValueError('Use --base with --base-field')
        banks = self._banks([index for _, index in self.documents])
        names = list(dict.fromkeys(fields))
        for name in names:
            if any(name.startswith(other + '[') for other in names):
                raise ValueError('Select an array or its elements, not both')
            labels = [name, donor_field or name, base_field or name]
            items = [_select(bank, key) for bank, key in zip(banks, labels)]
            self._visit(name, items, merge_objects)

    def _banks(self, ids):
        classes, banks = [], []
        for (doc, _), index in zip(self.documents, ids, strict=True):
            if index <= 0 or index not in doc.parsed_elements:
                raise ValueError(f'Unknown instance: {index}')
            classes.append(type_name(doc, index))
            banks.append(doc.parsed_elements[index])
        if len(set(classes)) != 1:
            raise ValueError(f'Incompatible RSZ classes: {classes}')
        return banks

    def _merge(self, path, items):
        ids = tuple(item.value for item in items)
        if not any(ids):
            self._plan.unchanged += 1
            return
        if not all(ids):
            raise ValueError(f'{path}: a null link cannot be merged into an existing object')
        if ids[0] in self.pairs:
            if self.pairs[ids[0]] != ids[1:]:
                raise ValueError(f'{path}: different objects map to a shared target')
            return
        for i, index in enumerate(ids[1:]):
            if self.reverse.setdefault((i, index), ids[0]) != ids[0]:
                raise ValueError(f'{path}: shared reference topology differs')
        self.pairs[ids[0]] = ids[1:]
        banks = self._banks(ids)
        layouts = {(doc.instance_infos[index].type_id, doc.instance_infos[index].crc)
                   for (doc, _), index in zip(self.documents, ids, strict=True)}
        for name in dict.fromkeys(k for bank in banks for k in bank):
            child = f'{path}.{name}'
            if len(layouts) > 1 and re.fullmatch(r'v\d+', name):
                self.skipped.append(dict(field=child, reason='unidentified field in different layouts'))
                continue
            if not all(name in bank for bank in banks):
                self.skipped.append(dict(field=child, reason='not in every layout'))
                continue
            values = [bank[name] for bank in banks]
            if len({_signature(value) for value in values}) != 1:
                self.skipped.append(dict(field=child, reason='different field types'))
                continue
            item = values[0]
            if (not isinstance(item, (ArrayData, StructData)) and type(item).__name__ not in VALUE_COMPONENTS
                    and type(getattr(item, 'value', None)) not in (int, float, str, bool)):
                self.skipped.append(dict(field=child, reason=f'preserved {type(item).__name__}'))
                continue
            self._visit(child, values, True)

    def _visit(self, path, items, merge):
        if len({_signature(item) for item in items}) != 1:
            raise ValueError(f'Incompatible RSZ field types for {path!r}')
        target, incoming = items[:2]
        if merge and isinstance(target, ObjectData):
            self._merge(path, items)
            return
        if merge and _link_array(target, ObjectData):
            if len({len(v.values) for v in items}) != 1:
                raise ValueError(f'{path}: different object counts. Select matching elements by index.')
            for i, children in enumerate(zip(*(v.values for v in items), strict=True)):
                self._merge(f'{path}[{i}]', children)
            return
        values = [_summary(doc, value) for (doc, _), value in zip(self.documents, items, strict=True)]
        before = len(self._plan.changes)
        self._plan.compare(*values[:2], base=values[2] if len(values) == 3 else None,
                           field=path, instance=self.index, class_name=type_name(self.target, self.index))
        if len(self._plan.changes) != before:
            self.pending.append((target, incoming, path))

    def report(self):
        return dict(self._plan.report(), skipped=self.skipped, merged_objects=len(self.pairs))

    def apply(self, original=None):
        self._plan.ensure_applicable()
        if not self.pending and original is not None:
            return original, self.report()
        for (target, incoming, name), row in zip(self.pending, self._plan.changes, strict=True):
            if _summary(self.target, target) != row['target'] or _summary(self.donor, incoming) != row['donor']:
                raise ValueError(f'{name}: the field changed after comparison')
        captured = {i: deepcopy(item) for i, (_, item, _) in enumerate(self.pending)}
        roots = list(dict.fromkeys(_refs(captured)))
        mapping = {}
        if roots:
            copied = copy_graph(self.donor, self.target, roots, insertion=self.index)
            mapping = copied.instances
            update_references_with_mapping(captured, mapping)
        for i, (target, _, name) in enumerate(self.pending):
            item = captured[i]
            if isinstance(item, (ArrayData, StructData)):
                target.values[:] = item.values
                if isinstance(item, ArrayData) and item.orig_type != target.orig_type:
                    for child in target.values:
                        if getattr(child, 'orig_type', None) == item.orig_type:
                            child.orig_type = target.orig_type
            elif type(item).__name__ in VALUE_COMPONENTS:
                for key in VALUE_COMPONENTS[type(item).__name__]:
                    setattr(target, key, getattr(item, key))
            else:
                target.value = item.value
                if isinstance(target, UserDataData):
                    target.string = item.string
            if _summary(self.target, target) != self._plan.changes[i]['donor']:
                raise ValueError(f'{name}: the transferred value differs from its donor')
        output = verified_bytes(self.target)
        return output, dict(self.report(), copied_instances=len(mapping), target_instance=self.index + len(mapping))
