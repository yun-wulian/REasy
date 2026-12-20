"""Discover and add synchronized effect and sound cues."""

import json
from pathlib import Path

from tools.cli.runtime import EditResult, integer, mutation_parser, read_parser


def register(commands):
    parser = read_parser(commands, 'cues', 'List Rise point sounds and VFX openings, excluding range ends')
    parser.add_argument('--motion', type=integer, action='append')
    parser.add_argument('--effect', help='filter by exact EffectId')
    parser.set_defaults(inspect=query)
    parser = mutation_parser(commands, 'add-cues', 'Insert synchronized Rise VFX and sound point tracks')
    parser.add_argument('--template-motion', type=integer, required=True)
    parser.add_argument('--vfx-track', type=integer, help='zero-based VFX track on the template motion')
    parser.add_argument('--sound-track', type=integer, help='zero-based sound track on the template motion')
    parser.add_argument(
        '--cues',
        type=Path,
        required=True,
        help='JSON array with motion, frame or anchor, effect and/or trigger',
    )
    parser.set_defaults(run=add, extra_inputs=lambda args: (args.cues,))


def query(args):
    from file_handlers.motion.mhr.cues import list_cues

    rows = list_cues(args.source.read_bytes(), motion_ids=args.motion, effect=args.effect)
    return dict(count=len(rows), cues=rows)


def add(args):
    from file_handlers.motion.mhr.cues import add_cues

    rows = json.loads(args.cues.read_text(encoding='utf-8-sig'))
    raw, events = add_cues(
        args.source.read_bytes(),
        rows,
        template_motion=args.template_motion,
        vfx_track=args.vfx_track,
        sound_track=args.sound_track,
    )
    return EditResult(raw, dict(cues=events))
