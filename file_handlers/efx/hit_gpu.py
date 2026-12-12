"""OpenGL compositing of the same Rise sprite geometry as the CPU preview."""
from contextlib import contextmanager

from PySide6.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat, QOpenGLShader,
    QOpenGLShaderProgram, QOpenGLTexture, QOpenGLVertexArrayObject,
)

from .hit_preview import Camera, _srgb_to_linear, quads

_VERTEX = """#version 330 core
uniform vec2 viewport, origin, axisX, axisY;
layout(location=0) in vec3 position;
layout(location=1) in vec3 texShade;
uniform int meshMode;
out vec2 uv;
out float shade;
void main() {
    if (meshMode == 1) {
        gl_Position = vec4(position.xy * 2.0 / viewport - 1.0, position.z, 1.0);
        uv = texShade.xy;
        shade = texShade.z;
        return;
    }
    shade = 1.0;
    uv = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    vec2 pixel = origin + axisX * uv.x + axisY * uv.y;
    gl_Position = vec4(pixel * 2.0 / viewport - 1.0, 0.0, 1.0);
}
"""
_LAYER = """#version 330 core
in vec2 uv;
in float shade;
uniform int meshMode;
out vec4 color;
uniform sampler2D source;
uniform vec4 tint;
uniform float saturation;
uniform int swapAxes, multiply;
uniform vec2 uvSpan;
void main() {
    vec2 size = vec2(textureSize(source, 0));
    vec2 at = vec2(mix(uvSpan.x, uvSpan.y, uv.x), uv.y);
    if (swapAxes == 1) at = at.yx;
    if (meshMode == 1) at = fract(uv);
    vec4 texel = texture(source, (0.5 + at * (size - 1.0)) / size);
    texel.rgb *= shade;
    float luma = dot(texel.rgb, vec3(0.2126, 0.7152, 0.0722));
    color = vec4(max(vec3(0), mix(vec3(luma), texel.rgb, saturation)) * tint.rgb,
                 clamp(texel.a * tint.a, 0.0, 1.0));
    if (multiply == 1) color.rgb *= color.a;
}
"""
_BACKGROUND = """#version 330 core
uniform vec2 viewport;
uniform vec3 base;
out vec4 color;
void main() {
    ivec2 size = ivec2(viewport);
    int spacing = max(20, min(size.x, size.y) / 12);
    ivec2 delta = abs(ivec2(gl_FragCoord.xy) - size / 2) % spacing;
    color = vec4(base * (delta.x == 0 ? 1.16 : 1.0) * (delta.y == 0 ? 1.16 : 1.0), 1.0);
}
"""
_FINISH = """#version 330 core
out vec4 color;
uniform sampler2D source;
uniform float gain;
uniform int bloom;
const float weights[5] = float[](1, 4, 6, 4, 1);
void main() {
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec3 rgb = texelFetch(source, p, 0).rgb * gain;
    if (bloom == 1) {
        ivec2 last = (textureSize(source, 0) - 1) / 4;
        vec3 glow = vec3(0);
        for (int y = 0; y < 5; y++)
            for (int x = 0; x < 5; x++) {
                ivec2 q = clamp(p / 4 + ivec2(x,y) - 2, ivec2(0), last);
                vec3 hot = texelFetch(source, q * 4, 0).rgb * gain;
                glow += weights[x] * weights[y] * max(hot - 0.8, vec3(0));
            }
        rgb += glow * (0.19 / 256.0);
    }
    rgb = round(clamp(rgb, 0.0, 1.0) * 4096.0) / 4096.0;
    color = vec4(mix(1.055 * pow(rgb, vec3(1.0 / 2.4)) - 0.055,
                     rgb * 12.92, lessThan(rgb, vec3(0.0031308))), 1.0);
}
"""


def _program(fragment):
    program = QOpenGLShaderProgram()
    for stage, source in ((QOpenGLShader.Vertex, _VERTEX), (QOpenGLShader.Fragment, fragment)):
        if not program.addShaderFromSourceCode(stage, source):
            raise RuntimeError(program.log())
    if not program.link():
        raise RuntimeError(program.log())
    return program


def _buffer(size, internal_format, depth=False):
    fmt = QOpenGLFramebufferObjectFormat()
    fmt.setInternalTextureFormat(internal_format)
    if depth:
        fmt.setAttachment(QOpenGLFramebufferObject.Depth)
    obj = QOpenGLFramebufferObject(*size, fmt)
    if not obj.isValid():
        raise RuntimeError("Cannot allocate the OpenGL effect framebuffer")
    return obj


class HitRenderer:
    def __init__(self):
        if not isinstance(QGuiApplication.instance(), QGuiApplication):
            raise RuntimeError("OpenGL rendering requires a GUI application")
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        self.context = QOpenGLContext()
        self.context.setFormat(fmt)
        if not self.context.create() or self.context.format().version() < (3, 3) or self.context.isOpenGLES():
            raise RuntimeError("Desktop OpenGL 3.3 is unavailable")
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        self.textures = {}
        self.size = None
        with self.current():
            self.gl = self.context.functions()
            self.device = self.gl.glGetString(0x1F01)
            self.vao = QOpenGLVertexArrayObject()
            if not self.vao.create():
                raise RuntimeError("Cannot create the OpenGL effect vertex array")
            self.background, self.layer, self.finish = map(_program, (_BACKGROUND, _LAYER, _FINISH))
            self.vertices = QOpenGLBuffer()
            if not self.vertices.create():
                raise RuntimeError("Cannot allocate the effect vertex buffer")

    @contextmanager
    def current(self):
        previous = QOpenGLContext.currentContext()
        surface = previous.surface() if previous else None
        if not self.context.makeCurrent(self.surface):
            raise RuntimeError("Cannot activate the OpenGL effect context")
        try:
            yield
        finally:
            self.context.doneCurrent()
            if previous and surface:
                previous.makeCurrent(surface)

    def close(self):
        if self.surface.isValid():
            with self.current():
                self.textures.clear()
                self.linear = self.output = None
                self.background = self.layer = self.finish = None
                self.vertices.destroy()
                self.vao.destroy()
            self.surface.destroy()

    def _texture(self, pixels):
        key = id(pixels)
        if key not in self.textures:
            tex = QOpenGLTexture(QOpenGLTexture.Target2D)
            tex.setSize(pixels.shape[1], pixels.shape[0])
            tex.setFormat(QOpenGLTexture.RGBA32F)
            tex.setMipLevels(1)
            tex.allocateStorage(QOpenGLTexture.RGBA, QOpenGLTexture.Float32)
            tex.setMinMagFilters(QOpenGLTexture.Linear, QOpenGLTexture.Linear)
            tex.setWrapMode(QOpenGLTexture.ClampToEdge)
            tex.setData(QOpenGLTexture.RGBA, QOpenGLTexture.Float32, pixels.tobytes())
            self.textures[key] = (pixels, tex)
        self.textures[key][1].bind()

    @staticmethod
    def _begin(program, size):
        program.bind()
        w, h = map(float, size)
        program.setUniformValue(program.uniformLocation("viewport"), w, h)
        program.setUniformValue(program.uniformLocation("origin"), 0., 0.)
        program.setUniformValue(program.uniformLocation("axisX"), w, 0.)
        program.setUniformValue(program.uniformLocation("axisY"), 0., h)

    def _mesh(self, triangles):
        gl = self.gl
        self.vertices.bind()
        self.vertices.allocate(triangles.tobytes(), triangles.nbytes)
        for location in (0, 1):
            self.layer.enableAttributeArray(location)
            self.layer.setAttributeBuffer(location, 0x1406, location * 12, 3, 24)
        gl.glEnable(0x0B71)  # GL_DEPTH_TEST
        gl.glClear(0x0100)
        # Resolve front surfaces before alpha blending this mesh with the other layers.
        gl.glDepthFunc(0x0201)
        gl.glColorMask(False, False, False, False)
        gl.glDrawArrays(4, 0, len(triangles) * 3)
        gl.glDepthFunc(0x0202)
        gl.glColorMask(True, True, True, True)
        gl.glDrawArrays(4, 0, len(triangles) * 3)
        gl.glDisable(0x0B71)
        for location in (0, 1):
            self.layer.disableAttributeArray(location)
        self.vertices.release()

    def render(self, emitters, frame, *, size=(900, 500), camera=Camera(), exposure=0., bright=False,
               bloom=True, ribbon_uv="v", ribbon_width=1.):
        with self.current():
            gl = self.gl
            if self.size != size:
                self.linear = _buffer(size, 0x8814, depth=True)  # RGBA32F, retain HDR until exposure.
                self.output = _buffer(size, 0x8058)  # RGBA8
                self.size = size
            gl.glViewport(0, 0, *size)
            self.vao.bind()
            self.linear.bind()
            self._begin(self.background, size)
            self.background.setUniformValue(self.background.uniformLocation("base"), *((.23, .25, .27) if bright else (.026, .031, .040)))
            gl.glDrawArrays(5, 0, 4)
            self._begin(self.layer, size)
            gl.glEnable(0x0BE2)  # GL_BLEND
            used = set()
            for emitter, sprite, origin, axes in quads(emitters, frame, size, camera, ribbon_width):
                self._texture(sprite.texture)
                used.add(id(sprite.texture))
                energy = min(64., emitter.energy)
                if emitter.blend in (2, 3):
                    gl.glBlendFunc(0x0302, 1)  # SRC_ALPHA, ONE
                    energy *= 1. + min(8., emitter.intensity)
                elif emitter.blend == 4:
                    # DST_COLOR, ONE_MINUS_SRC_ALPHA with premultiplied RGB.
                    gl.glBlendFunc(0x0306, 0x0303)
                else:
                    gl.glBlendFunc(0x0302, 0x0303)
                rgb = _srgb_to_linear(sprite.tint[:3]) * energy
                self.layer.setUniformValue(self.layer.uniformLocation("tint"), *map(float, rgb), float(sprite.opacity))
                gl.glUniform1f(self.layer.uniformLocation("saturation"), float(emitter.saturation))
                self.layer.setUniformValue(self.layer.uniformLocation("swapAxes"), int(emitter.ribbon and ribbon_uv == "v"))
                gl.glUniform2f(self.layer.uniformLocation("uvSpan"), *sprite.uv_span)
                self.layer.setUniformValue(self.layer.uniformLocation("multiply"), int(emitter.blend == 4))
                gl.glUniform1i(self.layer.uniformLocation("meshMode"), int(sprite.part is not None))
                if sprite.part is not None:
                    self._mesh(axes)
                else:
                    self.layer.setUniformValue(self.layer.uniformLocation("origin"), *map(float, origin))
                    self.layer.setUniformValue(self.layer.uniformLocation("axisX"), *map(float, axes[:, 0]))
                    self.layer.setUniformValue(self.layer.uniformLocation("axisY"), *map(float, axes[:, 1]))
                    gl.glDrawArrays(5, 0, 4)
            gl.glDisable(0x0BE2)
            for key in self.textures.keys() - used:
                self.textures.pop(key)[1].destroy()
            self.output.bind()
            self._begin(self.finish, size)
            gl.glBindTexture(0x0DE1, self.linear.texture())
            gl.glUniform1f(self.finish.uniformLocation("gain"), float(2.0 ** exposure))
            self.finish.setUniformValue(self.finish.uniformLocation("bloom"), int(bloom))
            gl.glDrawArrays(5, 0, 4)
            self.vao.release()
            self.finish.release()
            image = self.output.toImage(False)
            self.output.release()
            if (error := gl.glGetError()) or image.isNull():
                raise RuntimeError(f"OpenGL effect rendering failed (0x{error:04x})")
            return image
