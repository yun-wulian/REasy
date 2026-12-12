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
    def test_rsz_array_and_object_transfer(self):
        from file_handlers.rsz.inspection import graph_value, load_rsz
        from file_handlers.rsz.transfer import FieldTransfer
        from tools.cli.runtime import MHR_REGISTRY
        from utils.type_registry import TypeRegistry
        path = Path(os.environ['REASY_MHR_ARMOR_USER'])
        registry = TypeRegistry(str(MHR_REGISTRY))
        donor = load_rsz(path, registry)
        root = donor.object_table[0]
        links = donor.parsed_elements[root]['_Param'].values
        first, second = links[0].value, links[1].value
        for mode in ('clone', 'merge'):
            output = self.folder / (mode + '.user.2')
            args = ['--merge-objects'] if mode == 'merge' else []
            result = self.cli('rsz', 'transfer', path, '--donor', path, '--instance', root, '--field',
                              '_Param[0]', '--donor-field', '_Param[1]', *args, '-o', output)['details']
            target = load_rsz(output, registry)
            self.assertEqual(result['copied_instances'], int(mode == 'clone'))
            self.assertEqual(target.object_table, [result['target_instance']])
            ref = target.parsed_elements[target.object_table[0]]['_Param'].values[0].value
            self.assertNotEqual(ref, second)
            self.assertEqual(graph_value(target, ref), graph_value(donor, second))
            self.assertEqual(graph_value(target, second), graph_value(donor, second))
        target = load_rsz(path, registry)
        links[:] = [links[0], links[0], links[1]]
        plan = FieldTransfer((target, root), (donor, root), ['_Param'])
        data, details = plan.apply()
        self.assertEqual(details['copied_instances'], 2)
        output = self.folder / 'shared.user.2'
        output.write_bytes(data)
        reopened = load_rsz(output, registry)
        ids = [v.value for v in reopened.parsed_elements[reopened.object_table[0]]['_Param'].values]
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[2])
        self.assertEqual(graph_value(reopened, ids[0]), graph_value(donor, first))
        with self.assertRaisesRegex(ValueError, 'out of range'):
            FieldTransfer((target, first), (donor, second), ['_SkillList[50]'])

    @unittest.skipUnless(os.getenv('REASY_MHR_ARMOR_USER'), 'Requires armorbasedata.user.2')
    def test_cross_layout_merge_keeps_fields_not_in_the_donor(self):
        from file_handlers.rsz.inspection import load_rsz
        from file_handlers.rsz.transfer import FieldTransfer
        from tools.cli.runtime import MHR_REGISTRY
        from utils.type_registry import TypeRegistry
        path = Path(os.environ['REASY_MHR_ARMOR_USER'])
        registry = TypeRegistry(str(MHR_REGISTRY))
        target, donor = load_rsz(path, registry), load_rsz(path, registry)
        root = donor.object_table[0]
        source = donor.parsed_elements[1]
        # Model a prior layout in which an unrelated field was renamed.
        source['_OldName'] = source.pop('_SymbolColor1')
        source['_OldName'].value = True
        source['_SkillList'].values[0].value = 25
        plan = FieldTransfer((target, root), (donor, root), ['_Param[0]'], merge_objects=True)
        self.assertEqual({row['field'] for row in plan.report()['skipped']},
                         {'_Param[0]._SymbolColor1', '_Param[0]._OldName'})
        data, details = plan.apply()
        candidate = self.folder / 'merged.user.2'
        candidate.write_bytes(data)
        values = load_rsz(candidate, registry).parsed_elements[1]
        self.assertFalse(values['_SymbolColor1'].value)
        self.assertEqual(values['_SkillList'].values[0].value, 25)
        self.assertEqual(details['copied_instances'], 0)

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

    @unittest.skipUnless(os.getenv('REASY_MHR_EPV') and os.getenv('REASY_MHWA_EPV'),
                         'Requires the Rise common and Wilds beta EPV fixtures')
    def test_pfb18_list_to_pfb17_array_across_registries(self):
        from file_handlers.rsz.inspection import load_rsz
        from tools.cli.runtime import MHR_REGISTRY
        from utils.type_registry import TypeRegistry
        source = Path(os.environ['REASY_MHR_EPV'])
        donor = Path(os.environ['REASY_MHWA_EPV'])
        registry = Path(MHR_REGISTRY).with_name('rszmhwilds_obt.json')
        out = self.folder / 'converted.pfb.17'
        report = self.cli('rsz', 'transfer', source, '--donor', donor, '--donor-registry', registry,
                          '--instance', 12, '--donor-instance', 370, '--field', 'Elements[2]',
                          '--donor-field', 'v1[13]', '--merge-objects', '-o', out)['details']
        self.assertEqual(report['merged_objects'], 2)
        self.assertEqual(report['copied_instances'], 0)
        self.assertIn('Elements[2].GUID', [r['field'] for r in report['skipped']])
        rise = TypeRegistry(str(MHR_REGISTRY))
        old, new = load_rsz(source, rise), load_rsz(out, rise)
        self.assertEqual(new.object_table, old.object_table)
        self.assertEqual(new.parsed_elements[5]['GroupNameLv0'].value.rstrip('\0'), 'Group_4')
        self.assertEqual(new.parsed_elements[6]['GUID'].guid_str, old.parsed_elements[6]['GUID'].guid_str)
