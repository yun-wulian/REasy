"""Encode generated, linear-layout 2D Rise TEX 28 textures."""
import struct

import numpy as np

from .tex_file import TexFile, TEX_MAGIC


def encode_tex28(mips, *, compression='bc7', srgb=True):
    if compression not in ('bc7', 'rgba8'):
        raise ValueError('Compression must be bc7 or rgba8')
    if not mips or len(mips) > 15:
        raise ValueError('TEX 28 requires 1–15 mip levels')
    height, width = mips[0].shape[:2]
    if not 1 <= width <= 16384 or not 1 <= height <= 16384:
        raise ValueError('Texture dimensions must be between 1 and 16384')
    payloads, table = [], []
    offset = 40 + 16 * len(mips)
    for level, mip in enumerate(mips):
        w, h = max(1, width >> level), max(1, height >> level)
        if mip.shape != (h, w, 4) or mip.dtype != np.uint8:
            raise ValueError(f'Invalid RGBA8 mip dimensions or dtype at level {level}')
        if compression == 'bc7':
            import fasttexenc
            raw = fasttexenc.encode(99 if srgb else 98, np.ascontiguousarray(mip), w, h)
            pitch = ((w + 3) // 4) * 16
            expected = pitch * ((h + 3) // 4)
        else:
            raw = mip.tobytes()
            pitch, expected = w * 4, w * h * 4
        if len(raw) != expected:
            raise ValueError('Texture encoder returned an invalid payload size')
        table.append(struct.pack('<qii', offset, pitch, len(raw)))
        payloads.append(raw)
        offset += len(raw)
    format_id = (99 if srgb else 98) if compression == 'bc7' else (29 if srgb else 28)
    header = struct.pack('<IihhhBBiiIi', TEX_MAGIC, 28, width, height, 1, 1, len(mips) * 16, format_id, -1, 0, 256)
    data = header + bytes(8) + b''.join(table + payloads)
    check = TexFile()
    if not check.read(data, file_version=28):
        raise ValueError('Encoded TEX failed to reopen')
    for level, payload in enumerate(payloads):
        if check.read_mip_level(level) != payload:
            raise ValueError(f'Encoded TEX mip {level} did not round-trip')
    return data
