"""CLI transfer conflict resolution and target layout preservation."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from file_handlers.mdf.mdf_file import MatData, MdfFile, ParamHeader, TexHeader
from file_handlers.mdf.transfer import read
from tools.cli.main import main


def material(value, texture='old.tex', width=2):
    doc = MdfFile()
    doc.file_version = 23
    mat = MatData()
    mat.header.mat_name = 'Body'
    mat.header.mmtr_path = 'body.mmtr'
    mat.textures.append(TexHeader(tex_type='Base', tex_path=texture))
    mat.parameters.append(ParamHeader(name='Tint', component_count=width, parameter=(value, .5, 0., 0.)))
    doc.materials.append(mat)
    return doc.write()


class ValueTransfers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.target, self.base, self.donor, self.output = (
            self.folder / f'{name}.mdf2.23' for name in ('target', 'base', 'donor', 'output'))
        self.base.write_bytes(material(.25))
        self.args = [self.target, '--donor', self.donor, '--base', self.base, '--material', 'Body']

    def cli(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*map(str, args), '--json'])
        self.assertEqual(result, status, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue())

    def test_three_way_preserves_local_bindings(self):
        raw = material(.25, 'mine.tex')
        self.target.write_bytes(raw)
        self.donor.write_bytes(material(.75))
        plan = self.cli('mdf', 'compare', *self.args)
        self.assertEqual([item['field'] for item in plan['kept']], ['Base'])
        self.assertEqual([item['field'] for item in plan['changes']], ['Tint'])
        self.cli('mdf', 'transfer', *self.args, '-o', self.output)
        patched = self.output.read_bytes()
        mat = read(patched, self.output).materials[0]
        self.assertEqual(mat.textures[0].tex_path, 'mine.tex')
        self.assertEqual(mat.parameters[0].parameter[:2], (.75, .5))
        at = mat.parameters[0].param_abs_offset
        self.assertEqual(raw[:at] + raw[at+4:], patched[:at] + patched[at+4:])

    def test_conflict_blocks_entire_operation_and_explicit_selection_resolves_it(self):
        self.target.write_bytes(material(.5))
        self.donor.write_bytes(material(.75, 'incoming.tex'))
        plan = self.cli('mdf', 'compare', *self.args)
        self.assertFalse(plan['applicable'])
        self.assertEqual(plan['conflicts'][0]['field'], 'Tint')
        self.cli('mdf', 'transfer', *self.args, '-o', self.output, status=2)
        self.assertFalse(self.output.exists())
        self.cli('mdf', 'transfer', *self.args, '--texture', 'Base', '-o', self.output)
        mat = self.cli('mdf', 'query', self.output)['materials'][0]
        self.assertEqual(mat['textures'][0]['path'], 'incoming.tex')
        self.assertEqual(mat['parameters'][0]['value'], [.5, .5])

    def test_reject_wrong_width_and_protect_inputs(self):
        self.target.write_bytes(material(.25))
        self.donor.write_bytes(material(.75, width=3))
        report = self.cli('mdf', 'transfer', *self.args, '-o', self.output, status=2)
        self.assertIn('width', report['error'])
        self.cli('mdf', 'transfer', *self.args, '-o', self.base, status=2)
        self.assertEqual(self.base.read_bytes(), material(.25))

    @unittest.skipUnless(os.getenv('REASY_MHR_ARMOR_USER'), 'Requires armorbasedata.user.2')
    def test_rsz_selected_scalar_reopens(self):
        source = Path(os.environ['REASY_MHR_ARMOR_USER'])
        donor, candidate = self.folder / 'other.user.2', self.folder / 'candidate.user.2'
        self.cli('rsz', 'field-edit', source, '--instance', 1, '--set', '_SymbolColor1=true', '-o', donor)
        args = [source, '--instance', 1, '--field', '_SymbolColor1', '--donor', donor, '--base', source]
        report = self.cli('rsz', 'compare', *args)
        self.assertIs(report['changes'][0]['donor'], True)
        self.cli('rsz', 'transfer', *args, '-o', candidate)
        self.assertEqual(candidate.read_bytes(), donor.read_bytes())
        self.cli('rsz', 'transfer', *args, '--field', 'missing', '-o', self.output, status=2)
        self.assertFalse(self.output.exists())
