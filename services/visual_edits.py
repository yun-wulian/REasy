"""Native shader, texture binding and texture animation edits."""
from copy import deepcopy
from dataclasses import asdict
from services.resource_edits import edit, edit_array, index, resolve, typed_value
from utils.resource_file_utils import resource_version_from_path


class Materials:
    def __init__(self, domain, raw, path):
        from file_handlers.mdf.mdf_file import MdfFile
        self.doc = MdfFile()
        self.doc.read(raw, str(path))

    def snapshot(self):
        return dict(version=self.doc.file_version, layout=self.doc.layout, materials=[
            dict(name=m.header.mat_name, mmtr_path=m.header.mmtr_path, material_flags=m.header.material_flags,
                 shader_type=m.header.shader_type,
                 parameters=[dict(name=p.name, value=list(p.parameter[:p.component_count]), gap=p.gap_size,
                                  locked=p.component_locked) for p in m.parameters],
                 textures=[dict(type=t.tex_type, path=t.tex_path, locked=t.locked) for t in m.textures],
                 gpu_buffers=[[k.name, v.name] for k, v in m.gpu_buffers],
                 shader_lod_redirects=[dict(counts=list(a), elements=list(b)) for a, b in m.shader_lod_redirects],
                 bake_texture_array_size=m.header.BakeTextureArraySize)
            for m in self.doc.materials])

    def _new(self, collection, value):
        from file_handlers.mdf.mdf_file import MatData, TexHeader, ParamHeader, GpbfHeader
        if collection == 'gpu_buffers':
            if self.doc.file_version < 19:
                raise ValueError('GPU buffers require MDF2 version 19 or newer')
            key, data = typed_value(['', ''], value)
            return GpbfHeader(name=key), GpbfHeader(name=data)
        if not isinstance(value, dict):
            raise ValueError(f'Expected an object for {collection}')
        if collection == 'materials' and set(value) <= {'name', 'mmtr_path', 'shader_type', 'material_flags'}:
            mat = MatData()
            mat.header.mat_name = typed_value('', value.get('name'))
            mat.header.mmtr_path = typed_value('', value.get('mmtr_path'))
            for name in ('shader_type', 'material_flags'):
                if name in value:
                    setattr(mat.header, name, typed_value(0, value[name]))
            return mat
        if collection == 'textures' and set(value) <= {'type', 'path', 'locked'}:
            return TexHeader(tex_type=typed_value('', value.get('type')), tex_path=typed_value('', value.get('path')),
                             locked=typed_value(0, value.get('locked', 0)))
        if collection == 'parameters' and set(value) <= {'name', 'value', 'gap', 'locked'}:
            parts = value.get('value')
            if not isinstance(parts, list) or not 1 <= len(parts) <= 4:
                raise ValueError('Expected one to four parameter components')
            gap = typed_value(0, value.get('gap', 0))
            if gap < 0 or gap % 4:
                raise ValueError('Parameter gaps must be nonnegative multiples of four bytes')
            values = typed_value([0.] * len(parts), parts)
            result = ParamHeader(name=typed_value('', value.get('name')), gap_size=gap, component_count=len(values),
                                 component_locked=typed_value(0, value.get('locked', 0)),
                                 parameter=tuple(values + [0.] * (4 - len(values))))
            result._layout_locked = True
            return result
        if collection == 'shader_lod_redirects' and set(value) == {'counts', 'elements'}:
            if self.doc.file_version < 31:
                raise ValueError('Shader LOD redirects require version 31 or newer')
            if not all(isinstance(a, list) and all(type(n) is int for n in a) for a in value.values()):
                raise ValueError('Expected integer count and element arrays')
            return value['counts'], value['elements']
        raise ValueError(f'Unexpected fields in {collection}')

    def _array(self, op, path, value, at, source, name, donor):
        if path == ['materials']:
            table, mat = self.doc.materials, None
        elif (len(path) == 3 and path[0] == 'materials' and
              path[2] in ('parameters', 'textures', 'gpu_buffers', 'shader_lod_redirects')):
            mat = self.doc.materials[index(path[1], len(self.doc.materials))]
            table = getattr(mat, path[2])
        else:
            raise ValueError('Select materials or one of its child tables')
        if donor is not None and mat is not None:
            raise ValueError('Cross-file copying requires the materials table')
        if op == 'insert':
            table.insert(index(at, len(table), insert=True), self._new(path[-1], value))
        elif op == 'copy':
            if donor is not None and (donor.file_version, donor.layout) != (self.doc.file_version, self.doc.layout):
                raise ValueError('For a different MDF layout, use mdf adapt with a target template')
            originals = donor.materials if donor is not None else table
            item = deepcopy(originals[index(source, len(originals))])
            if name is not None:
                if not name or '\0' in name:
                    raise ValueError('Expected a nonempty name')
                if mat is None:
                    item.header.mat_name = name
                elif path[2] == 'textures':
                    item.tex_type = name
                elif path[2] == 'parameters':
                    item.name = name
                elif path[2] == 'gpu_buffers':
                    item[0].name = name
                else:
                    raise ValueError('Shader LOD redirects have no name')
            table.insert(index(at, len(table), insert=True), item)
        elif op == 'move':
            position = index(at, len(table))
            table.insert(position, table.pop(index(source, len(table))))
        elif op == 'delete':
            del table[index(at, len(table))]
        if mat is None and op in ('insert', 'copy'):
            names = [m.header.mat_name for m in table]
            if not all(names) or len(set(names)) != len(names):
                raise ValueError('Use a unique material name')
        if mat is not None and path[2] == 'shader_lod_redirects':
            mat.header.shaderLODNum = len(table)

    def change(self, op, path, *, value, at=None, source=None, name=None, donor=None):
        if op != 'set':
            return self._array(op, path, value, at, source, name, donor)
        if len(path) < 3 or path[0] != 'materials':
            raise ValueError('Expected materials/index/field')
        view = self.snapshot()
        value = typed_value(resolve(view, path), value)
        edit(view, 'set', path, value=value)
        pos = index(path[1], len(self.doc.materials))
        mat = self.doc.materials[pos]
        if path[2:] == ['bake_texture_array_size']:
            mat.header.BakeTextureArraySize = value
            return
        if path[2:] in (['name'], ['mmtr_path'], ['material_flags'], ['shader_type']):
            setattr(mat.header, 'mat_name' if path[2] == 'name' else path[2], value)
        elif len(path) == 5 and path[2] == 'textures' and path[4] in ('type', 'path'):
            tex = mat.textures[int(path[3])]
            setattr(tex, 'tex_' + path[4], value)
        elif len(path) == 5 and path[2] == 'textures' and path[4] == 'locked':
            mat.textures[int(path[3])].locked = value
        elif len(path) == 5 and path[2] == 'parameters' and path[4] in ('name', 'locked', 'gap'):
            if path[4] == 'gap' and (value < 0 or value % 4):
                raise ValueError('Parameter gaps must be nonnegative multiples of four bytes')
            setattr(mat.parameters[int(path[3])],
                    {'name': 'name', 'locked': 'component_locked', 'gap': 'gap_size'}[path[4]], value)
        elif len(path) == 5 and path[2] == 'gpu_buffers':
            mat.gpu_buffers[int(path[3])][int(path[4])].name = value
        elif len(path) in (5, 6) and path[2] == 'shader_lod_redirects':
            slot = int(path[3])
            record = view['materials'][pos]['shader_lod_redirects'][slot]
            mat.shader_lod_redirects[slot] = (record['counts'], record['elements'])
        elif len(path) in (5, 6) and path[2] == 'parameters' and path[4] == 'value':
            slot = int(path[3])
            param = mat.parameters[slot]
            components = view['materials'][pos]['parameters'][slot]['value']
            if not 1 <= param.component_count <= len(param.parameter):
                raise ValueError('Unsupported parameter layout')
            param.parameter = tuple(components) + tuple(param.parameter[param.component_count:])
        else:
            raise ValueError('Expected a material field, texture type/path or parameter value')

    def write(self):
        return self.doc.write()


def _pattern(p):
    fields = asdict(p)
    fields.pop('cutout_uv_count')
    fields['cutout_uvs'] = [list(pair) for pair in p.cutout_uvs]
    return fields


class TextureAnimation:
    def __init__(self, domain, raw, path):
        from file_handlers.uvs.uvs_file import UvsFile
        self.doc = UvsFile()
        version = resource_version_from_path(str(path), 'uvs')
        if version is None:
            raise ValueError('Expected .uvs.<version>')
        self.doc.read(raw, version)

    def snapshot(self):
        return dict(version=self.doc.version, attributes=self.doc.effective_attributes(),
                    textures=[{k: getattr(t, k) for k in ('path', 'normal_path', 'specular_path', 'alpha_path')}
                              for t in self.doc.textures],
                    sequences=[dict(patterns=[_pattern(p) for p in s.patterns]) for s in self.doc.sequences])

    def change(self, op, path, *, value, at, source):
        from file_handlers.uvs.uvs_file import UvsPattern, UvsSequence, UvsTexture
        if op != 'set' and path == ['textures']:
            textures = self.doc.textures
            old = list(textures)
            if op == 'insert':
                if not isinstance(value, dict) or value.keys() - {'path', 'normal_path', 'specular_path', 'alpha_path'}:
                    raise ValueError('Expected UVS texture paths')
                value = UvsTexture(**{k: typed_value('', v) for k, v in value.items()})
            edit_array(textures, op, at, source, value)
            positions = {id(t): i for i, t in enumerate(textures)}
            for seq in self.doc.sequences:
                for pat in seq.patterns:
                    if pat.texture_index != -1:
                        original = old[index(pat.texture_index, len(old))]
                        pat.texture_index = positions.get(id(original), -1)
            return
        if op != 'set' and path == ['sequences']:
            if op == 'insert' and (not isinstance(value, dict) or value.keys() - {'patterns'}
                                   or not isinstance(value.get('patterns', []), list)):
                raise ValueError('Expected a sequence with optional patterns')
            rows = self.doc.sequences
            edit_array(rows, op, at, source, UvsSequence())
            if op == 'insert':
                for pattern in value.get('patterns', []):
                    self.change('insert', ['sequences', str(at if at is not None else len(rows) - 1), 'patterns'],
                                value=pattern, at=None, source=None)
            return
        if op == 'set':
            view = self.snapshot()
            value = typed_value(resolve(view, path), value)
            if path == ['attributes']:
                self.doc.header.attributes = value
                return
            if len(path) == 3 and path[0] == 'textures':
                setattr(self.doc.textures[int(path[1])], path[2], value)
                return
        if len(path) < 3 or path[0] != 'sequences' or path[2] != 'patterns':
            raise ValueError('Expected sequences/index/patterns')
        seq = self.doc.sequences[index(path[1], len(self.doc.sequences))]
        patterns = seq.patterns
        if op != 'set' and len(path) == 5 and path[4] == 'cutout_uvs':
            pattern = patterns[index(path[3], len(patterns))]
            edit_array(pattern.cutout_uvs, op, at, source, typed_value([0., 0.], value) if op == 'insert' else None)
            return
        if op == 'set' and len(path) >= 5:
            pattern = patterns[int(path[3])]
            row = _pattern(pattern)
            edit(row, op, path[4:], value=value)
            setattr(pattern, path[4], row[path[4]])
        elif op == 'insert' and len(path) == 3:
            pattern = UvsPattern()
            defaults = _pattern(pattern)
            if not isinstance(value, dict) or value.keys() - defaults.keys():
                raise ValueError('Expected UVS pattern fields')
            for key, item in value.items():
                if key == 'cutout_uvs':
                    if not isinstance(item, list):
                        raise ValueError('Expected UV pairs')
                    pattern.cutout_uvs = [typed_value([0., 0.], pair) for pair in item]
                else:
                    setattr(pattern, key, typed_value(defaults[key], item))
            patterns.insert(index(at, len(patterns), insert=True), pattern)
        elif op in ('delete', 'copy', 'move') and len(path) == 3:
            target = ['patterns', at] if op == 'delete' else ['patterns']
            edit({'patterns': patterns}, op, target, source=source, at=at)
            return
        else:
            raise ValueError('Use a pattern array for structural edits or a field path for set')
        if pattern.texture_index != -1:
            index(pattern.texture_index, len(self.doc.textures))

    def write(self):
        return self.doc.write()
