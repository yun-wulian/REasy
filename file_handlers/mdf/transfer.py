"""Transfer named material parameters and UV texture bindings into a target layout."""
import struct

from services.field_transfer import TransferPlan
from .mdf_file import MdfFile


def read(raw, name):
    document = MdfFile()
    document.read(raw, str(name))
    return document


def _named(items, name, key):
    matches = [item for item in items if key(item) == name]
    if len(matches) != 1:
        raise ValueError(f'Expected a unique material or field named {name!r}, found {len(matches)}')
    return matches[0]


def _material(doc, name):
    return _named(doc.materials, name, lambda mat: mat.header.mat_name)


def _lookup(material, kind, name):
    if kind == 'texture':
        return _named(material.textures, name, lambda tex: tex.tex_type)
    return _named(material.parameters, name, lambda param: param.name)


def _value(item, kind):
    if kind == 'texture':
        return item.tex_path
    if not 1 <= item.component_count <= 4:
        raise ValueError(f'Unsupported parameter width for {item.name}')
    return item.parameter[:item.component_count]


def _fields(mat):
    return [('parameter', p.name) for p in mat.parameters] + [('texture', t.tex_type) for t in mat.textures]


def inspect_materials(doc):
    return dict(version=doc.file_version, materials=[
        dict(name=mat.header.mat_name, template=mat.header.mmtr_path,
             parameters=[dict(name=p.name, components=p.component_count, value=_value(p, 'parameter'))
                         for p in mat.parameters],
             textures=[dict(name=t.tex_type, path=t.tex_path) for t in mat.textures])
        for mat in doc.materials])


def plan_material(target, donor, material, *, donor_material=None, base=None, parameters=(), textures=()):
    dst = _material(target, material)
    src = _material(donor, donor_material or material)
    old = _material(base, material) if base is not None else None
    selected = [('parameter', p) for p in parameters] + [('texture', t) for t in textures]
    if not selected:
        if dst.header.mmtr_path.casefold() != src.header.mmtr_path.casefold():
            raise ValueError('Different material templates. Select the parameters or texture slots explicitly.')
        selected = _fields(dst)
    plan = TransferPlan()
    for kind, name in dict.fromkeys(selected):
        a, b = (_value(_lookup(mat, kind, name), kind) for mat in (dst, src))
        prior = _value(_lookup(old, kind, name), kind) if old is not None else None
        if kind == 'parameter' and (len(a) != len(b) or prior is not None and len(a) != len(prior)):
            raise ValueError(f'Incompatible parameter widths for {name!r}')
        plan.compare(a, b, base=prior, material=material, kind=kind, field=name)
    return plan


def apply_material(raw, name, plan):
    plan.ensure_applicable()
    if not plan.changes:
        return raw
    doc = read(raw, name)
    candidate = bytearray(raw)
    rewrite = False
    for row in plan.changes:
        mat = _material(doc, row['material'])
        item = _lookup(mat, row['kind'], row['field'])
        if _value(item, row['kind']) != row['target']:
            raise ValueError('The target changed after comparison')
        value = row['donor']
        if row['kind'] == 'texture':
            item.tex_path = value
            rewrite = True
        else:
            item.parameter = tuple(value) + item.parameter[len(value):]
            struct.pack_into(f'<{len(value)}f', candidate, item.param_abs_offset, *value)
    expected = inspect_materials(doc)
    data = doc.write() if rewrite else bytes(candidate)
    reopened = read(data, name)
    if inspect_materials(reopened) != expected or reopened.write() != doc.write():
        raise ValueError('MDF material or binding changed on reopen')
    return data
