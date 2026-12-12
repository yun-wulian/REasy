"""Native texture payloads, DDS conversion, MESH metadata and EFX comparisons."""
import argparse
from pathlib import Path

from services.resource_edits import differences, index
from tools.cli.runtime import EditResult, integer, mutation_parser, read_parser


def register(domains):
    for name in ('tex', 'dds', 'mesh'):
        group = domains.add_parser(name, help=f'Inspect {name.upper()} assets')
        group.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
        commands = group.add_subparsers(dest='command', required=True)
        sub = read_parser(commands, 'query', 'Read format metadata')
        sub.set_defaults(inspect=mesh if name == 'mesh' else texture)
        if name == 'mesh':
            from .mesh import register as register_mesh
            register_mesh(commands)
            continue
        sub = read_parser(commands, 'validate', 'Decode all 2D images and mip levels')
        sub.set_defaults(inspect=texture)
        if name == 'tex':
            sub = mutation_parser(commands, 'export-dds', 'Export one 2D image with all mip levels')
            sub.set_defaults(run=export_dds)
        else:
            sub = mutation_parser(commands, 'encode-tex28', 'Re-encode one decoded DDS image as a 2D TEX 28')
            sub.add_argument('--compression', choices=('bc7', 'rgba8'), required=True)
            sub.add_argument('--color-space', choices=('srgb', 'linear'), required=True)
            sub.set_defaults(run=encode)
        sub.add_argument('--image', type=integer, default=0)


def register_efx(commands):
    for name in ('validate', 'diff'):
        sub = read_parser(commands, name, f'{name.title()} the native EFX structure')
        if name == 'diff':
            sub.add_argument('--other', type=Path, required=True)
        sub.set_defaults(inspect=effect)


def effect(args):
    from .efx import document_data, load_editable
    doc = load_editable(args.source)
    if args.command == 'validate':
        data = doc.build_validated()
        return dict(valid=True, identical=data == args.source.read_bytes(), version=doc.version)
    return dict(changes=list(differences(document_data(doc), document_data(load_editable(args.other)))))


def mesh(args):
    from file_handlers.mesh.mesh_handler import MeshHandler
    doc = MeshHandler.from_bytes(str(args.source.resolve()), args.source.read_bytes()).mesh
    return dict(version=doc.header.version, materials=doc.material_names, joint_count=doc.joint_count,
                streaming_loaded=doc.streaming_data_loaded, streaming_buffers=doc.streaming_buffer_count,
                meshes=[dict(bounds=m.bounding_box, uv_count=m.uv_count, lods=[
                    dict(level=lod.lod_level, groups=[
                        dict(id=g.group_id, vertices=g.vertex_count, faces=g.face_count,
                             submeshes=[dict(material=s.material_index, indices=s.indices_count,
                                             vertices=s.vert_count) for s in g.submeshes])
                        for g in lod.mesh_groups])
                    for lod in m.lods]) for m in doc.meshes])


def _tex(path):
    from file_handlers.tex.tex_handler import TexHandler
    handler = TexHandler()
    handler.filepath = str(path)
    handler.read(path.read_bytes())
    h = handler.tex.header
    if h.width <= 0 or h.height <= 0 or h.image_count < 1 or h.mip_count < 1:
        raise ValueError('Invalid TEX dimensions or counts')
    return handler


def texture(args):
    from file_handlers.tex.texture_decoder import dds_info, decode_tex_mip, decode_dds_mip
    from file_handlers.tex.dxgi import dxgi_name
    if args.domain == 'tex':
        tex = _tex(args.source).tex
        h = tex.header
        report = dict(version=h.version, width=h.width, height=h.height, depth=h.depth,
                      images=h.image_count, mips=h.mip_count, format=h.format)
    else:
        raw = args.source.read_bytes()
        info = dds_info(raw)
        report = dict(width=info.width, height=info.height, depth=info.depth,
                      images=info.image_count, mips=info.mip_count, format=info.dxgi_format)
    report['format_name'] = dxgi_name(report['format'])
    if args.command == 'validate':
        if report.get('depth', 1) > 1:
            raise ValueError('Only 2D image validation is supported')
        for image in range(report['images']):
            for level in range(report['mips']):
                if args.domain == 'tex':
                    decode_tex_mip(tex, image, level)
                else:
                    decode_dds_mip(raw, level, image)
        report['valid'] = True
    return report


def export_dds(args):
    from file_handlers.tex.texture_decoder import decode_dds_mip, decode_tex_mip
    handler = _tex(args.source)
    h = handler.tex.header
    if h.depth > 1:
        raise ValueError('Only 2D images can be exported')
    image = index(args.image, h.image_count)
    data = handler.build_dds_bytes(image)
    for level in range(h.mip_count):
        if decode_dds_mip(data, level) != decode_tex_mip(handler.tex, image, level):
            raise ValueError(f'DDS differs at level {level}')
    return EditResult(data, dict(image=image, mips=h.mip_count, format=h.format))


def encode(args):
    import numpy as np
    from file_handlers.tex.texture_decoder import dds_info, decode_dds_mip
    from file_handlers.tex.tex_encoder import encode_tex28
    data = args.source.read_bytes()
    info = dds_info(data)
    if info.depth > 1:
        raise ValueError('Only 2D images can be encoded')
    levels = info.mip_count
    image = index(args.image, info.image_count)
    mips = []
    for level in range(levels):
        mip = decode_dds_mip(data, level, image)
        mips.append(np.frombuffer(mip.rgba, np.uint8).reshape(mip.height, mip.width, 4))
    result = encode_tex28(mips, compression=args.compression, srgb=args.color_space == 'srgb')
    return EditResult(result, dict(image=image, mips=levels, compression=args.compression,
                                   color_space=args.color_space))
