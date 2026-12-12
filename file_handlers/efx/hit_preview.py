"""Offline approximation of Rise hit ribbons and camera-facing billboards."""

from dataclasses import dataclass
from functools import lru_cache
import math
import struct
import zlib

import numpy as np
from .preview import AnimatedChannels


FOLLOW = ("TypeRibbonLightweight", "TypeRibbonFollow", "TypeGpuRibbonFollow", "TypeRibbonFixEnd")
RIBBONS = (*FOLLOW, "TypeRibbonLength", "TypeGpuRibbonLength", "TypeLightning3D", "TypeRibbonChain",
           "TypeStrainRibbon")
PLANES = ("TypeGpuBillboard", "TypePolygon", "TypeGpuPolygon")
SUPPORTED_TYPES = (*RIBBONS, *PLANES, "TypeBillboard3D", "TypeNodeBillboard", "TypeMesh")
FPS = 60
_SAMPLES = np.linspace(0.0, 1.0, 4097, dtype=np.float32)
_SRGB = np.rint(np.where(_SAMPLES < .0031308, _SAMPLES * 12.92,
                         1.055 * _SAMPLES ** (1 / 2.4) - .055) * 255).astype(np.uint8)


def emitter_type(entry):
    return next((attribute.name for attribute in entry.attributes if attribute.name.startswith("Type")), None)


def _series(coefficient, age):
    if abs(coefficient - 1.0) < 1e-6:
        return age
    return (1.0 - coefficient ** age) / (1.0 - coefficient)


def _rotation(angles, order):
    x, y, z = angles
    cx, cy, cz = math.cos(x), math.cos(y), math.cos(z)
    sx, sy, sz = math.sin(x), math.sin(y), math.sin(z)
    matrices = {
        "X": ((1, 0, 0), (0, cx, -sx), (0, sx, cx)),
        "Y": ((cy, 0, sy), (0, 1, 0), (-sy, 0, cy)),
        "Z": ((cz, -sz, 0), (sz, cz, 0), (0, 0, 1)),
    }
    result = np.eye(3)
    for axis in ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")[order if 0 <= order < 6 else 0]:
        result = matrices[axis] @ result
    return result


def _normalized(vector):
    norm = np.linalg.norm(vector)
    return vector / norm if norm > 1e-6 else np.zeros_like(vector)


def _srgb_to_linear(rgb):
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _linear_texture(frame):
    rgba = np.asarray(frame, dtype=np.float32) / 255.0
    rgba[:, :, :3] = _srgb_to_linear(rgba[:, :, :3])
    return rgba


@dataclass(frozen=True)
class Camera:
    yaw: float = 55.0
    pitch: float = 16.0
    span: float = 16.0

    def basis(self):
        yaw, pitch = map(math.radians, (self.yaw, self.pitch))
        right = np.array((math.cos(yaw), 0.0, -math.sin(yaw)))
        eye = np.array((math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch)))
        return right, np.cross(eye, right), eye


@dataclass(frozen=True)
class Sprite:
    center: np.ndarray
    length: float
    width: float
    opacity: float
    texture: np.ndarray
    tint: np.ndarray
    direction: np.ndarray | None = None
    uv_span: tuple[float, float] = (0., 1.)
    part: object | None = None
    age: float = 0.
    mesh_scale: tuple = (1., 1., 1.)
    plane: np.ndarray | None = None


def _curve(points, t, spline):
    """Four area controls, evaluated as a cubic Bezier or an interpolating spline."""
    if not spline:
        s = 1. - t
        return np.array((s**3, 3*s*s*t, 3*s*t*t, t**3)) @ points
    i = min(int(t * 3), 2)
    f = t * 3 - i
    a, b, c, d = points[[max(0, i-1), i, i+1, min(3, i+2)]]
    return b + .5*f*((c-a) + f*((2*a-5*b+4*c-d) + f*(3*(b-c)+d-a)))


def _directions(name, count):
    # Fixed per-emitter directions keep scrubbing and offline renders consistent.
    rng = np.random.default_rng(zlib.crc32(name.encode("utf-8")))
    vectors = rng.normal(size=(count, 3))
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


class HitEmitter:
    def __init__(self, entry, frames=(), texture_fps=0.0, *, parts=(), anchors=None):
        self.name = entry.name
        self.parts = parts
        self.kind = emitter_type(entry)
        if self.kind not in SUPPORTED_TYPES:
            raise ValueError(f"Unsupported hit preview emitter: {self.kind or entry.name}")
        self.attributes = {attribute.name: attribute.body for attribute in entry.attributes}
        self.frames = tuple(_linear_texture(frame) for frame in frames)
        self.texture_fps = max(0.0, texture_fps)
        self.first_pattern = int(self.get("UVSequence", "PatternNo", (0, 0))[0])
        self.position = np.array(self.get("Transform3D", "LocalPosition", (0, 0, 0)), dtype=float)
        self.scale = np.abs(self.get("Transform3D", "LocalScale", (1, 1, 1)))
        self.rotation = _rotation(self.get("Transform3D", "LocalRotation", (0, 0, 0)),
                                  self.get("Transform3D", "RotationOrder", 0))
        self.axis = self.direction(self.kind, "Direction")
        if not np.any(self.axis):
            self.axis = self.rotation[:, 2]
        self.velocity = self.direction("Velocity3D", "DirectionVector") * self.get("Velocity3D", "Speed", (0, 0))[0]
        self.decay = max(0.0, self.get("Velocity3D", "SpeedCoef", (1, 0))[0])
        self.offset = np.array(self.get("Velocity3D", "Offset", (0, 0, 0)))
        self.delay = max(0.0, self.get("Spawn", "EmitterDelayFrame", (0, 0))[0])
        self.appear = max(0, self.get("Life", "AppearFrame", (0, 0))[0])
        self.keep = max(0, self.get("Life", "KeepFrame", (30, 30))[0])
        self.fade = max(0, self.get("Life", "VanishFrame", (0, 0))[0])
        self.life = self.appear + self.keep + self.fade
        self.interval = max(1.0, float(self.get("Spawn", "IntervalFrame", (1, 1))[0]))
        self.loops = max(1, int(self.get("Spawn", "LoopNum", (1, 0))[0]))
        self.maximum = max(0, int(self.get("Spawn", "MaxParticles", 1)))
        flags = self.get(self.kind, "BlendFlags", self.get(self.kind, "Flags", 0))
        self.blend = flags & 15
        self.energy = max(0.0, self.get(self.kind, "ColorRate", 1.0))
        self.intensity = max(0.0, self.get(self.kind, "Intensity", 0.0))
        self.alpha_rate = self.get(self.kind, "AlphaRate", self.get(self.kind, "AlphaRateLegacy", 1.0))
        shader = self.attributes.get("ShaderSettings")
        # Sunbreak stores soft-particle distance here; the preview has no scene depth.
        self.saturation = (self.get("ShaderSettings", "Saturation", 1.0)
                           if shader is not None and shader.version != 2818730 else 1.0)
        self.color = self.get(self.kind, "Color", 0xffffffff)
        mask = {"TypeRibbonLength": 128, "TypeBillboard3D": 16}.get(self.kind, 0)
        self.color_range = self.get(self.kind, "ColorRange", self.color) if flags & mask else self.color
        self.animation = AnimatedChannels(self.attributes)
        self.roll = self.get(self.kind, "Rotation", (0, 0))[0]
        if self.kind == "TypeNodeBillboard":
            self.blend = self.get(self.kind, "BlendType", 0)
            self.alpha_rate = self.get(self.kind, "alphaRate", 1.)
            self.roll = self.get(self.kind, "ParticleRotation", (0., 0.))[0]
            self.paths = self._paths()
        elif self.kind in FOLLOW or self.kind in PLANES:
            count = min(self.maximum, max(0, self.get("Spawn", "SpawnNum", (1, 1))[0]))
            if self.kind.startswith("TypeGpu"):
                count = self.get(self.kind, "instanceCount", self.get(self.kind, "ParticleNum", count))
            self.directions = _directions(self.name, min(2048, max(0, count)))
        elif self.kind == "TypeGpuRibbonLength":
            count = self.get(self.kind, "ParticleNum", 1)
            self.directions = _directions(self.name, min(2048, max(0, count)))
        if self.kind in ("TypeLightning3D", "TypeRibbonLightweight", "TypeRibbonChain", "TypeRibbonFixEnd",
                         "TypeStrainRibbon"):
            self.anchors = anchors or {}
            self._sunbreak_ribbon()

    def _sunbreak_ribbon(self):
        # Decode the fixed prefixes shared with the blend and shape definitions
        # in efx/items.json. Sunbreak's extension fields follow those prefixes.
        from .efx_file import write_record
        body = self.attributes[self.kind]
        if body.version != 2818730:
            raise ValueError(f"Unsupported {self.kind} layout {body.version}")
        raw = write_record(body)
        flags, self.color, _, energy = struct.unpack_from("<IIIf", raw)
        self.blend, self.energy = flags & 15, max(0., energy)
        if self.kind == "TypeStrainRibbon":
            self.start = np.asarray(struct.unpack_from("<3f", raw, 24))
            self.end = np.asarray(struct.unpack_from("<3f", raw, 36))
            self.divisions, self.strip_width = struct.unpack_from("<If", raw, 48)
            self.rest_length = struct.unpack_from("<f", raw, 60)[0]
            self.alpha_rate = struct.unpack_from("<f", raw, 68)[0]
            bone = self.get(self.kind, "boneName", "")
            if bone:
                if bone not in self.anchors:
                    raise ValueError(f"Missing ribbon anchor: {bone}")
                self.end += self.anchors[bone]
            if np.array_equal(self.start, self.end):
                raise ValueError("Ribbon endpoints coincide")
        elif self.kind == "TypeRibbonChain":
            self.strip_width = abs(struct.unpack_from("<f", raw, 32)[0] * struct.unpack_from("<f", raw, 24)[0])
            self.chain_length = struct.unpack_from("<f", raw, 56)[0]
            self.acceleration = struct.unpack_from("<f", raw, 64)[0]
            self.divisions = struct.unpack_from("<I", raw, 88)[0]
            self.axis = _normalized(self.rotation @ np.array([struct.unpack_from("<f", raw, i)[0]
                                                               for i in (100, 108, 116)]))
            self.alpha_rate = struct.unpack_from("<f", raw, 44)[0]
        elif self.kind == "TypeRibbonFixEnd":
            self.strip_width = abs(struct.unpack_from("<f", raw, 32)[0] * struct.unpack_from("<f", raw, 24)[0])
            self.alpha_rate = struct.unpack_from("<f", raw, 44)[0]
            self.divisions = struct.unpack_from("<I", raw, 72)[0]
            self.release_frame = struct.unpack_from("<f", raw, 64)[0]
        elif self.kind == "TypeRibbonLightweight":
            self.intensity, _, scalar, _, width, _, self.alpha_rate = struct.unpack_from("<7f", raw, 16)
            self.strip_width = abs(scalar * width)
            self.divisions = struct.unpack_from("<I", raw, 48)[0]
        else:
            self.alpha_rate = struct.unpack_from("<f", raw, 24)[0]
            self.divisions = max(1, min(256, struct.unpack_from("<I", raw, 60)[0]))
            self.deviation = np.array([struct.unpack_from("<f", raw, i)[0] for i in (76, 84, 92)])
            self.widths = np.array([struct.unpack_from("<f", raw, i)[0] for i in (148, 156, 164)])
            self.widths *= struct.unpack_from("<f", raw, 172)[0]
            self.start = np.array(struct.unpack_from("<3f", raw, 180))
            self.extent = np.array([struct.unpack_from("<f", raw, i)[0] for i in (248, 256, 264)])
            self.jitter = _directions(self.name, self.divisions + 1)

    @property
    def ribbon(self):
        return self.kind in RIBBONS

    def _lightning(self, center, scale, opacity, texture, tint):
        times = np.linspace(0., 1., self.divisions + 1)
        local = self.start + times[:, None] * self.extent
        local[1:-1] += self.jitter[1:-1] * self.deviation
        points = center + (local * scale) @ self.rotation.T
        for i, (a, b) in enumerate(zip(points, points[1:])):
            width = np.interp((times[i] + times[i+1]) * .5, (0., .5, 1.), self.widths)
            yield Sprite((a+b)*.5, np.linalg.norm(b-a), abs(width), opacity, texture, tint,
                         _normalized(b-a), (times[i], times[i+1]))

    def _paths(self):
        count = min(2048, max(0, self.get(self.kind, "MaxParticles", 1)))
        centers, sizes, colors = [], [], []
        for i in range(4):
            centers.append(self.get(self.kind, f"Area{i}Position", (0, 0, 0)))
            sizes.append(self.get(self.kind, f"Area{i}Size", (0, 0, 0)))
            word = self.get(self.kind, f"Area{i}Color", 0xffffffff)
            colors.append(list(int(word).to_bytes(4, "little")))
        self.area_colors = np.asarray(colors, np.float32) / 255.
        return np.asarray(centers) + _directions(self.name, count)[:, None, :] * np.asarray(sizes)

    def _chain(self, center, scale, age, opacity, texture, tint):
        steps = min(256, max(1, self.divisions))
        times = np.linspace(0., 1., steps+1)
        if self.kind == "TypeStrainRibbon":
            positions = self.start + times[:, None] * (self.end - self.start)
            slack = max(0., self.rest_length**2 - np.sum((self.end-self.start)**2)) ** .5
            positions[:, 1] -= 2.*slack*times*(1.-times)
            points = center + (positions * scale) @ self.rotation.T
        else:
            points = center + times[:, None] * self.axis * self.chain_length
            points[:, 1] -= .5 * self.acceleration * (times * age / FPS)**2
        for i, (a, b) in enumerate(zip(points, points[1:])):
            yield Sprite((a+b)*.5, np.linalg.norm(b-a), self.strip_width, opacity, texture, tint,
                         _normalized(b-a), (times[i], times[i+1]))

    def _planes(self, center, scale, age, opacity, texture, tint):
        radius = np.array([self.get("EmitterShape3D", "Range" + k, (0., 0.))[0] for k in "XYZ"])
        elapsed = _series(self.decay, age) / FPS
        scalar = self.size("SizeScalar", age, "SizeScalar")
        billboard = self.kind == "TypeGpuBillboard"
        width = scalar * scale[0] * self.size("SizeX" if billboard else "Width", age, "SizeX")
        height = scalar * scale[1] * self.size("SizeY" if billboard else "Height", age, "SizeY")
        angles = np.array([self.get(self.kind, "Rotation"+k, (0., 0.)) for k in "XYZ"])
        for vector in self.directions:
            offset = self.rotation @ (radius * scale * vector)
            if self.get("Velocity3D", "VelocityType", 0) in (1, 2):
                offset += (self.rotation @ vector * np.linalg.norm(self.velocity) - self.velocity) * elapsed
            plane = None
            if not billboard:
                rotation = _rotation(angles[:, 0] + angles[:, 1]*vector, self.get(self.kind, "RotationOrder", 0))
                plane = (self.rotation @ rotation)[:, :2]
            yield Sprite(center+offset, width, height, opacity, texture, tint, plane=plane)

    def _nodes(self, center, scale, age, alpha, texture):
        t = min(1., age / self.life)
        spline = self.get(self.kind, "Type", 0) == 1
        tint = np.clip(_curve(self.area_colors, t, spline), 0., 1.)
        size = abs(self.get(self.kind, "ParticleSize", (1., 0.))[0])
        stretch = self.get(self.kind, "StretchSize", (0., 0.))[0] if self.get(self.kind, "Stretch", 0) else 0.
        opacity = alpha * tint[3] * (self.alpha_rate if self.alpha_rate > 0 else 1.)
        for path in self.paths:
            pos = _curve(path, t, spline)
            tangent = _curve(path, min(1., t + .001), spline) - _curve(path, max(0., t - .001), spline)
            axis = _normalized(self.rotation @ (tangent * scale)) if stretch else None
            if axis is not None and not np.any(axis):
                axis = None
            yield Sprite(center + self.rotation @ (pos * scale), (size + abs(stretch)) * scale[0],
                         size * scale[1], opacity, texture, tint, axis)

    def _trails(self, origin, scale, age, opacity, texture, tint):
        # A follow strip traces the emitter's recent path. Sample the same path at
        # each seek, so the result doesn't depend on the previous playback frame.
        if age <= 0:
            return
        limits = self.get(self.kind, "Width", (1., 0.))
        width = getattr(self, "strip_width", abs(limits[0] or limits[1]))
        if self.kind == "TypeGpuRibbonFollow":
            width = self.size("SizeScalar", age, "SizeScalar")
        stretch = abs(self.get(self.kind, "StretchDistance", (0., 0.))[0])
        divisions = max(1, min(64, getattr(self, "divisions", self.get(
            self.kind, "ShapeDivision", self.get(self.kind, "SegmentNum", 1)))))
        speed = float(np.linalg.norm(self.velocity))
        start = max(0., age - (stretch * FPS / speed if speed and stretch else self.life))
        if self.kind == "TypeRibbonFixEnd":
            start = max(0., age - self.release_frame) if self.release_frame > 0 else 0.
        radius = np.array([self.get("EmitterShape3D", "Range" + k, (0., 0.))[0] for k in "XYZ"])
        for direction in self.directions:
            velocity = self.velocity
            if self.get("Velocity3D", "VelocityType", 0) == 2:
                velocity = self.rotation @ direction * speed
            def at(time):
                delta, _ = self.animation.transform("PtTransform3DClip", time, (0., 0., 0.), (1., 1., 1.))
                return (origin + self.rotation @ ((direction * radius + delta) * scale)
                        + velocity * (_series(self.decay, time) / FPS))
            previous = at(start)
            for i in range(divisions):
                current = at(start + (age-start) * (i+1) / divisions)
                segment = current - previous
                yield Sprite((current+previous)*.5, np.linalg.norm(segment), width*scale[0],
                             opacity, texture, tint, _normalized(segment), (i/divisions, (i+1)/divisions))
                previous = current

    @property
    def last_frame(self):
        return self.delay + (self.loops - 1) * self.interval + self.life

    def get(self, attribute, field, default):
        record = self.attributes.get(attribute)
        return record[field] if record is not None and field in record.fields else default

    def direction(self, attr, prefix):
        local = np.array([self.get(attr, prefix + axis, (0, 0))[0] for axis in "XYZ"])
        return _normalized(self.rotation @ local)

    def size(self, field, age, axis):
        limits = self.get(self.kind, field, (0, 1))
        base = limits[0] if self.ribbon or limits[0] else limits[1]
        return self.animated_size(base, age, axis)

    def animated_size(self, base, age, axis):
        field = "SizeScalarCoef" if axis == "SizeScalar" else axis + "AddCoef"
        coefficient = max(0.0, self.get("ScaleAnim", field, (1, 0))[0])
        addition = self.get("ScaleAnim", axis + "Add", (0, 0))[0]
        return max(0.0, base * coefficient ** age + addition * _series(coefficient, age))

    def sprites(self, frame):
        if frame < self.delay or self.life <= 0 or not self.maximum:
            return
        elapsed = frame - self.delay
        last = min(self.loops - 1, math.floor(elapsed / self.interval))
        first_alive = math.floor((elapsed - self.life) / self.interval) + 1
        for spawn in range(max(0, first_alive, last - min(self.maximum, 64) + 1), last + 1):
            age = elapsed - spawn * self.interval
            birth = frame - age
            position, scale = self.animation.transform("Transform3DClip", birth, self.position, self.scale)
            scale = np.abs(scale)
            alpha = min(age / self.appear, 1.0) if self.appear else 1.0
            if self.fade and age > self.appear + self.keep:
                alpha *= max(0.0, (self.life - age) / self.fade)
            size = self.size("SizeScalar", age, "SizeScalar")
            if self.ribbon:
                length = self.get(self.kind, "Length", (1, 0))[0] * self.animated_size(1.0, age, "SizeY")
                width = self.size("Width", age, "SizeX")
                length *= float(np.linalg.norm(scale * (self.rotation.T @ self.axis)))
                width *= float(scale[0])
            else:
                length = self.size("SizeX", age, "SizeX") * scale[0]
                width = self.size("SizeY", age, "SizeY") * scale[1]
                if not width:
                    width = length
            delta, local = self.animation.transform("PtTransform3DClip", age, (0, 0, 0), (1, 1, 1))
            center = np.asarray(position, dtype=float) + self.rotation @ (np.asarray(delta) * scale) + self.offset
            center += self.velocity * (_series(self.decay, age) / FPS)
            color = self.color
            if self.color_range != self.color:
                t = zlib.crc32(f"{self.name}:{spawn}".encode("utf-8")) / 0xffffffff
                channels = bytes(round(a + t*(b-a)) for a, b in zip(
                    self.color.to_bytes(4, "little"), self.color_range.to_bytes(4, "little")))
                color = int.from_bytes(channels, "little")
            tint = np.asarray(self.animation.color(color, birth, age), dtype=np.float32) / 255.
            if self.frames:
                offset = int(age * self.texture_fps / FPS)
                texture = self.frames[(self.first_pattern + offset) % len(self.frames)]
            else:
                texture = _WHITE
            opacity = alpha * tint[3] * (self.alpha_rate if self.alpha_rate > 0 else 1.0)
            if self.kind == "TypeMesh":
                for part in self.parts:
                    yield Sprite(center, 1., 1., opacity * part.color[3], part.texture,
                                 tint * part.color, part=part, age=age, mesh_scale=tuple(scale * local))
                continue
            if self.kind == "TypeNodeBillboard":
                yield from self._nodes(center, scale, age, alpha, texture)
                continue
            if self.kind == "TypeLightning3D":
                yield from self._lightning(center, scale, opacity, texture, tint)
                continue
            if self.kind in ("TypeRibbonChain", "TypeStrainRibbon"):
                yield from self._chain(center, scale, age, opacity, texture, tint)
                continue
            if self.kind in PLANES:
                yield from self._planes(center, scale * local, age, opacity, texture, tint)
                continue
            if self.kind in FOLLOW:
                yield from self._trails(np.asarray(position) + self.offset, scale, age, opacity, texture, tint)
                continue
            if self.kind == "TypeGpuRibbonLength":
                radius = np.array([self.get("EmitterShape3D", "Range" + k, (0., 0.))[0] for k in "XYZ"])
                for direction in self.directions:
                    axis = self.rotation @ direction
                    offset = self.rotation @ (direction * radius * scale)
                    if self.get("Velocity3D", "VelocityType", 0) in (1, 2):
                        offset += (axis*np.linalg.norm(self.velocity) - self.velocity) * (_series(self.decay, age)/FPS)
                    else:
                        axis = self.axis
                    yield Sprite(center+offset, length*size, width*size, opacity, texture, tint, axis)
                continue
            yield Sprite(center, length * size * abs(local[0]), width * size * abs(local[1]), opacity, texture, tint)


_WHITE = np.ones((1, 1, 4), dtype=np.float32)


@lru_cache(maxsize=6)
def _background(width, height, bright):
    background = np.broadcast_to(
        np.array((.23, .25, .27) if bright else (.026, .031, .040), dtype=np.float32),
        (height, width, 3),
    ).copy()
    step = max(20, int(min(width, height) / 12))
    background[height // 2 % step::step] *= 1.16
    background[:, width // 2 % step::step] *= 1.16
    return background


def _texture_at(texture, u, v):
    height, width = texture.shape[:2]
    x = u * (width - 1)
    y = v * (height - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    top = texture[y0, x0] * (1.0 - fx) + texture[y0, x1] * fx
    bottom = texture[y1, x0] * (1.0 - fx) + texture[y1, x1] * fx
    return (top * (1.0 - fy) + bottom * fy).astype(np.float32)


def _quad(size, emitter, sprite, project, eye, ribbon_width):
    if sprite.opacity <= 0 or sprite.length <= 0 or sprite.width <= 0:
        return
    center = project(sprite.center)
    if sprite.plane is not None:
        length = project(sprite.plane[:, 0]) * sprite.length
        width = -project(sprite.plane[:, 1]) * sprite.width
        anchor = .5
    elif emitter.ribbon or sprite.direction is not None:
        axis = emitter.axis if sprite.direction is None else sprite.direction
        length = project(axis) * sprite.length
        width = project(_normalized(np.cross(axis, eye))) * sprite.width * (ribbon_width if emitter.ribbon else 1.)
        anchor = emitter.get(emitter.kind, "BasingPoint", (0.5, 0.5))[0]
    else:
        c, s = math.cos(emitter.roll), math.sin(emitter.roll)
        length = np.array((c, -s)) * sprite.length * project.unit
        width = np.array((s, c)) * sprite.width * project.unit
        anchor = .5
    center += (size[0] / 2, size[1] / 2)
    origin = center - length * anchor - width * .5
    matrix = np.column_stack((length, width))
    if abs(np.linalg.det(matrix)) < 0.05:
        return
    return origin, matrix


def quads(emitters, frame, size, camera, ribbon_width):
    right, up, eye = camera.basis()
    project = _Projection(right, up, size[0] / max(0.1, camera.span))
    sprites = [(float(sprite.center @ eye), emitter, sprite)
               for emitter in emitters for sprite in emitter.sprites(frame)]
    for _, emitter, sprite in sorted(sprites, key=lambda item: item[0]):
        if sprite.part is not None:
            from .hit_mesh import triangles
            if sprite.opacity > 0:
                yield emitter, sprite, None, triangles(sprite.part, emitter, sprite, project, eye, size)
            continue
        quad = _quad(size, emitter, sprite, project, eye, ribbon_width)
        if quad is not None:
            yield emitter, sprite, *quad


def _draw(canvas, emitter, sprite, origin, matrix, ribbon_uv):
    if sprite.part is not None:
        from .hit_mesh import rasterize
        result = rasterize(matrix, (canvas.shape[1], canvas.shape[0]))
        if result is not None:
            region, block = result
            color = _texture_at(sprite.texture, block[..., 1] % 1., block[..., 2] % 1.)
            color[..., :3] *= block[..., 3:]
            _composite(canvas[region], emitter, sprite, color, np.isfinite(block[..., 0]))
        return
    length, width = matrix.T
    corners = np.array((origin, origin + length, origin + width, origin + length + width))
    lo = np.maximum(np.floor(corners.min(axis=0)), 0).astype(int)
    hi = np.minimum(np.ceil(corners.max(axis=0)), (canvas.shape[1], canvas.shape[0])).astype(int)
    if np.any(lo >= hi):
        return
    xx, yy = np.meshgrid(np.arange(lo[0], hi[0]) + .5, np.arange(lo[1], hi[1]) + .5)
    xy = np.stack((xx - origin[0], yy - origin[1]), axis=-1)
    uv = xy @ np.linalg.inv(matrix).T
    valid = ((uv >= 0) & (uv <= 1)).all(axis=-1)
    u, v = np.clip(uv, 0, 1).transpose(2, 0, 1)
    u = sprite.uv_span[0] + u * (sprite.uv_span[1] - sprite.uv_span[0])
    if emitter.ribbon and ribbon_uv == "v":
        u, v = v, u
    color = _texture_at(sprite.texture, u, v)
    _composite(canvas[lo[1]:hi[1], lo[0]:hi[0]], emitter, sprite, color, valid)


def _composite(dest, emitter, sprite, color, valid):
    alpha = (valid * np.clip(color[..., 3] * sprite.opacity, 0.0, 1.0))[..., None]
    source = color[:, :, :3]
    if emitter.saturation != 1.0:
        luma = (source @ np.array((.2126, .7152, .0722), dtype=np.float32))[..., None]
        source = np.maximum(0.0, luma + emitter.saturation * (source - luma))
    source = source * _srgb_to_linear(sprite.tint[:3]) * min(64.0, emitter.energy)
    if emitter.blend in (2, 3):
        dest += alpha * source * (1.0 + min(8.0, emitter.intensity))
    elif emitter.blend == 4:
        dest *= 1.0 - alpha + alpha * source
    else:
        dest[:] = dest * (1.0 - alpha) + source * alpha


class _Projection:
    def __init__(self, right, up, unit):
        self.matrix = np.stack((right, -up)) * unit
        self.unit = unit

    def __call__(self, vector):
        return self.matrix @ vector


def _bloom(rgb):
    # Blur a reduced image so playback cost scales with the viewport, not glow size.
    h, w = rgb.shape[:2]
    small = np.maximum(rgb[::4, ::4] - .8, 0.0)
    for axis in (0, 1):
        padding = [(0, 0)] * 3
        padding[axis] = (2, 2)
        original = np.pad(small, padding, mode="edge").swapaxes(0, axis)
        count = small.shape[axis]
        small = sum(weight * original[i:i + count] for i, weight in enumerate((1, 4, 6, 4, 1))).swapaxes(0, axis) / 16
    return np.repeat(np.repeat(small, 4, axis=0), 4, axis=1)[:h, :w] * .19


def render_hit(emitters, frame, *, size=(900, 500), camera=Camera(), exposure=0.0, bright=False, bloom=True,
               ribbon_uv="v", ribbon_width=1.0):
    width, height = size
    canvas = _background(width, height, bright).copy()
    for emitter, sprite, origin, matrix in quads(emitters, frame, size, camera, ribbon_width):
        _draw(canvas, emitter, sprite, origin, matrix, ribbon_uv)
    canvas *= 2.0 ** exposure
    if bloom:
        canvas += _bloom(canvas)
    return _SRGB[(canvas.clip(0, 1) * 4096 + .5).astype(np.uint16)]
