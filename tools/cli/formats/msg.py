"""Language-aware MSG operations."""
from pathlib import Path

from ..runtime import EditResult, read_parser, mutation_parser


def configure(commands):
    for command, parser, help_text in (
            ('compare', read_parser, 'Compare localized text by UUID or name'),
            ('copy-text', mutation_parser, 'Copy matching localized strings into a new MSG candidate')):
        sub = parser(commands, command, help_text)
        sub.add_argument('--donor', type=Path, required=True)
        sub.add_argument('--match', choices=('uuid', 'name'), default='uuid')
        sub.add_argument('--entry', action='append', help='exact UUID or name, repeatable')
        sub.add_argument('--language', action='append', help='language ID or name, repeatable. Default: common languages')
        if command == 'compare':
            sub.set_defaults(inspect=run)
        else:
            sub.set_defaults(run=run, extra_inputs=lambda args: (args.donor,))


def run(args):
    from file_handlers.msg.text_transfer import compare_text, copy_text, read_msg
    raw = args.source.read_bytes()
    donor = read_msg(args.donor.read_bytes())
    options = dict(key=args.match, entries=args.entry, languages=args.language)
    if args.command == 'compare':
        return compare_text(read_msg(raw), donor, **options)
    data, report = copy_text(raw, donor, **options)
    return EditResult(data, report)
