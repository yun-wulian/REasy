"""Wwise playback-graph commands: prepare jobs from an import IR, then build banks."""
import argparse
from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from services.file_io import check_output, publish_files
from tools.cli.runtime import integer

from services.audio.wwise_graph_importer import (
    import_batch, prepare_import_ir_jobs, prepare_music_import_ir_job,
)


def configure(domains):
    group = domains.add_parser('audio', help='Wwise playback-graph authoring')
    group.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    commands = group.add_subparsers(dest='command', required=True)

    parser = commands.add_parser('add-one-shots', help='Append Rise WEL triggers and independent v140 one-shots')
    parser.add_argument('source', type=Path, help='Rise event list (.wel.11)')
    parser.add_argument('--bank', type=Path, required=True, help='logic bank')
    parser.add_argument('--media', type=Path, required=True, help='matching _media bank')
    parser.add_argument('--template-trigger', type=integer, required=True, help='one-shot WEL trigger to clone')
    parser.add_argument('--cues', type=Path, required=True, help='JSON array of IDs and WEM paths')
    parser.add_argument('-o', '--output', type=Path, required=True, help='output directory for all three files')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(kind='bundle', run=one_shots, check_valid=True)

    parser = commands.add_parser('prepare', help='Extract playback graphs and write jobs.json from an import IR',
                                 description='Writes the selected graphs and jobs.json into --output, then '
                                             'attempts a build. Fill external_ids/field_resolutions for the '
                                             'reported unbound items and run `audio build` on jobs.json.')
    for name in ('import-ir', 'source-dir', 'template-dir'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('-o', '--output', required=True, type=Path, help='output directory')
    parser.add_argument('--namespace', required=True)
    parser.add_argument('--bank-template', action='append', default=[], metavar='SOURCE=TARGET_BASE')
    parser.add_argument('--dry-run', action='store_true', help='stage jobs temporarily and verify without publishing')
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(kind='bundle', run=prepare, check_valid=True)

    parser = commands.add_parser('prepare-music', help='Extract a layered music graph and write jobs.json',
                                 description='Writes music.playback.json and jobs.json into --output, then '
                                             'attempts a build.')
    for name in ('import-ir', 'source-bank', 'template'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('-o', '--output', required=True, type=Path, help='output directory')
    parser.add_argument('--namespace', required=True)
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(kind='bundle', run=prepare_music, check_valid=True)
    parser.add_argument('--dry-run', action='store_true', help='stage jobs temporarily and verify without publishing')

    parser = commands.add_parser('build', help='Compile and publish a playback batch')
    parser.add_argument('source', type=Path, help='reasy.playback-batch/1 jobs JSON')
    parser.add_argument('-o', '--output', required=True, type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(kind='bundle', run=run, check_valid=True)


def one_shots(args):
    from file_handlers.sound.one_shots import OneShot, add_one_shots

    rows = json.loads(args.cues.read_text(encoding='utf-8-sig'))
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a non-empty array of one-shots')
    paths = (args.source, args.bank, args.media)
    inputs = [*paths, args.cues]
    targets = [args.output / path.name for path in paths]
    if len(set(targets)) != len(targets):
        raise ValueError('WEL and bank filenames must be distinct')
    cues = []
    for i, row in enumerate(rows):
        if (not isinstance(row, dict) or set(row) != {'trigger', 'event', 'action', 'group', 'sound', 'source', 'wem'}
                or not isinstance(row['wem'], str) or not row['wem']):
            raise ValueError(f'One-shot {i} needs trigger, event, action, group, sound, source and wem')
        path = args.cues.parent / row['wem']
        inputs.append(path)
        cues.append(OneShot(**(row | {'wem': path.read_bytes()})))
    for target in targets:
        check_output(target, inputs)
    result = add_one_shots(*(path.read_bytes() for path in paths), template_trigger=args.template_trigger, cues=cues)
    outputs = dict(zip(targets, result, strict=True))
    if not args.dry_run:
        publish_files(outputs, inputs=inputs)
    return {'valid': True, 'dry_run': args.dry_run, 'triggers': [cue.trigger for cue in cues],
            'outputs': [{'path': str(path.resolve()), 'bytes': len(data)} for path, data in outputs.items()]}


def _prepare(args, make_jobs):
    with (TemporaryDirectory(prefix='reasy-audio-') if args.dry_run else nullcontext(args.output)) as stage:
        jobs = make_jobs(Path(stage))
        report = import_batch(jobs, args.output, dry_run=args.dry_run)
    return {'valid': report['status'] == 'built', 'output': str(args.output.resolve()), 'dry_run': args.dry_run,
            'jobs': None if args.dry_run else str((args.output / 'jobs.json').resolve()), 'details': report}


def prepare(args):
    templates = {}
    for item in args.bank_template:
        source, separator, target = item.partition('=')
        if not separator:
            raise ValueError('--bank-template requires SOURCE=TARGET_BASE')
        templates[source] = target
    return _prepare(args, lambda stage: prepare_import_ir_jobs(
        args.import_ir, args.source_dir, args.template_dir, stage, args.namespace, bank_templates=templates))


def prepare_music(args):
    return _prepare(args, lambda stage: [prepare_music_import_ir_job(
        args.import_ir, args.source_bank, args.template, stage, args.namespace)])


def run(args):
    manifest = json.loads(args.source.read_text(encoding='utf-8-sig'))
    if manifest.get('schema') != 'reasy.playback-batch/1':
        raise ValueError('Unsupported playback batch schema')
    report = import_batch(manifest['jobs'], args.output, dry_run=args.dry_run, inputs=[args.source])
    return {'valid': report['status'] == 'built', 'output': str(args.output.resolve()),
            'dry_run': args.dry_run, 'details': report}
