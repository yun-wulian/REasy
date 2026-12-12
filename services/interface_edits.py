"""Headless operations on layout and font models using native serializers."""
from copy import deepcopy
from services.resource_edits import edit_array, index, resolve, typed_value


class Icons:
    def __init__(self, domain, raw, path):
        from file_handlers.ift.ift_file import IftFile
        self.file = IftFile.from_bytes(raw)
        self.doc = self.file.require_model()

    def snapshot(self):
        d = self.doc
        return dict(version=d.version, descent=d.descent, font_size=d.font_size, uv_sequence_path=d.uv_sequence_path,
                    entries=[dict(name=e.name, uv_sequence_no=e.uv_sequence_no, uv_pattern_no=e.uv_pattern_no,
                                  width=e.width, height=e.height) for e in d.entries])

    def change(self, op, path, *, value, at=None, source=None, **kwargs):
        from file_handlers.ift.model import IftEntry
        if op != 'set':
            if path != ['entries']:
                raise ValueError('Expected entries')
            if op == 'insert':
                template = dict(name='', uv_sequence_no=0, uv_pattern_no=0, width=0., height=0.)
                if not isinstance(value, dict) or value.keys() != template.keys():
                    raise ValueError('Expected ' + ', '.join(template))
                value = IftEntry(**{k: typed_value(v, value[k]) for k, v in template.items()})
            if op == 'copy':
                entry = deepcopy(self.doc.entries[index(source, len(self.doc.entries))])
                entry.name = typed_value('', value)
                op, value = 'insert', entry
            if op == 'insert' and self.file.find(value.name):
                raise ValueError('Duplicate icon name')
            edit_array(self.doc.entries, op, at, source, value)
            return
        value = typed_value(resolve(self.snapshot(), path), value)
        if len(path) == 1 and path[0] != 'version':
            setattr(self.doc, path[0], value)
        elif len(path) == 3 and path[0] == 'entries':
            if path[2] == 'name' and any(e.name == value and i != int(path[1]) for i, e in enumerate(self.doc.entries)):
                raise ValueError('Duplicate icon name')
            setattr(self.doc.entries[int(path[1])], path[2], value)
        else:
            raise ValueError('Expected a font property or icon entry field')

    def write(self):
        return self.file.write()


def _resource(value):
    if value is None:
        return None
    return typed_value('', value)


class Fonts:
    def __init__(self, domain, raw, path):
        from file_handlers.gcf.gcf_file import GcfFile
        self.file = GcfFile.from_bytes(raw)
        self.doc = self.file.require_model()

    def snapshot(self):
        d = self.doc
        settings = (dict(language_fonts=list(d.language_fonts), color_path=d.color_path, style_path=d.style_path,
                         root_values=list(d.root_values)) if d.language_fonts else
                    dict(delay_language_font_load=d.delay_language_font_load))
        return dict(version=d.version, **settings,
                    default_ruby_size_ratio=d.default_ruby_size_ratio, icon_font_asset_path=d.icon_font_asset_path,
                    asset_language_triplets=[[t.value_0, t.value_1, t.value_2] for t in d.asset_language_triplets],
                    message_asset_paths=list(d.message_asset_paths),
                    font_slots=[dict(language=s.language_name, slot=s.slot_name, asset_paths=list(s.asset_paths),
                                     adjust_scale=list(s.adjust_scale)) for s in d.font_slots],
                    localize_assets=[dict(slot=s.slot_name, slot_index=s.slot, path=s.path) for s in d.localize_assets])

    def change(self, op, path, *, value, at=None, source=None, **kwargs):
        from file_handlers.gcf.model import LocalizeAsset
        from file_handlers.gcf.profiles import gcf_profile
        profile = gcf_profile(self.doc.version_match.layout)
        if op != 'set':
            if path not in (['message_asset_paths'], ['localize_assets']):
                raise ValueError('Expected message_asset_paths or localize_assets')
            if op == 'insert' and path == ['localize_assets']:
                if not isinstance(value, dict) or set(value) != {'slot_index', 'path'}:
                    raise ValueError('Expected slot_index and path')
                slot = typed_value(0, value['slot_index'])
                if not 0 <= slot <= 0xffffffff:
                    raise ValueError('Expected uint32 slot_index')
                value = LocalizeAsset(slot, profile.asset_language_name(slot), 0, _resource(value['path']))
            elif op == 'insert':
                value = _resource(value)
            edit_array(getattr(self.doc, path[0]), op, at, source, value)
            return
        old = resolve(self.snapshot(), path)
        if len(path) == 1 and path[0] in ('delay_language_font_load', 'default_ruby_size_ratio'):
            setattr(self.doc, path[0], typed_value(old, value))
        elif len(path) == 1 and path[0] in ('icon_font_asset_path', 'color_path', 'style_path'):
            setattr(self.doc, path[0], _resource(value))
        elif len(path) == 2 and path[0] in ('message_asset_paths', 'language_fonts'):
            getattr(self.doc, path[0])[int(path[1])] = _resource(value)
        elif len(path) == 3 and path[0] == 'asset_language_triplets':
            setattr(self.doc.asset_language_triplets[int(path[1])], 'value_' + path[2], typed_value(old, value))
        elif len(path) == 2 and path[0] == 'root_values':
            values = list(self.doc.root_values)
            values[int(path[1])] = typed_value(old, value)
            self.doc.root_values = tuple(values)
        elif len(path) == 3 and path[0] == 'localize_assets' and path[2] == 'path':
            self.doc.localize_assets[int(path[1])].path = _resource(value)
        elif len(path) == 4 and path[0] == 'font_slots' and path[2] in ('asset_paths', 'adjust_scale'):
            slot = self.doc.font_slots[int(path[1])]
            values = list(getattr(slot, path[2]))
            values[int(path[3])] = _resource(value) if path[2] == 'asset_paths' else typed_value(old, value)
            setattr(slot, path[2], tuple(values))
        else:
            raise ValueError('Expected a font setting, resource path or scale component')

    def write(self):
        return self.file.write()
