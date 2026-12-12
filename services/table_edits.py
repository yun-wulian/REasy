"""Projections of localized messages, sound event lists and collision filters."""
from dataclasses import asdict
import struct
import uuid

from services.resource_edits import edit, edit_array, index, resolve, typed_value
from utils.resource_file_utils import resource_version_from_path


class Messages:
    def __init__(self, domain, raw, path):
        from file_handlers.msg.msg_handler import MsgHandler
        if not MsgHandler.can_handle(raw):
            raise ValueError('Invalid MSG header')
        self.doc = MsgHandler()
        self.doc.read(raw)

    def snapshot(self):
        return self.doc.to_json_dict()

    def _column(self, data, op, path, value, at, source):
        languages = path[0] == 'languages'
        table = data[path[0]]
        field = 'code' if languages else 'name'
        if op == 'set':
            if len(path) != 3 or path[2] != field:
                raise ValueError(f'Expected {path[0]}/index/{field}')
            row = table[index(path[1], len(table))]
            row[field] = typed_value(row[field], value)
        elif len(path) != 1:
            raise ValueError('Select a column array')
        else:
            default = None
            if op == 'insert':
                if languages:
                    value = dict(code=typed_value(0, value))
                    default = ''
                else:
                    if (not isinstance(value, dict) or not {'name', 'type'} <= value.keys() <= {'name', 'type', 'default'}
                            or type(value['type']) is not int or value['type'] not in (-1, 0, 1, 2)):
                        raise ValueError('Expected name, type (-1, 0, 1, 2) and optional default')
                    default = self.doc._default_attribute_value(value['type'])
                    default = typed_value(default, value.get('default', default))
                    value = dict(name=typed_value('', value['name']), type=value['type'])
            edit_array(table, op, at, source, value)
            if op == 'copy':
                row = table[at if at is not None else -1]
                row[field] = typed_value(row[field], value)
            for entry in data['entries']:
                edit_array(entry['content' if languages else 'attributes'], op, at, source, default)
        if languages:
            for row in table:
                if not 0 <= row['code'] <= 0xffffffff:
                    raise ValueError('Expected an unsigned language code')
                row['name'] = self.doc.get_language_name(row['code'])
        if op in ('set', 'insert', 'copy'):
            changed = table[int(path[1]) if op == 'set' else at if at is not None else -1]
            if sum(item[field] == changed[field] for item in table) != 1:
                raise ValueError(f'Duplicate column {field}')
        self.doc.load_json_dict(data)

    def change(self, op, path, *, value, at, source):
        data = self.snapshot()
        if path[:1] in (['languages'], ['user_params']):
            return self._column(data, op, path, value, at, source)
        if op == 'copy' and path == ['entries']:
            row = data['entries'][index(source, len(data['entries']))]
            value = dict(row, name=typed_value('', value), uuid=str(uuid.uuid4()))
            op = 'insert'
        if op == 'set':
            if (path[:1] != ['entries'] or len(path) < 3 or path[2] not in ('content', 'name', 'SoundID', 'attributes', 'uuid')):
                raise ValueError('Expected a message name, UUID, SoundID, content or attribute')
            value = typed_value(resolve(data, path), value)
            if path[2] == 'uuid':
                value = str(uuid.UUID(value))
                if any(e['uuid'] == value and i != int(path[1]) for i, e in enumerate(data['entries'])):
                    raise ValueError('Duplicate entry UUID')
        elif path != ['entries']:
            raise ValueError('Expected entries')
        elif op == 'delete':
            path = [*path, at]
        elif op == 'insert':
            if (not isinstance(value, dict) or 'name' not in value or not isinstance(value['name'], str)
                    or value.keys() - {'name', 'content', 'attributes', 'SoundID', 'uuid'}):
                raise ValueError('Expected name and optional content, attributes, SoundID or uuid')
            typed_value('', value['name'])
            defaults = [self.doc._default_attribute_value(t) for t in self.doc.userParamTypes]
            for key, old in [('content', [''] * len(self.doc.useLanguages)), ('attributes', defaults), ('SoundID', 0)]:
                value[key] = typed_value(old, value[key]) if key in value else old
            value['uuid'] = str(uuid.UUID(str(value['uuid']))) if 'uuid' in value else str(uuid.uuid4())
            if any(e['uuid'] == value['uuid'] for e in data['entries']):
                raise ValueError('Duplicate entry UUID')
        edit(data, op, path, value=value, at=at, source=source)
        if self.doc._by_hash(self.doc.header['version']):
            if op == 'move':
                raise ValueError('This MSG version orders entries by name')
            data['entries'].sort(key=lambda e: e['name'].lower())
            if op == 'insert' and at is not None and data['entries'][at] is not value:
                raise ValueError('This MSG version orders entries by name. Omit --index')
        self.doc.load_json_dict(data)

    def write(self):
        return self.doc.rebuild()


def _overlay(record, values):
    if not isinstance(values, dict) or values.keys() - record.keys():
        raise ValueError('Unexpected event fields')
    for key, val in values.items():
        if isinstance(record[key], dict):
            _overlay(record[key], val)
        else:
            record[key] = typed_value(record[key], val)


class Events:
    def __init__(self, domain, raw, path):
        from file_handlers.wel.wel_file import WELFile
        self.doc = WELFile()
        if not self.doc.read(raw):
            raise ValueError('Invalid WEL data')

    def snapshot(self):
        return dict(bank_path=self.doc.bank_path, events=[asdict(e) for e in self.doc.events],
                    trailing_data=self.doc.trailing_data.hex())

    def change(self, op, path, *, value, at, source):
        from file_handlers.wel.wel_file import WELEventEntry, WELPrioritySerialized, WELFreeArea
        if op == 'set' and path == ['bank_path']:
            encoded = typed_value('', value).encode('utf-16le')
            if len(encoded) > 512:
                raise ValueError('WEL bank path exceeds 256 UTF-16 units')
            self.doc.bank_path_raw = list(struct.unpack('<256H', encoded.ljust(512, b'\0')))
            return
        data = self.snapshot()
        if op == 'set':
            if len(path) < 3 or path[0] != 'events':
                raise ValueError('Expected events/index/field')
            value = typed_value(resolve(data, path), value)
        elif path != ['events']:
            raise ValueError('Expected events')
        elif op == 'delete':
            path = [*path, at]
        elif op == 'insert':
            record = asdict(WELEventEntry())
            _overlay(record, value)
            value = record
        edit(data, op, path, value=value, at=at, source=source)
        self.doc.events = []
        for record in data['events']:
            record['mPriority'] = WELPrioritySerialized(**record['mPriority'])
            record['mFreeArea'] = WELFreeArea(**record['mFreeArea'])
            self.doc.events.append(WELEventEntry(**record))

    def write(self):
        return self.doc.write()


class Filters:
    def __init__(self, domain, raw, path):
        from file_handlers.cfil.cfil_file import CfilFile
        version = resource_version_from_path(str(path), 'cfil')
        self.doc = CfilFile()
        if version not in (3, 7) or not self.doc.read(raw, version):
            raise ValueError('Expected a valid .cfil.3 or .cfil.7')

    def snapshot(self):
        d = self.doc
        if d.version == 3:
            return dict(version=3, layer_index=d.layer_index, mask_ids=list(d.mask_ids))
        return dict(version=7, status=d.status, layer_guid=str(d.layerGuid), material_guid=str(d.materialIdGuid),
                    attributes=list(map(str, d.materialAttributeGuids)), mask_guids=list(map(str, d.mask_guids)))

    def change(self, op, path, *, value, at, source):
        data = self.snapshot()
        if not path or path[0] == 'version':
            raise ValueError('Expected an editable filter field')
        if op == 'set':
            value = typed_value(resolve(data, path), value)
        elif len(path) != 1 or not isinstance(data.get(path[0]), list):
            raise ValueError('Expected a mask or material attribute array')
        elif op == 'delete':
            path = [*path, index(at, len(data[path[0]]))]
        elif op == 'insert':
            value = typed_value(0 if self.doc.version == 3 else '', value)
        edit(data, op, path, value=value, at=at, source=source)
        if self.doc.version == 3:
            if any(not 0 <= n <= 255 for n in (data['layer_index'], len(data['mask_ids']), *data['mask_ids'])):
                raise ValueError('CFIL 3 stores one-byte indices and counts')
            self.doc.layer_index, self.doc.mask_ids = data['layer_index'], data['mask_ids']
        else:
            self.doc.status = data['status']
            self.doc.layerGuid, self.doc.materialIdGuid = uuid.UUID(data['layer_guid']), uuid.UUID(data['material_guid'])
            self.doc.materialAttributeGuids = list(map(uuid.UUID, data['attributes']))
            self.doc.mask_guids = list(map(uuid.UUID, data['mask_guids']))

    def write(self):
        return self.doc.write()
