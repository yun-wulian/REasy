"""Identify an RSZ library for one document without changing the project."""
import struct

from ui.project_manager.rsz_jsons import DEFAULT_RSZ_JSONS, registry_choices
from utils.rsz_bundle import matches
from utils.rsz_selection import PRESET, resolve_choice


def instance_signatures(data):
    from .rsz_file import RszRSZHeader
    if not hasattr(data, 'find'):
        data = bytes(data)
    pairs = set()
    offset = data.find(b'RSZ\0')
    while offset >= 0:
        header = RszRSZHeader()
        try:
            end = header.parse(data, offset)
        except struct.error:
            break
        start = offset + header.instance_offset
        stride = 16 if header.version < 4 else 8
        if (end + 4 * header.object_count <= start and
                start + header.instance_count * stride <= offset + header.data_offset <= len(data)):
            for index in range(1, header.instance_count):
                pair = struct.unpack_from('<II', data, start + index * stride)
                if pair[0]:
                    pairs.add(pair)
            if data[:4] in (b'USR\0', b'SCN\0', b'PFB\0', b'RCOL'):
                break
        offset = data.find(b'RSZ\0', offset + 4)
    return tuple(sorted(pairs))


def settings_for_data(data, settings, choose=None):
    if not settings or not settings.get('rsz_json_auto'):
        return settings
    if (data[:4] not in (b'USR\0', b'SCN\0', b'PFB\0', b'RCOL', b'BHVT', b'HFSM', b'tfs2')
            and data[4:8] not in (b'mfs2', b'mfsm')):
        return settings
    pairs = instance_signatures(data)
    active = DEFAULT_RSZ_JSONS.get(settings.get('game_version'))
    if not pairs or (active and matches(active, pairs)):
        return dict(settings)
    options = {label: (game, name) for label, game, name in registry_choices()
               if name != active and matches(name, pairs)}
    preferred = [item for item in options.values() if item[0] == settings.get('game_version')]
    if len(preferred) == 1:
        game, name = preferred[0]
    elif len(options) == 1:
        game, name = next(iter(options.values()))
    elif options and choose:
        label = choose(list(options))
        if not label:
            return None
        game, name = options[label]
    else:
        return dict(settings)
    manual = settings.get('rsz_json_overrides', {}).get(game)
    path = resolve_choice(game, manual or PRESET + name)
    return dict(settings, game_version=game, rcol_json_path=path, rsz_json_auto=not manual)
