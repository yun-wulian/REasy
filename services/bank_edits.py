"""Motion and camera bank projections, keeping version-specific native fields."""
from dataclasses import asdict
from services.resource_edits import edit, index, resolve


class Bank:
    def __init__(self, domain, raw, path):
        if domain == 'motbank':
            from file_handlers.motbank.motbank_file import MotbankFile, MotlistItem
            self.doc, self.item = MotbankFile(), MotlistItem
            self.paths = ('uvar_path', 'jmap_path')
        else:
            from file_handlers.mcambank.mcambank_file import McambankFile, MotionCameraBankElement
            self.doc, self.item = McambankFile(), MotionCameraBankElement
            self.paths = ('user_variables_path', 'joint_map_path')
        self.doc.read(raw)
        self.defaults = self.fields(self.item())

    @staticmethod
    def fields(item):
        return {k: v for k, v in asdict(item).items() if k != 'offset'}

    def snapshot(self):
        return dict(version=self.doc.version, items=[self.fields(v) for v in self.doc.items],
                    **{k: getattr(self.doc, k) for k in self.paths})

    def change(self, op, path, *, value, at, source):
        data = self.snapshot()
        if op == 'set':
            old = resolve(data, path)
            if path == ['version'] or type(old) not in (int, str) or type(value) is not type(old):
                raise ValueError('Expected a bank entry field or path of the same type')
        elif path != ['items']:
            raise ValueError('Expected items')
        if op == 'insert':
            if not isinstance(value, dict) or not {'path', 'bank_id'} <= value.keys():
                raise ValueError('Supply a bank_id and path')
            if any(k not in self.defaults or type(v) is not type(self.defaults[k]) for k, v in value.items()):
                raise ValueError('Unknown bank field or invalid type')
            value = self.defaults | value
        if op == 'delete':
            path = [*path, index(at, len(data['items']))]
        edit(data, op, path, value=value, at=at, source=source)
        for attr in self.paths:
            setattr(self.doc, attr, data[attr])
        self.doc.items = [self.item(**record) for record in data['items']]

    def write(self):
        return self.doc.write()
