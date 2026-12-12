"""MESH and MDF inputs for the Rise preview. Both renderers consume the same triangles."""
from dataclasses import dataclass
import struct

import numpy as np

from utils.resource_file_utils import resource_version_from_path
from .hit_preview import _linear_texture, _rotation, _WHITE


def _resource(resolve, path):
    found = resolve(path)
    if not found:
        raise ValueError(f"Missing effect resource: {path}")
    return found


def _texture(path, resolve, cache):
    from file_handlers.tex.tex_file import TexFile
    from file_handlers.tex.texture_decoder import decode_tex_mip
    if path not in cache:
        source, data = _resource(resolve, path)
        tex = TexFile()
        if not tex.read(data, file_version=resource_version_from_path(source, "tex") or 28):
            raise ValueError(f"Invalid effect texture: {path}")
        decoded = decode_tex_mip(tex)
        cache[path] = np.frombuffer(decoded.rgba, np.uint8).reshape(decoded.height, decoded.width, 4)
    return cache[path]


def _bindings(body, material):
    textures = {t.ascii_hash: [t.tex_type, t.tex_path] for t in material.textures}
    params = {p.ascii_hash: [p.name, p.parameter] for p in material.parameters}
    for prop in body["properties"]:
        key = prop["PropertyNameUTF8Hash"]
        raw = bytes(prop["rawValue"])
        if prop["parameterType"] == 3 and key in textures:
            index = struct.unpack_from("<i", raw, 4)[0]
            if not 0 <= index < len(body["texPaths"]):
                raise ValueError(f"Invalid texture override index {index}")
            textures[key][1] = body["texPaths"][index]
        elif prop["parameterType"] == 1 and key in params:
            count = prop["mdfParameterValueCount"]
            if not 1 <= count <= 4:
                raise ValueError(f"Invalid material color component count {count}")
            params[key][1] = struct.unpack_from(f"<{count}f", raw)
    return dict(textures.values()), dict(params.values())


@dataclass
class Part:
    positions: np.ndarray
    normals: np.ndarray
    uv: np.ndarray
    indices: np.ndarray
    texture: np.ndarray
    color: np.ndarray
    anim: tuple | None
    speed: float
    pattern: tuple | None
    uv_transform: tuple

    def sample(self, age):
        points, normals, uv = self.positions, self.normals, self.uv
        if self.anim is not None:
            motion, light, x, y, rows = self.anim
            last = motion.shape[0] // rows - 1
            t = min(max(age * self.speed, 0.), last)
            k = int(t)
            def interpolate(image):
                a = image[k * rows + y, x, :3].astype(np.float32)
                b = image[min(k + 1, last) * rows + y, x, :3].astype(np.float32)
                return (a + (b - a) * (t - k)) / 127.5 - 1.
            points = interpolate(motion)
            if light is not None:
                normals = interpolate(light)
        u, v, sx, sy = self.uv_transform
        uv = uv * (sx, sy) + np.asarray((u, v)) * (age / 60.)
        if self.pattern is not None:
            columns, rows, count, frames = self.pattern
            index = min(int(age / frames), count - 1)
            uv = (uv + (index % columns, index // columns)) / (columns, rows)
        return points, normals, uv


def _animation(paths, secondary, resolve, cache):
    if not paths.get("VTXanim") or not len(secondary):
        return None
    image = _texture(paths["VTXanim"], resolve, cache)
    normal = _texture(paths["VTXnormal"], resolve, cache) if paths.get("VTXnormal") else None
    # UV1 addresses texel centres in one vertical frame of the vertex texture.
    rows = len(np.unique(secondary[:, 1]))
    h, w = image.shape[:2]
    if (h % rows or not np.isfinite(secondary).all() or np.any(secondary < 0)
            or np.any(secondary >= 1) or normal is not None and normal.shape != image.shape):
        raise ValueError("Unsupported vertex animation atlas layout")
    x, y = (secondary * (w, rows)).astype(int).T
    return image, normal, x, y, rows


def _faces(points, indices, uv1):
    # Some effects store both windings as separate vertices. Both would pass
    # the depth-equal blend pass. Animated vertices also need the same atlas ID.
    keys = np.column_stack((points, uv1)) if len(uv1) else points
    ids = np.unique(keys, axis=0, return_inverse=True)[1].ravel()
    corners = np.sort(ids[indices], axis=1)
    first = np.unique(corners, axis=0, return_index=True)[1]
    return indices[np.sort(first)]


def load_parts(body, resolve, cache):
    from file_handlers.mesh.mesh_file import MeshFile
    from file_handlers.mdf.mdf_file import MdfFile
    path, raw = _resource(resolve, body["MeshPath"])
    mesh = MeshFile()
    if not mesh.read(raw, file_version=resource_version_from_path(path, "mesh"), game="MHRise"):
        raise ValueError(f"Invalid effect mesh: {path}")
    path, raw = _resource(resolve, body["MaterialPath"])
    materials = MdfFile()
    materials.read(raw, str(path))
    parts = []
    for group in mesh.meshes[0].lods[0].mesh_groups:
        for sub in group.submeshes:
            if not sub.indices_count:
                continue
            payload = mesh.mesh_buffer.buffer_payloads[sub.buffer_index]
            offset = sub.faces_index_offset
            idx = np.asarray(payload.index_values[offset:offset+sub.indices_count], dtype=np.int64)
            if len(idx) != sub.indices_count or len(idx) % 3 or sub.is_quad:
                raise ValueError("Effect mesh needs a triangle index buffer")
            ids, indices = np.unique(idx + sub.base_vertex_location, return_inverse=True)
            positions = np.asarray(payload.positions, dtype=np.float32).reshape(-1, 3)
            if ids[0] < 0 or ids[-1] >= len(positions):
                raise ValueError("Effect mesh has an invalid vertex index")
            points = positions[ids]
            normals = (np.asarray(payload.normals, dtype=np.float32).reshape(-1, 3)[ids]
                       if len(payload.normals) else np.zeros_like(points))
            uv = (np.asarray(payload.uv0).reshape(-1, 2)[ids] if len(payload.uv0) else np.zeros((len(ids), 2)))
            uv1 = np.asarray(payload.uv1).reshape(-1, 2)[ids] if len(payload.uv1) else ()
            paths, params = _bindings(body, materials.materials[sub.material_id])
            base = paths.get("BaseAlphaMap") or paths.get("BaseMap")
            texture = _linear_texture(_texture(base, resolve, cache)) if base else _WHITE
            color = np.asarray(params.get("ColorParam", (1., 1., 1., 1.)), np.float32)
            pattern = params.get("PatternAnimParam")
            if pattern is not None:
                columns, rows, count, frames = pattern
                pattern = ((int(columns), int(rows), int(count), frames)
                           if min(columns, rows, count) >= 1 and frames > 0 and count <= columns*rows else None)
            anim = _animation(paths, uv1, resolve, cache)
            faces = _faces(points, indices.reshape(-1, 3), uv1 if anim else ())
            parts.append(Part(points, normals, uv, faces, texture, color, anim, body["PlaySpeed"][0],
                              pattern, params.get("UV_Speed_Scale", (0., 0., 1., 1.))))
    if not parts:
        raise ValueError("No triangles in the first effect mesh LOD")
    return parts


def triangles(part, emitter, sprite, project, eye, size):
    body = emitter.attributes["TypeMesh"]
    points, normals, uv = part.sample(sprite.age)
    angles = [body["Rotation" + axis][0] for axis in "XYZ"]
    transform = emitter.rotation @ _rotation(angles, body["RotationOrder"])
    scale = np.asarray([body["Scale" + axis][0] for axis in "XYZ"]) * body["ScaleMultiplier"][0]
    scale *= sprite.mesh_scale
    world = (points * scale) @ transform.T + sprite.center
    screen = world @ project.matrix.T + np.asarray(size) * .5
    depth = -(world - sprite.center) @ eye
    depth /= max(1.e-5, float(np.abs(depth).max()) * 1.05)
    n = normals @ transform.T
    facing = np.abs(n @ eye) / np.maximum(np.linalg.norm(n, axis=1), 1.e-6)
    shade = .4 + .6 * np.minimum(1., facing)
    vertices = np.column_stack((screen, depth, uv, shade)).astype(np.float32)
    return vertices[part.indices]


def rasterize(tris, size):
    """Barycentric coverage and nearest surface, limited to the projected bounds."""
    xy = tris[:, :, :2].astype(np.float64)
    lo = np.clip(np.floor(xy.min(axis=1)), 0, size).astype(int)
    hi = np.clip(np.ceil(xy.max(axis=1)), 0, size).astype(int)
    x0, y0 = lo.min(axis=0)
    x1, y1 = hi.max(axis=0)
    if x1 <= x0 or y1 <= y0:
        return None
    block = np.zeros((y1-y0, x1-x0, 4), np.float32)
    block[:, :, 0] = np.inf
    for i in np.flatnonzero(np.all(hi > lo, axis=1)):
        a, b, c = xy[i]
        u, v = b - a, c - a
        det = u[0]*v[1] - u[1]*v[0]
        if abs(det) < 1.e-8:
            continue
        left, top = lo[i]
        right, bottom = hi[i]
        x = np.arange(left, right) + .5 - a[0]
        y = np.arange(top, bottom)[:, None] + .5 - a[1]
        s = (x*v[1] - y*v[0]) / det
        t = (y*u[0] - x*u[1]) / det
        mask = (s >= 0) & (t >= 0) & (s+t <= 1.)
        if not np.any(mask):
            continue
        values = tris[i, :, 2:]
        fragment = (values[0] + s[..., None]*(values[1]-values[0]) + t[..., None]*(values[2]-values[0]))
        region = block[top-y0:bottom-y0, left-x0:right-x0]
        mask &= fragment[:, :, 0] < region[:, :, 0]
        region[mask] = fragment[mask]
    return (slice(y0, y1), slice(x0, x1)), block
