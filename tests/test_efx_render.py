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
    def test_mesh_depth_winding_and_animation(self):
        from file_handlers.efx.hit_mesh import Part, _faces, rasterize
        points = np.array([[0., 0., 0.], [4., 0., 0.], [0., 4., 0.]])
        faces = _faces(points, np.array([[0, 1, 2], [2, 1, 0]]), ())
        np.testing.assert_equal(faces, [[0, 1, 2]])
        far = np.column_stack((points, np.ones_like(points)))
        near = far.copy()
        near[:, 2] = -.5
        near[:, 3] = .25
        for tris in ([far, near], [near, far]):
            _, values = rasterize(np.asarray(tris), (8, 8))
            self.assertEqual(values[0, 0, 1], .25)
            self.assertTrue(np.isinf(values[-1, -1, 0]))
        atlas = np.zeros((2, 3, 4), np.uint8)
        atlas[1] = 255
        part = Part(points, points, points[:, :2], faces, None, None,
                    (atlas, None, np.arange(3), np.zeros(3, int), 1), .5, None, (0, 0, 1, 1))
        for frame, value in [(0, -1.), (1, 0.), (2, 1.), (5, 1.)]:
            np.testing.assert_allclose(part.sample(frame)[0], value)

    @unittest.skipUnless(os.getenv("REASY_RISE_GPU_DIR"), "Requires Rise archives and desktop OpenGL")
    def test_native_hit_group_and_mesh_render(self):
        from pathlib import Path
        from file_handlers.efx.hit_gpu import HitRenderer
        from file_handlers.efx.hit_preview import Camera
        from file_handlers.efx.hit_preview_window import DEFAULT_EFFECT, load_emitter, open_document
        app = QApplication.instance() or QApplication([])
        root = Path(os.environ["REASY_RISE_GPU_DIR"])
        doc, resolve = open_document(root / DEFAULT_EFFECT, root)
        original = doc.write()
        indices = next(g['indices'] for g in doc.groups if g.name == '0:Slash_L')
        textures = {}
        layers = [load_emitter(doc.entries[i], resolve, textures) for i in indices]
        self.assertEqual(len(layers), 11)
        gpu = HitRenderer()
        self.addCleanup(gpu.close)
        all_layers = [load_emitter(entry, resolve, textures) for entry in doc.entries
                      if any(a.name.startswith("Type") for a in entry.attributes)]
        self.assertEqual(len(all_layers), 93)
        for layer in all_layers:
            self.assertTrue(list(layer.sprites(layer.delay + layer.life * .4)), layer.name)
        self.assertEqual(doc.write(), original)
        for emitters, frame, span in [(layers, 6, 16), ([layers[indices.index(4)]], 6, 3),
                                      ([load_emitter(doc.entries[77], resolve, textures)], 13, 3),
                                      ([load_emitter(doc.entries[38], resolve, textures)], 11, 3),
                                      ([load_emitter(doc.entries[89], resolve, textures)], 3, 3)]:
            opts = dict(size=(421, 255), camera=Camera(span=span))
            cpu = render_hit(emitters, frame, **opts)
            image = gpu.render(emitters, frame, **opts).convertToFormat(QImage.Format_RGBA8888)
            rgb = np.frombuffer(image.bits(), np.uint8).reshape((*cpu.shape[:2], 4))[:, :, :3]
            self.assertLess(np.abs(rgb.astype(float) - cpu).mean(), .1)
            self.assertGreater(np.count_nonzero(cpu != render_hit([], frame, **opts)), 500)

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

    @unittest.skipUnless(os.getenv("REASY_RISE_GPU_DIR"), "Requires Rise archives and desktop OpenGL")
    def test_additional_native_emitters_and_anchor(self):
        from pathlib import Path
        from file_handlers.efx.hit_gpu import HitRenderer
        from file_handlers.efx.hit_preview import Camera
        from file_handlers.efx.hit_preview_window import RisePreviewFiles, load_emitter
        from file_handlers.efx.efx_file import EfxFile
        app = QApplication.instance() or QApplication([])
        root = Path(os.environ["REASY_RISE_GPU_DIR"])
        resolve = RisePreviewFiles(root, root)
        gpu = HitRenderer()
        self.addCleanup(gpu.close)
        for name, index in (("cm/efd_0004_cm_00_0205", 2), ("cm/efd_0004_cm_00_0515", 3),
                            ("cm/efd_0004_cm_00_9100", 1), ("cm/efd_0004_cm_09_0035", 6),
                            ("cm/efd_0004_cm_10_0100", 1), ("ec/efd_ec055/efd_0004_ec055_00_0000", 11),
                            ("em/efd_em007/efd_0004_em007_07_0000", 5)):
            with self.subTest(name=name):
                raw = resolve(f"natives/stm/vfx/editor/efd_{name}.efx.2818730")[1]
                doc = EfxFile.from_bytes(raw, version=2818730)
                entry = doc.entries[index]
                if name.endswith("9100"):
                    with self.assertRaisesRegex(ValueError, "Missing ribbon anchor"):
                        load_emitter(entry, resolve, {})
                layer = load_emitter(entry, resolve, {}, anchors={"R_Weapon_00": (1., 0., 0.)})
                if layer.kind == "TypeGpuBillboard":
                    self.assertAlmostEqual(layer.get(layer.kind, "SizeScalar", None)[0], .03)
                    self.assertEqual(layer.alpha_rate, 5.)
                polygon = layer.kind == "TypeGpuPolygon"
                frame = layer.delay + (1. if polygon else layer.life * .4)
                opts = dict(camera=Camera(span=10 if polygon else 6), size=(421, 255))
                cpu = render_hit([layer], frame, **opts)
                self.assertTrue(np.any(cpu != render_hit([], frame, **opts)))
                im = gpu.render([layer], frame, **opts).convertToFormat(QImage.Format_RGBA8888)
                rgb = np.frombuffer(im.bits(), np.uint8).reshape((*cpu.shape[:2], 4))[:, :, :3]
                self.assertLess(np.abs(rgb.astype(float) - cpu).mean(), .1)
                self.assertEqual(doc.write(), raw)
