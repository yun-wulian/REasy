"""Scalar field edits on a loaded RSZ graph, verified by reopening the candidate."""
import struct

from file_handlers.rsz.inspection import fields_record
from file_handlers.rsz.rsz_data_types import ArrayData, ObjectData, UserDataData, F32Data
from file_handlers.rsz.rsz_file import RszFile
from utils.number_format import parse_integer


def set_scalar_fields(rsz: RszFile, instance: int, assignments) -> bytes:
    """Apply ``FIELD=VALUE`` assignments to one instance and return verified bytes.

    Arrays and object/userdata references need their native structural operations.
    """
    if instance not in rsz.parsed_elements:
        raise ValueError(f'Unknown instance: {instance}')
    fields = rsz.parsed_elements[instance]
    for assignment in assignments:
        name, separator, text = assignment.partition('=')
        name = name.strip()
        if not separator or name not in fields:
            raise ValueError(f'Expected an existing FIELD=VALUE, got {assignment!r}')
        item = fields[name]
        if isinstance(item, (ArrayData, ObjectData, UserDataData)) or not hasattr(item, 'value'):
            raise ValueError(f'{name} is not an editable scalar')
        value = item.value
        if isinstance(value, bool):
            if text.casefold() not in ('true', 'false'):
                raise ValueError(f'{name} expects true or false')
            item.value = text.casefold() == 'true'
        elif isinstance(value, int):
            item.value = parse_integer(text)
        elif isinstance(value, float):
            item.value = float(text)
            if isinstance(item, F32Data):
                item.value = struct.unpack('<f', struct.pack('<f', item.value))[0]
        elif isinstance(value, str):
            item.value = text
        else:
            raise ValueError(f'Unsupported scalar type for {name}')
    return _verified_bytes(rsz)


def _verified_bytes(rsz):
    expected = {index: fields_record(values) for index, values in rsz.parsed_elements.items()}
    output = rsz.build_validated()
    reopened = RszFile()
    reopened.filepath = rsz.filepath
    reopened.type_registry = rsz.type_registry
    reopened.read(output, validate_type_registry=True)
    actual = {index: fields_record(values) for index, values in reopened.parsed_elements.items()}
    if actual != expected or reopened.object_table != rsz.object_table:
        raise ValueError('Reopened RSZ graph differs from the authored fields')
    return output


def plan_transfer(target, donor, fields, *, base=None):
    """Pair instances by explicit indices and fields by native class and field names."""
    from file_handlers.rsz.inspection import type_name
    from services.field_transfer import TransferPlan
    sources = [target, donor] + ([base] if base is not None else [])
    for doc, index in sources:
        if index <= 0 or index not in doc.parsed_elements:
            raise ValueError(f'Unknown instance: {index}')
    types = [type_name(doc, index) for doc, index in sources]
    if len(set(types)) != 1:
        raise ValueError(f'Incompatible RSZ classes: {types}')
    plan = TransferPlan()
    for name in dict.fromkeys(fields):
        items = [doc.parsed_elements[index].get(name) for doc, index in sources]
        for item in items:
            if (isinstance(item, (ArrayData, ObjectData, UserDataData))
                    or type(getattr(item, 'value', None)) not in (int, float, str, bool)):
                raise ValueError(f'{name!r} must exist as a scalar on each selected instance')
        if len({(type(item), type(item.value), getattr(item, 'orig_type', '')) for item in items}) != 1:
            raise ValueError(f'Incompatible RSZ field types for {name!r}')
        plan.compare(items[0].value, items[1].value, base=items[2].value if base else None,
                     field=name, instance=target[1], class_name=types[0])
    return plan


def apply_transfer(target, plan):
    plan.ensure_applicable()
    for row in plan.changes:
        item = target.parsed_elements[row['instance']][row['field']]
        if item.value != row['target']:
            raise ValueError('The target changed after comparison')
    for row in plan.changes:
        target.parsed_elements[row['instance']][row['field']].value = row['donor']
    return _verified_bytes(target)
