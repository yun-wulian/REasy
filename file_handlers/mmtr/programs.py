"""Bounded SDF program inspection and relocation for the 264-byte DXBC layout."""
from dataclasses import dataclass
from hashlib import sha256
import struct

from .skinning_contract import DMC5_MMTR_PROFILE, SDF_MAGIC, DXBC_MAGIC, MmtrContractError

STRIDE = DMC5_MMTR_PROFILE.program_size
POINTERS = DMC5_MMTR_PROFILE.vertex_shader_offset - 8
SIZES = DMC5_MMTR_PROFILE.vertex_shader_size_offset - 4
STAGES = {0: 'pixel', 1: 'vertex', 2: 'geometry', 3: 'hull', 4: 'domain', 5: 'compute'}
INTERFACE = {b'ISGN', b'ISG1', b'OSGN', b'OSG1', b'OSG5', b'PCSG', b'PSG1',
             b'RDEF', b'PSV0', b'RTS0', b'SFI0'}


@dataclass(frozen=True)
class Shader:
    offset: int
    size: int
    digest: str
    version: int
    chunks: tuple[str, ...]
    interface: tuple[tuple[bytes, str], ...]

    def summary(self):
        return dict(offset=self.offset, size=self.size, sha256=self.digest,
                    stage=STAGES.get(self.version >> 16, 'unknown'),
                    model=f'{(self.version >> 4) & 15}.{self.version & 15}', chunks=self.chunks)


def _shader(data, offset, size):
    view = memoryview(data)[offset:offset + size]
    if size < 32 or len(view) != size or view[:4] != DXBC_MAGIC:
        raise MmtrContractError(f'Invalid DXBC extent at {offset}')
    total, count = struct.unpack_from('<II', view, 24)
    if total != size or count > (size - 32) // 4:
        raise MmtrContractError('Invalid DXBC chunk table')
    signatures, chunks, spans, version = [], [], [], None
    for i in range(count):
        start = struct.unpack_from('<I', view, 32 + i * 4)[0]
        if not 32 + 4 * count <= start <= size - 8:
            raise MmtrContractError(f'Invalid DXBC chunk pointer {i}')
        tag, length = struct.unpack_from('<4sI', view, start)
        stop = start + 8 + length
        if stop > size:
            raise MmtrContractError('DXBC chunk exceeds the shader extent')
        spans.append((start, stop))
        chunks.append(tag.decode('ascii'))
        if tag in INTERFACE:
            signatures.append((tag, sha256(view[start:stop]).hexdigest()))
        if tag in (b'DXIL', b'SHDR', b'SHEX'):
            if version is not None or length < 4:
                raise MmtrContractError('Ambiguous or truncated shader code')
            version = struct.unpack_from('<I', view, start + 8)[0]
    spans.sort()
    if version is None or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        raise MmtrContractError('Missing shader code or overlapping DXBC chunks')
    return Shader(offset, size, sha256(view).hexdigest(), version, tuple(chunks), tuple(sorted(signatures)))


class Programs:
    def __init__(self, data):
        if len(data) < 16 or data[:4] != SDF_MAGIC:
            raise MmtrContractError('Expected an SDF material template')
        self.raw = data
        self.targets, self.programs, self.base = struct.unpack_from('<HHQ', data, 4)
        count = self.targets * self.programs
        if not count or not 16 + STRIDE * count <= self.base < len(data):
            raise MmtrContractError('Unsupported SDF program table')
        self.shaders = {}
        self.records = []
        for i in range(count):
            row = {}
            start = 16 + i * STRIDE
            for slot in range(7):
                offset = struct.unpack_from('<Q', data, start + POINTERS + 8 * slot)[0]
                length = struct.unpack_from('<I', data, start + SIZES + 4 * slot)[0]
                if offset == length == 0:
                    continue
                if offset < self.base or offset + length > len(data):
                    raise MmtrContractError(f'Unsupported or invalid shader span at record {i}, slot {slot}')
                if offset not in self.shaders:
                    self.shaders[offset] = _shader(data, offset, length)
                shader = self.shaders[offset]
                if shader.size != length:
                    raise MmtrContractError('Inconsistent shader lengths for one pointer')
                row[slot] = shader
            self.records.append(row)
        spans = sorted((offset, offset + shader.size) for offset, shader in self.shaders.items())
        if not spans or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
            raise MmtrContractError('Missing or overlapping shader payloads')

    def get(self, record, slot):
        if not 0 <= record < len(self.records) or slot not in self.records[record]:
            raise MmtrContractError(f'No shader at record {record}, slot {slot}')
        return self.records[record][slot]

    def payload(self, shader):
        return self.raw[shader.offset:shader.offset + shader.size]

    def summary(self):
        return dict(targets=self.targets, programs=self.programs, records=len(self.records),
                    shader_count=len(self.shaders), stride=STRIDE, binary_offset=self.base)


def compare(target, donor):
    tags = {tag for tag, _ in target.interface}
    complete = bool(tags & {b'RDEF', b'PSV0'})
    return dict(model_match=target.version == donor.version,
                reflection_match=target.interface == donor.interface, binding_metadata=complete,
                same_code=target.digest == donor.digest)


def replace_shader(target, record, slot, donor, donor_record):
    """Replace a program-local shader, preserving aliases in the same program."""
    before = target.get(record, slot)
    after = donor.get(donor_record, slot)
    evidence = compare(before, after)
    if not all(evidence[key] for key in ('model_match', 'reflection_match', 'binding_metadata')):
        raise MmtrContractError('Shader model or reflected interface is incompatible or incomplete')
    data = bytearray(target.raw)
    payload = donor.payload(after)
    offset = next((s.offset for s in target.shaders.values() if s.digest == after.digest), None)
    if offset is None:
        offset = len(data)
        data.extend(payload)
    aliases = [i for i, shader in target.records[record].items() if shader.offset == before.offset]
    start = 16 + record * STRIDE
    for i in aliases:
        struct.pack_into('<Q', data, start + POINTERS + i * 8, offset)
        struct.pack_into('<I', data, start + SIZES + i * 4, after.size)
    output = bytes(data)
    check = Programs(output)
    for n, row in enumerate(target.records):
        for i, original in row.items():
            expected = after if n == record and i in aliases else original
            if check.get(n, i).digest != expected.digest:
                raise MmtrContractError(f'Shader mismatch at program {n}, slot {i}')
    return output, dict(record=record, slots=aliases, **evidence, warning='Experimental shader replacement. Verify in game.')
