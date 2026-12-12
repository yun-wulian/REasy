"""Headless GUIR 430033. Keep native declaration bytes and untouched CLIPs."""
import struct

from utils.hash_util import murmur3_hash_utf16le
from file_handlers.motion.binary import ReadContext
from file_handlers.motion.mhr.codec import MHR_PROFILE
from file_handlers.motion.mot_clip.edit_v43 import ClipGraph
from file_handlers.motion.mot_clip.parser_v43 import CompactClipV43Parser
from .dmc5.codec import Dmc5GuiCodec, Reader
from .dmc5.serializer import Dmc5GuiSerializer, _Builder
from .errors import GuiFormatError
from .layout_model import GuiAnimation, GuiBinding, GuiDocument, GuiObject
from .property_types import SIGNED_FORMATS


class Layout430033(Dmc5GuiCodec):
    """Use the shared symbol and property payload codecs with version-specific strides."""

    def __init__(self, data, source):
        self.source = source
        self.data = bytes(data)
        self.r = r = Reader(self.data, source)
        self._objects = {}
        self._animations = {}
        self._clips = {}
        self._graphs = {}
        self._states = []
        self._clip_context = ReadContext.from_bytes(self.data, source)
        self._clip_parser = CompactClipV43Parser(MHR_PROFILE)
        version, magic, root, metadata, bindings, params, imports, assets = r.unpack('<I4s6Q', 0, 'GUIR header')
        if (version, magic) != (430033, b'GUIR') or root != 56:
            raise GuiFormatError('Expected GUIR 430033')
        self._empty_metadata(metadata)
        if (r.unpack('<9Q', params, 'parameter tables') != (params + 24, params + 40, params + 56, *([0] * 6))
                or params + 72 != imports):
            raise GuiFormatError('Unsupported GUIR parameter tables')
        view, self.symbols_at = self._root(root)
        symbols = [self._symbol(pos) for pos in self.symbols_at]
        root_object = self._object(view) if view else None
        cursor = root + 24 + len(symbols) * 8
        for pos in self.symbols_at:
            for field in (32, 40):
                ptr = r.u64(pos + field, 'symbol list')
                cursor = max(cursor, ptr + 8 + r.u32(ptr, 'list length') * 8)
        for pos in sorted(self._objects):
            if pos != cursor:
                raise GuiFormatError('Unsupported object declaration layout')
            defaults = r.u64(pos + 80, 'defaults')
            cursor = defaults + 8 + 32 * len(self._objects[pos].animation_defaults)
        self.prefix_end = cursor
        for pos in sorted(self._animations):
            if cursor != pos:
                raise GuiFormatError('Unexpected GUI animation declaration boundary')
            cursor = self._clips[pos].physical_end
            transition = r.u64(pos + 32, 'transition')
            if transition:
                if transition not in self._animations:
                    raise GuiFormatError('Missing animation transition target')
                self._animations[pos].transition = self._animations[transition]
        if cursor != metadata:
            raise GuiFormatError('Unexpected GUI metadata boundary')
        self.document = GuiDocument(version, root_object, symbols, self._bindings(bindings),
                                    self._paths(imports, 'imports'), self._paths(assets, 'assets'), source,
                                    [self._objects[p] for p in sorted(self._objects)],
                                    [self._animations[p] for p in sorted(self._animations)])
        self.document.validate_relationships()

    def _check_animation_states(self, name, distinct, animations):
        if distinct > len(animations):
            raise GuiFormatError('Invalid GUI animation state count')
        # Parallel animation layers can use different names in the same slot.
        self._states.append((distinct, [item.name for item in animations]))

    def _object(self, offset):
        if offset in self._objects:
            return self._objects[offset]
        r = self.r
        name, kind, props, order, defaults, states, special, flags = r.unpack('<8Q', offset + 48, 'GUI object')
        count, records = r.table(props, 32, 'object properties')
        if (states or props != offset + 112 or order != records + 32 * count
                or defaults != (order + 2 * count + 7) & ~7):
            raise GuiFormatError('Unsupported GUI object layout or state references')
        obj = GuiObject(r.guid(offset, 'instance'), r.guid(offset + 16, 'prototype'),
                        r.utf16(name, 'name'), r.ascii(kind, 'type'),
                        self._properties(props, 'properties'), self._properties(defaults, 'defaults'))
        if special:
            if obj.type_name == 'via.gui.TextureSet':
                obj.special_data = self._texture_set(special)
            elif obj.type_name in ('via.gui.Scale9Grid', 'via.gui.BlurFilter'):
                obj.special_data = self._nine_slice(special)
            else:
                raise GuiFormatError(f'Unsupported GUI special data for {obj.type_name}')
        self._objects[offset] = obj
        return obj

    def _properties(self, offset, what):
        count, base = self.r.table(offset, 32, what)
        return [self._property(base + i * 32, what) for i in range(count)]

    def _bindings(self, offset):
        count, base = self.r.table(offset, 48, 'bindings')
        result = []
        for at in range(base, base + count * 48, 48):
            path, kind = self.r.unpack('<QQ', at, 'binding')
            result.append(GuiBinding(self.r.utf16(path, 'binding path'), self.r.ascii(kind, 'binding type'),
                                     self._property(at + 16, 'binding')))
        return result

    def _animation(self, offset):
        if offset not in self._animations:
            r = self.r
            loop, path = r.unpack('<QQ', offset + 16, 'animation')
            if loop not in (0, 1):
                raise GuiFormatError('Invalid animation loop flag')
            parsed = self._clip_parser.parse_result(self._clip_context, offset + 40,
                                                    pointer_base=offset + 40, gui_embedded=True)
            self._clips[offset] = parsed
            self._animations[offset] = GuiAnimation(r.guid(offset, 'animation'), r.utf16(path, 'name'),
                                                    bool(loop), parsed.clip)
        return self._animations[offset]

    def edit_clip(self, animation):
        pos = next(p for p, item in self._animations.items() if item is animation)
        if pos not in self._graphs:
            self._graphs[pos] = ClipGraph(self.data, self._clips[pos])
            animation.clip = self._graphs[pos].clip
        return self._graphs[pos]

    @staticmethod
    def _write_property(builder, offset, prop):
        Dmc5GuiSerializer._property(builder, offset, prop)
        if prop.type in SIGNED_FORMATS:
            builder.pack('<q', offset + 16, prop.value)

    def write(self):
        doc = self.document
        doc.validate_relationships()
        b = _Builder()
        # GUIDs, opaque flags, ordering tables, property hashes and symbol ownership stay intact.
        b.data[:] = self.data[:self.prefix_end]
        for pos, symbol in zip(self.symbols_at, doc.symbols, strict=True):
            b.utf16(pos + 16, symbol.name)
            b.ascii(pos + 24, symbol.type_name)
        for pos in sorted(self._objects):
            obj = self._objects[pos]
            b.utf16(pos + 48, obj.name)
            b.ascii(pos + 56, obj.type_name)
            for field, rows in ((64, obj.properties), (80, obj.animation_defaults)):
                table = self.r.u64(pos + field, 'property table')
                if self.r.u64(table, 'property count') != len(rows):
                    raise GuiFormatError('Cannot resize GUI object properties')
                for i, prop in enumerate(rows):
                    at = table + 8 + i * 32
                    b.pack('<Q', at + 16, 0)
                    self._write_property(b, at, prop)
            if obj.special_data is not None:
                b.reference(pos + 96, 'special', Dmc5GuiSerializer._special_payload(obj.special_data), intern=False)
        offsets = {}
        for pos in sorted(self._animations):
            animation = self._animations[pos]
            payload = (self._graphs[pos].build(origin_offset=0, pointer_base=0, gui_embedded=True)
                       if pos in self._graphs else self.data[pos + 40:self._clips[pos].physical_end])
            at = offsets[animation] = b.reserve(40)
            b.pack('<16sQ', at, animation.guid.bytes_le, animation.loop)
            b.utf16(at + 24, animation.name)
            b.data.extend(payload)
        for animation, at in offsets.items():
            if animation.transition is not None:
                b.pack('<Q', at + 32, offsets[animation.transition])
        for pos, symbol, (distinct, names) in zip(self.symbols_at, doc.symbols, self._states, strict=True):
            table = self.r.u64(pos + 40, 'animation list')
            if names != [item.name for item in symbol.animations]:
                if distinct != len(set(names)):
                    raise GuiFormatError('Cannot rename a state with ambiguous layer ownership')
                distinct = len(symbol.animation_states())
            b.pack('<II', table, len(symbol.animations), distinct)
            for i, animation in enumerate(symbol.animations):
                b.pack('<Q', table + 8 + i * 8, offsets[animation])
        metadata = b.reserve(8)
        bindings = b.reserve(8 + 48 * len(doc.bindings))
        b.pack('<Q', bindings, len(doc.bindings))
        for i, binding in enumerate(doc.bindings):
            at = bindings + 8 + i * 48
            b.utf16(at, binding.target_path)
            b.ascii(at + 8, binding.target_type)
            self._write_property(b, at + 16, binding.property)
            b.pack('<Q', at + 40, murmur3_hash_utf16le(binding.property.name))
        params = b.reserve(72)
        b.pack('<3Q', params, params + 24, params + 40, params + 56)
        imports = Dmc5GuiSerializer._string_list(b, doc.imported_gui_paths)
        assets = Dmc5GuiSerializer._string_list(b, doc.asset_paths)
        b.pack('<5Q', 16, metadata, bindings, params, imports, assets)
        return b.finish()
