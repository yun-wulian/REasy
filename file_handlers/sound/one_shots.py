"""Append independent one-shots to a Rise WEL and a split Wwise v140 bank pair."""

from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from file_handlers.wel.wel_file import WELFile
from . import bnk_parser as bnk
from .playback_graph import build_v140_from_template, native_template_fields
from .wem_decoder import decode_wem


@dataclass(frozen=True)
class OneShot:
    trigger: int
    event: int
    action: int
    group: int
    sound: int
    source: int
    wem: bytes


def _read(wel_raw, bank_raw, media_raw):
    wel = WELFile()
    if not wel.read(wel_raw) or wel.write() != wel_raw:
        raise ValueError('Expected a lossless WEL event list')
    bank, media = map(bnk.parse_bnk, (bank_raw, media_raw))
    if media.objects or any(b.bank_version != 140 or b.warnings for b in (bank, media)):
        raise ValueError('Expected intact split v140 logic and media banks')
    name = PurePosixPath(wel.bank_path.replace('\\', '/')).stem
    if bank.bank_id != bnk.wwise_id_from_name(name) or media.bank_id != bnk.wwise_id_from_name(
        name + '_media'
    ):
        raise ValueError('Bank IDs do not match the WEL bank and its _media companion')
    if len({o.object_id for o in bank.objects}) != len(bank.objects):
        raise ValueError('Ambiguous bank object IDs')
    if any(not t.available or not t.payload_complete for t in media.tracks) or len(
        {t.source_id for t in media.tracks}
    ) != len(media.tracks):
        raise ValueError('Incomplete or ambiguous embedded media')
    return wel, bank, media


def _template(wel, bank, media, trigger):
    entries = [w for w in wel.events if w.mTriggerId == trigger]
    if len(entries) != 1:
        raise ValueError(f'Template trigger {trigger} resolves to {len(entries)} WEL entries')
    entry = entries[0]
    play = next((e for e in bank.events if e.object_id == entry.mEventId), None)
    if not play or play.unresolved_ids or len(play.reachable_object_ids) != 3:
        raise ValueError('Expected one Play action, one container and one sound')
    objects = {o.object_id: o for o in bank.objects}
    action, group, sound = (objects[i] for i in play.reachable_object_ids)
    mixer = objects.get(group.parent_id)
    if (
        not mixer
        or (action.type_id, group.type_id, sound.type_id, mixer.type_id) != (3, 5, 2, 7)
        or play.action_ids != (action.object_id,)
        or action.action_name != 'Play'
        or action.action_target_id != group.object_id
        or action.action_target_is_bus
        or native_template_fields(action).get('Required bank') not in (0, bank.bank_id)
        or group.child_ids != (sound.object_id,)
        or sound.parent_id != group.object_id
        or group.object_id not in mixer.child_ids
        or len(sound.sources) != 1
    ):
        raise ValueError('Unsupported one-shot routing')
    fields = native_template_fields(group)
    src = sound.sources[0]
    if (
        fields.get('Playlist/Item count') != 1
        or fields.get('Playlist/1/Object') != sound.object_id
        or fields.get('Playlist behavior/Loop count') != 1
        or src.plugin_id != 0x40001
        or src.stream_type != 0
        or not any(t.source_id == src.source_id and t.length == src.in_memory_size for t in media.tracks)
    ):
        raise ValueError('Expected one non-looping playlist item with embedded Vorbis media')
    return entry, objects[play.object_id], action, group, sound, mixer


def _clone(obj, dest, fields):
    return replace(obj, object_id=dest, payload=build_v140_from_template(obj, dest, fields=fields))


def _insert(ordered, ids, child, parent):
    """Keep child-before-parent blocks and the original order of sibling subgraphs."""
    previous = max((i for i in ids if i < parent.object_id), default=None)
    if previous is not None:
        pos = next(i for i, obj in enumerate(ordered) if obj.object_id == previous) + 1
    else:
        first = min(ids)
        pos = next(i for i, obj in enumerate(ordered) if obj.object_id == first)
        # Walk backwards through the first sibling's inline dependencies.
        deps = set(ordered[pos].event_action_ids or ordered[pos].child_ids)
        while pos and ordered[pos - 1].object_id in deps:
            pos -= 1
            deps.update(ordered[pos].child_ids)
    ordered[pos:pos] = [child, parent]
    ids.append(parent.object_id)


def _validate_cues(wel, bank, media, cues):
    if not cues:
        raise ValueError('At least one one-shot is required')
    used = {o.object_id for o in bank.objects} | {e.mEventId for e in wel.events}
    used.update(t.source_id for b in (bank, media) for t in b.tracks)
    triggers = {w.mTriggerId for w in wel.events}
    for cue in cues:
        ids = (cue.event, cue.action, cue.group, cue.sound, cue.source)
        if any(type(i) is not int or not 0 < i <= 0xFFFFFFFF for i in (*ids, cue.trigger)):
            raise ValueError('One-shot IDs must be nonzero uint32 integers')
        if cue.trigger in triggers or len(set(ids)) != len(ids) or used.intersection(ids):
            raise ValueError(f'Occupied trigger, object or media ID for trigger {cue.trigger}')
        triggers.add(cue.trigger)
        used.update(ids)
        info = bnk.parse_wem_metadata(cue.wem)
        if (info.codec, info.channels, info.sample_rate) != ('Wwise Vorbis', 1, 48000) or int.from_bytes(
            cue.wem[4:8], 'little'
        ) + 8 != len(cue.wem):
            raise ValueError(f'Trigger {cue.trigger} requires a complete mono 48 kHz Vorbis WEM')
        pcm = decode_wem(cue.wem)
        if pcm.rate != 48000 or pcm.samples.shape[1] != 1 or not pcm.samples.size:
            raise ValueError(f'Invalid decoded one-shot for trigger {cue.trigger}')


def add_one_shots(wel_raw, bank_raw, media_raw, *, template_trigger, cues):
    """Return all three verified resources. The source event and its media remain playable."""
    wel, bank, media = _read(wel_raw, bank_raw, media_raw)
    entry, event, action, group, sound, mixer = _template(wel, bank, media, template_trigger)
    cues = list(cues)
    _validate_cues(wel, bank, media, cues)
    ordered = list(bank.objects)
    events = [e.object_id for e in bank.events]
    children = list(mixer.child_ids)
    if (
        events != sorted(events)
        or children != sorted(children)
        or wel.events != sorted(wel.events, key=lambda e: e.mTriggerId)
    ):
        raise ValueError('Expected sorted Rise event, mixer child and trigger lists')
    siblings = set(children)
    if [o.object_id for o in ordered if o.object_id in siblings] != children:
        raise ValueError('Mixer children must have corresponding ordered bank objects')
    for cue in sorted(cues, key=lambda c: c.group):
        sample = _clone(
            sound,
            cue.sound,
            {
                'Node/Parent': cue.group,
                'Source/Source ID': cue.source,
                'Source/In-memory media bytes': len(cue.wem),
            },
        )
        container = _clone(group, cue.group, {'Children/Child 1': cue.sound, 'Playlist/1/Object': cue.sound})
        _insert(ordered, children, sample, container)
    for cue in sorted(cues, key=lambda c: c.event):
        _insert(
            ordered,
            events,
            _clone(action, cue.action, {'Target': cue.group}),
            _clone(event, cue.event, {'Actions/Action 1': cue.action}),
        )
        wel.events.append(replace(entry, mTriggerId=cue.trigger, mEventId=cue.event))
    ordered[ordered.index(mixer)] = replace(mixer, payload=bnk.set_hirc_children(mixer, sorted(children)))
    logic = bnk.rewrite_soundbank(
        bank_raw, {}, hirc_payload=bnk._pack_hirc(ordered, bank.hirc_trailing), hirc_source_renames={}
    )
    sounds = {cue.source: cue.wem for cue in cues}
    data = bnk.rewrite_soundbank(media_raw, sounds, added_source_ids=set(sounds))
    wel.events.sort(key=lambda e: e.mTriggerId)
    output = wel.write(), logic, data
    check, new_bank, new_media = _read(*output)
    by_id = {o.object_id: o for o in new_bank.objects}
    if (
        check.events != wel.events
        or [e.object_id for e in new_bank.events] != sorted(events)
        or by_id[mixer.object_id].child_ids != tuple(sorted(children))
        or any(by_id[o.object_id].payload != o.payload for o in bank.objects if o is not mixer)
    ):
        raise ValueError('Event list, mixer or original objects changed unexpectedly')
    tracks = {t.source_id: t for t in new_media.tracks}
    if tracks.keys() != {t.source_id for t in media.tracks} | sounds.keys() or any(
        bnk.embedded_wem_view(media_raw, t) != bnk.embedded_wem_view(data, tracks[t.source_id])
        for t in media.tracks
    ):
        raise ValueError('Original embedded media changed unexpectedly')
    for cue in cues:
        _, ev, act, grp, snd, mix = _template(check, new_bank, new_media, cue.trigger)
        src = snd.sources[0]
        if (
            (ev.object_id, act.object_id, grp.object_id, snd.object_id, src.source_id)
            != (cue.event, cue.action, cue.group, cue.sound, cue.source)
            or mix.object_id != mixer.object_id
            or src.in_memory_size != len(cue.wem)
            or bnk.embedded_wem_view(data, tracks[cue.source]) != cue.wem
        ):
            raise ValueError(f'One-shot verification failed for trigger {cue.trigger}')
    return output
