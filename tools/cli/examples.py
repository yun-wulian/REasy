"""Parser-derived argv examples. All write examples request verification only."""
import json
from pathlib import Path

from .field_help import ARRAYS

SUFFIX = {
    'mmtr': 'mmtr.220427553',
    'fsm': 'motfsm2.43', 'motion': 'motlist.528', 'clip': 'motlist.528', 'timeline': 'clip.43',
    'pfb': 'pfb.17', 'rsz': 'user.2', 'rcol': 'rcol.20', 'efx': 'efx.2818730', 'mdf': 'mdf2.23',
    'motbank': 'motbank.3', 'mcambank': 'mcambank.3', 'uvar': 'uvar.3', 'cfil': 'cfil.7',
    'msg': 'msg.539100710', 'wel': 'wel.11', 'gui': 'gui.270020', 'gcf': 'gcf.15', 'ift': 'ift.1',
    'oft': 'oft.1', 'tex': 'tex.28', 'uvs': 'uvs.7', 'mesh': 'mesh.2109148288',
    'audio': 'json', 'plan': 'json', 'move': 'json', 'inspect': 'motfsm2.43', 'batch': 'uvar.3',
}

# Scalar examples are pairs of a concrete selector and a JSON value.
VALUES = {
    'timeline': ('properties/0/keys/0/frame', 2.0), 'gui': ('objects/0/name', 'Panel'),
    'gcf': ('default_ruby_size_ratio', 0.5), 'ift': ('entries/0/width', 12.0),
    'msg': ('entries/0/content/0', 'Text'), 'wel': ('events/0/mEventId', 15),
    'cfil': ('status', 1), 'mdf': ('materials/0/parameters/0/value/0', 0.75),
    'uvs': ('sequences/0/patterns/0/left', 0.25), 'uvar': ('variables/0/value', 1.25),
    'motbank': ('items/0/bank_id', 7), 'mcambank': ('items/0/bank_id', 7),
    'rsz': ('Value', 1), 'efx': ('entries/0/attributes/0/fields/LocalPosition', [0, 1, 2]),
}
INSERT = {
    'gui': 'ui/image.tex',
    'gcf': 'ui/labels.msg',
    'ift': {'name': 'Icon', 'uv_sequence_no': 0, 'uv_pattern_no': 0, 'width': 16, 'height': 16},
    'mdf': {'name': 'Example', 'mmtr_path': 'template.mmtr'},
    'timeline': {'frame': 10, 'value': 1.25}, 'msg': {'name': 'Message2'}, 'wel': {'mEventId': 15},
    'cfil': '11111111-2222-3333-4444-555555555555', 'uvs': {'texture_index': 0, 'right': 1, 'bottom': 1},
    'uvar': {'name': 'Scale', 'type': 'Single', 'value': 1.0}, 'efx': {'name': 'Layer'},
    'motbank': {'bank_id': 1, 'path': 'motion/item.motlist'},
    'mcambank': {'bank_id': 1, 'path': 'camera/item.mcamlist'},
}
EXTRA = {
    'mdf copy': ['--name', 'MaterialCopy'],
    'rcol shape-add': ['--class', 'Example.Shape'],
    'rcol table-edit': ['--value', '"Example"'],
    'discover': ['fsm'], 'schema': ['fsm', 'state-transition', '--fields'], 'uvar copy': ['--name', 'ScaleCopy'],
    'capabilities': ['--format', 'motfsm'], 'fsm transitions': ['--limit', '3'],
    'fsm effect': ['--frame', '10'], 'fsm action-remove': ['--position', '0'],
    'fsm node-action-child': ['--no-action'], 'pfb element-edit': ['--rotate-delta', '0,0,10'],
    'clip property-range': ['--end-frame', '30'], 'clip events-drop': ['--from-frame', '10'],
    'clip sequence-copy': ['--sequence', '0'], 'rsz copy': ['--from', '0'],
    'rsz get': ['--path', 'Value'], 'rsz schema': ['--instance', '1'],
    'motion duplicate': ['--new-id', '2'], 'efx copy': ['--name', 'Copy'],
}


def _samples(path, args):
    group, op = path[0], path[-1]
    name = ' '.join(path)
    suffix = SUFFIX.get(group, group)
    src = str(args.source or 'sample.' + suffix)
    output = 'out/' + Path(src).name
    if name in ('audio build', 'motion build'):
        src = 'job.json'
    if name == 'pak pack':
        src = 'unpacked'
    if group == 'audio' or name in ('plan', 'pak extract', 'move retime', 'efx sequence', 'efx uvs-edit'):
        output = 'out'
    output = {'tex export-dds': 'out/image.dds', 'dds encode-tex28': 'out/image.tex.28',
              'oft export': 'out/font.ttf', 'bnk extract': 'out/media.wem', 'pck extract': 'out/media.wem',
              'efx preset-export': 'out/preset.json', 'pak pack': 'out/archive.pak'}.get(name, output)
    key, value = VALUES.get(group, ('items', 1))
    if op in ('insert', 'move', 'delete', 'copy'):
        key = ARRAYS.get(group, ['Items'])[0].replace('/N/', '/0/')
        value = INSERT.get(group, 1)
        if group == 'cfil':
            key = 'mask_guids'
    if name in ('rsz import', 'rsz new', 'rsz targets'):
        key = 'Items'
    if name == 'rsz link':
        key, value = 'Child', 2
    if group == 'efx' and op != 'set':
        if op in ('copy', 'import', 'preset-import', 'insert'):
            key = 'entries'
        elif op in ('move', 'delete'):
            key = 'entries/0'
        else:
            key = 'entries/0/attributes/0'
        if op == 'replace':
            key, value = 'expression_parameters/0', {'name': 'Scale', 'type': 0, 'value': 1.0}
        elif op == 'parameter-value':
            key, value = 'expression_parameters/0', 1.0
        elif op == 'material-value':
            key, value = key + '/fields/properties/0', 1
        elif op == 'curve-set':
            value = {'value_type': 5, 'keys': [{'time': 0, 'value': 1.0, 'interpolation': 2}]}
        elif op == 'expression-set':
            value = {'formula': '2'}
    if group == 'pak':
        key = 'natives/stm/data/sample.user.2'
    if name == 'rcol shape-edit':
        value = {'radius': 0.2}
    if name in ('rcol group-edit', 'rcol request-info'):
        value = {'name': 'Updated'}
    if group == 'mesh':
        value = [[0, 0, 0]]
    if group == 'clip' and op.endswith('-edit'):
        value = {'sequence-edit': {'total_frame': 30}, 'node-edit': {'name': 'Track'},
                 'property-edit': {'end_frame': 30}, 'key-edit': {'frame': 1}, 'speed-edit': {'rate': 1}}[op]
    if name == 'rcol userdata-edit':
        key = args.field_path or 'Value'
    if args.field_path and group in VALUES:
        key = args.field_path
    data = dict(source=src, output=output, other='other.' + suffix, path=key, text='AV',
                value=json.dumps(value, separators=(',', ':')), node=args.node or 'index:0',
                state=str(args.state or 0), states='0', order='1,0', klass='Example.Type',
                instance=str(args.instance or 1), set='Frame=10', assignments='Value=1',
                segment=['1', '0', '10', '1'], target='next' if group == 'motion' else 'index:1',
                import_ir='import.json', source_dir='banks', template_dir='templates',
                source_bank='source.bnk', template='template.bnk' if group == 'audio' else '0',
                property='Enabled', track='Track', old='Old', new='New', id='1', joint='Root',
                field='position', stream='streaming/sample.mesh.2109148288', output_stream='out/streaming/sample.mesh.2109148288',
                donor='donor.' + suffix, copy_source='entries/0', from_index='2' if op == 'import' else '0',
                from_fsm='other.motfsm2.43', from_node='index:1', template_node='index:1',
                copy_node='index:1', parent='index:0', name='Copy', new_id='2', frames='60',
                resource='vfx/custom/sample', effect_resource='vfx/custom/effect', entry='0',
                uvs='sample.uvs.7', font='font.ttf', wem='media.wem', plan='steps.json',
                donor_registry='registry.json', keywords='interpolation', namespace='sample',
                motion='1', source_id='1', target_id='2', template_motion='2',
                on_frame='1', off_frame='10', true_frame='1', false_frame='10', index='1' if op == 'move' else '0')
    if name == 'fsm state-transition':
        data['set'] = 'interpolationFrame=10'
    if group == 'fsm' and op in ('callback-add', 'callback-remove', 'logic-set', 'logic-not'):
        data.update(node='0', variable='Enabled', condition='Example.Condition')
    if name == 'ift copy':
        data['value'] = 'IconCopy'
    if name == 'msg copy':
        data['value'] = 'EntryCopy'
    if group == 'rcol' and args.request_index is not None:
        data['index'] = str(args.request_index)
    if name == 'fsm attack-clone':
        data['template'] = 'index:1'
    if group == 'clip' and op.endswith('-copy'):
        data['motion'] = '2'
    if name == 'efx sequence':
        data['frames'] = 'frame.png'
    if args.channel is not None:
        data['channel'] = str(args.channel)
    for key in ('motion', 'sequence', 'property_index', 'key_index', 'node_index', 'joint'):
        if getattr(args, key) is not None:
            data[key] = str(getattr(args, key))
    if name == 'efx preset-import':
        data['donor'] = 'preset.json'
    if name == 'motion import-wilds':
        data['donor'] = 'donor.motlist.1296'
    if name == 'motion convert-weapon':
        data.update(source=str(args.source or 'wpg_sample.motlist.992'), mesh='weapon.mesh.2109148288',
                    output='out/wpg_sample.motlist.528')
    if name == 'clip add-cues':
        data.update(cues='cues.json', template_motion='102', vfx_track='0', sound_track='11')
    if name == 'audio add-one-shots':
        data.update(source=str(args.source or 'sample.wel.11'), bank='sample.bnk.2.x64',
                    media='sample_media.bnk.2.x64', template_trigger='1', cues='sounds.json')
    if name == 'motion joint-graph':
        data['source'] = str(args.source or 'sample.jntexprgraph.6')
    if name == 'motion import-lmt':
        data['donor'] = 'donor.lmt'
    if name == 'efx convert-sunbreak':
        data['source'] = str(args.source or 'sample.efx.6227468')
        data['output'] = 'out/sample.efx.2818730'
    return data


def examples(path, parser, args, fields, context):
    samples = _samples(path, args)
    scalar = path[0] == 'fsm' and path[-1] in ('action-edit', 'condition-edit', 'event-edit')
    if scalar and args.source:
        if context.get('matched') != 1 or context.get('shared_behavior') == 'requires --allow-shared':
            return []
        samples['states'] = args.states or str(args.state if args.state is not None else 0)
        if args.klass:
            samples['klass'] = args.klass
        elif context.get('targets'):
            samples['klass'] = context['targets'][0]['class_name']
        for name, meta in fields.items():
            if isinstance(meta, dict) and meta.get('editable'):
                samples['set'] = f"{name}={meta['value']}"
                break
        else:
            return []
    if tuple(path) == ('fsm', 'state-transition') and args.field_path:
        field = fields[args.field_path]
        value = field.get('value', next(iter(field.get('enum', {})), 0))
        if args.field_path == 'interpolationFrame':
            value = 10
        samples['set'] = f'{args.field_path}={value}'
    if path[-1] == 'set' and args.field_path and args.source:
        field = fields.get(args.field_path, fields)
        if isinstance(field, dict) and 'value' in field:
            samples['value'] = json.dumps(field['value'], ensure_ascii=False)
        elif path[0] in ('gui', 'timeline', 'msg', 'ift', 'gcf'):
            return []
    if args.source and path[0] == 'clip' and path[-1].endswith('-edit'):
        selected = fields.get('selected') or fields.get('property', {})
        if path[-1] in ('key-edit', 'speed-edit') and 'frame' not in selected:
            if not fields.get('keys'):
                return []
            selected = fields['keys'][0]
            samples['key_index'] = str(args.offset)
        key = {'key-edit': 'frame', 'speed-edit': 'rate', 'property-edit': 'name', 'node-edit': 'name',
               'sequence-edit': 'total_frame'}[path[-1]]
        if key not in selected:
            return []
        samples['value'] = json.dumps({key: selected[key]}, ensure_ascii=False)
    if args.request_index is not None:
        target = next(((k, row) for k, row in fields.items() if 'set' in row.get('operations', ())
                       and 'value' in row and row['value'] is not None), None)
        if not target:
            return []
        samples['path'] = target[0]
        samples['value'] = json.dumps(target[1]['value'], ensure_ascii=False)
        samples['assignments'] = target[0] + '=' + samples['value']
    if path[0] == 'mesh' and args.source:
        if args.stream:
            samples['stream'] = str(args.stream)
        if args.field_path and fields.get('values'):
            samples.update(field=args.field_path, value=json.dumps(fields['values']))
    argv = list(path)
    required = {next((a for a in group._group_actions if a.dest in ('positions', 'track_index')),
                     group._group_actions[0]) for group in parser._mutually_exclusive_groups if group.required}
    if scalar and args.incoming:
        required = {a for a in parser._actions if a.dest == 'incoming'}
    if args.request_index is not None:
        required = {a for a in parser._actions if a.dest == 'index'}
    if path == ('motion', 'track-edit'):
        joint = 'node_index' if args.node_index is not None else 'joint'
        required = {a for a in parser._actions if a.dest in (joint, 'key_index', 'value')}
        samples['value'] = '{"frame":0}'
        if args.source:
            selected = fields.get('selected', {})
            if not selected.get('keys'):
                return []
            key = selected['keys'][0]
            samples.update(key_index=str(key['index']), node_index=str(selected['node_index']),
                           joint=selected['joint'], value=json.dumps({'value': key['value']}))
    if args.terminal and path == ('clip', 'key-edit'):
        required = {a for a in parser._actions if a.dest == 'terminal'}
    if path == ('rcol', 'userdata-edit'):
        required.update(a for a in parser._actions if a.dest == 'value')
    if args.chunk is not None:
        required = {a for a in parser._actions if a.dest == 'chunk'}
        samples['chunk'] = args.chunk
    if args.id is not None:
        samples['id'] = str(args.id)
    for arg in parser._actions:
        if not (arg.required or arg in required):
            continue
        if arg.option_strings:
            argv.append(arg.option_strings[0])
        if arg.nargs == 0:
            continue
        default = next(iter(arg.choices)) if arg.choices else '0'
        sample = samples.get(arg.dest, default)
        argv.extend(sample if isinstance(sample, list) else [str(sample)])
    argv.extend(EXTRA.get(' '.join(path), ()))
    if path[0] == 'mesh' and args.source and path[-1] in ('geometry', 'edit', 'edit-pair'):
        argv.extend(['--lod', str(args.lod), '--group', str(args.group), '--submesh', str(args.submesh),
                     '--start', str(args.offset)])
        if path[-1] == 'geometry' and args.field_path:
            argv.extend(['--field', args.field_path])
        if args.stream and path[-1] != 'edit-pair':
            argv.extend(['--stream', str(args.stream)])
    if path == ('bnk', 'hirc-edit'):
        if args.source:
            editable = next((f for f in fields.values() if f['editable']), None)
            if not editable:
                return []
            argv.extend(['--value', json.dumps({editable['path']: editable['value']})])
        else:
            argv.extend(['--operation', 'copy', '--value', '2'])
    if args.shape is not None:
        argv.extend(['--shape', str(args.shape)])
    if args.material and any(a.dest == 'material' for a in parser._actions):
        argv.append('--material')
    if scalar and args.position is not None:
        argv.extend(['--position', str(args.position)])
    if scalar and args.exact:
        argv.append('--exact')
    if tuple(path) == ('fsm', 'transitions') and args.node:
        argv.extend(['--node', args.node])
    if path[0] == 'clip' and any(a.dest == 'sequence' for a in parser._actions):
        argv.extend(['--sequence', samples.get('sequence', '0')])
        if args.scope:
            argv.extend(['--scope', args.scope])
    if args.registry and any(a.dest == 'registry' for a in parser._actions):
        argv.extend(['--registry', str(args.registry)])
    if any(a.dest == 'dry_run' for a in parser._actions):
        argv.append('--dry-run')
    argv.append('--json')
    return [argv]
