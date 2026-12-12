"""Set typed request parameters against the native root selected by the RCOL layout."""
import argparse
from pathlib import Path

from file_handlers.rsz.authoring import change
from services.resource_edits import json_value
from tools.cli.runtime import MHR_REGISTRY
from .selection import configure as configure_selection, resolve
from .shape import _read
from .structure import userdata_root, verified


def assignment(text):
    name, separator, value = text.partition('=')
    if not separator or not name:
        raise argparse.ArgumentTypeError('Use FIELD=VALUE')
    try:
        return name, int(value, 0)
    except ValueError:
        if value.casefold() in ('true', 'false'):
            return name, value.casefold() == 'true'
        if value.startswith(('[', '{', '"')):
            return name, json_value(value)
        try:
            return name, float(value)
        except ValueError:
            return name, value


def configure(parser):
    configure_selection(parser, required=True)
    parser.add_argument('--registry', type=Path, default=MHR_REGISTRY)
    parser.add_argument('--set', dest='assignments', action='append', type=assignment, required=True, metavar='FIELD=VALUE')


def run(args):
    handler = _read(args, args.source.read_bytes())
    i = resolve(handler.rcol, args)
    instance = userdata_root(handler.rcol, i, None)
    for name, value in args.assignments:
        change(handler.rcol.rsz, 'set', instance, name, value=value)
    return verified(args, handler, dict(index=i, instance=instance, fields=[k for k, _ in args.assignments]))
