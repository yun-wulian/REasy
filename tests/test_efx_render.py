"""Render the same deterministic sprite set with both backends."""
import os
import unittest
from types import SimpleNamespace

import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from file_handlers.efx.hit_preview import HitEmitter, render_hit
from file_handlers.efx.preview import ParticlePreview


def effect(kind, flags):
    class Record(dict):
        fields = property(lambda self: self)

    def attr(name, **values):
        return SimpleNamespace(name=name, body=Record(values))

    return SimpleNamespace(name="sample", attributes=[
        attr(kind, Flags=flags, BlendFlags=flags, SizeX=(1., 0.), SizeY=(2., 0.), SizeScalar=(1., 0.),
             Width=(.3, 0.), Length=(4., 0.), Color=0xff204080, ColorRate=1.5, Intensity=1.),
        attr("EmitterColor", ColorOperator=1, AlphaOperator=1, Color=0x80ff8080),
        attr("PtColor", ColorOperator=1, AlphaOperator=0, Color=0x70ffffff),
    ])


class EffectRenderTests(unittest.TestCase):
    def test_node_billboard_area_curve_and_repeated_seek(self):
        entry = effect("TypeNodeBillboard", 0)
        node = entry.attributes[0].body
        node.update(MaxParticles=4, Stretch=1, StretchSize=(.1, 0.), ParticleSize=(.2, 0.))
        for i in range(4):
            node[f"Area{i}Position"] = (i, 0., 0.)
            node[f"Area{i}Size"] = (0., 0., 0.)
            node[f"Area{i}Color"] = 0xffffffff
        emitter = HitEmitter(entry)
        sprites = list(emitter.sprites(15))
        self.assertEqual(len(sprites), 4)
        np.testing.assert_allclose(sprites[0].center, (1.5, 0., 0.))
        np.testing.assert_allclose(sprites[0].direction, (1., 0., 0.))
        self.assertEqual(list(emitter.sprites(30)), [])
        np.testing.assert_equal(next(emitter.sprites(15)).center, sprites[0].center)

    def test_follow_segments_share_endpoints_and_texture_span(self):
        entry = effect("TypeRibbonFollow", 0)
        entry.attributes[0].body.update(ShapeDivision=3, StretchDistance=(1., 0.), Width=(.2, 0.))
        emitter = HitEmitter(entry)
        emitter.velocity = np.array([0., 6., 0.])
        sections = list(emitter.sprites(12))
        self.assertEqual(len(sections), 3)
        self.assertAlmostEqual(sum(s.length for s in sections), 1.)
        for a, b in zip(sections, sections[1:]):
            np.testing.assert_allclose(a.center + a.direction*a.length*.5, b.center - b.direction*b.length*.5)
            self.assertEqual(a.uv_span[1], b.uv_span[0])

    def test_color_operators_use_separate_alpha(self):
        entry = effect("TypeBillboard3D", 1)
        p = ParticlePreview(entry).sample(1)[0]
        self.assertEqual(p.color, (64, 32, 32, 112))
        sprite = next(HitEmitter(entry).sprites(1))
        np.testing.assert_allclose(sprite.tint, np.asarray(p.color) / 255.)
        self.assertAlmostEqual(sprite.opacity, 112 / 255.)

    @unittest.skipUnless(os.getenv("REASY_TEST_OPENGL"), "Requires a desktop OpenGL 3.3 context")
    def test_gpu_matches_software_for_blends_orientation_and_resize(self):
        from file_handlers.efx.hit_gpu import HitRenderer
        app = QApplication.instance() or QApplication([])
        gpu = HitRenderer()
        self.addCleanup(gpu.close)
        pixels = np.random.default_rng(123).integers(0, 256, (16, 8, 4), dtype=np.uint8)
        for blend in (1, 3, 4):
            layers = [HitEmitter(effect(kind, blend), [pixels]) for kind in ("TypeBillboard3D", "TypeRibbonLength")]
            opts = dict(size=(224 + blend, 124), bloom=blend == 3, bright=blend == 4, exposure=.5)
            cpu = render_hit(layers, 3, **opts)
            image = gpu.render(layers, 3, **opts).convertToFormat(QImage.Format_RGBA8888)
            rgb = np.frombuffer(image.bits(), np.uint8).reshape((*cpu.shape[:2], 4))[:, :, :3]
            self.assertLess(np.abs(rgb.astype(float) - cpu).mean(), .1)
            self.assertGreater(np.abs(rgb.astype(float) - render_hit([], 3, **opts)).max(), 5)
