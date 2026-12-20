"""Add a new effect Element to an MHR PFB by deep-cloning an existing one.

A complete element is an instance of ``via.effect.script.EPVStandardData.Element`` plus its
nested sub-structures, which live in Object arrays and therefore have to be cloned explicitly:

* ``via.effect.script.EPVDataElement.GroupInfo``   (``GroupInfoList``)
* ``via.effect.script.GroupNameParameter``          (``GroupNameParameters``)
* ``via.effect.script.EffectCustomExternParameter`` (``ExternParameters``)
* ``via.effect.script.EffectManager.LODInfo``       (``LODLevels``)

The clone keeps the same effect resource by default, gets a fresh GUID and a new ID, and its
rotation can be nudged (``--rotate-delta``, e.g. a roll about the front-back axis) so a move can
reuse another move's effect under a different angle.  Everything else is verified unchanged.

"""
import argparse
from pathlib import Path
from uuid import UUID

from file_handlers.rsz.effect_elements import clone_element, effect_path, find_element
from .common import open_pfb, snapshot, find_root, triple


def element_list(rsz, registry, root):
    """Ordered snapshot of the root's Elements array (element IDs repeat, so no dict)."""
    out = []
    for item in rsz.parsed_elements[root]['Elements'].values:
        element = getattr(item, 'value', 0)
        out.append((rsz.parsed_elements[element]['ID'].value, snapshot(rsz, element)))
    return out


def configure(parser):
    parser.add_argument('--clone', type=int, required=True, help='source element ID to copy')
    parser.add_argument('--clone-position', type=int, help='array position, for duplicate element IDs')
    parser.add_argument('--new-id', type=int, required=True, help='ID for the new element')
    parser.add_argument('--rotate-delta', type=triple, default=None, help='added to the cloned Rotation, X,Y,Z degrees')
    parser.add_argument('--rotate', type=triple, default=None, help='absolute Rotation for the new element, X,Y,Z degrees')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--keep-guid', action='store_true', help='reuse the source GUID instead of a fresh one')
    group.add_argument('--guid', type=UUID, help='explicit GUID for reproducible builds')
    parser.add_argument('--donor', type=Path, help='read the source element from another Rise EPV')
    parser.add_argument('--effect-resource', type=effect_path, help='replace the cloned v0 link with this .efx')
    parser.add_argument('--clear-groups', action='store_true', help='drop group and terrain selectors')
    parser.add_argument('--color-enable', action=argparse.BooleanOptionalAction, help='override ColorEnable')


def run(args):
    delta = tuple(args.rotate_delta) if args.rotate_delta is not None else None
    SOURCE = args.source.resolve()
    handler = open_pfb(SOURCE)
    rsz, registry = handler.rsz_file, handler.type_registry
    root = find_root(rsz, registry)
    before = element_list(rsz, registry, root)
    donor = open_pfb(args.donor.resolve()).rsz_file if args.donor else None
    origin = donor if donor is not None else rsz
    _, source = find_element(origin, args.clone, args.clone_position)
    expected = snapshot(origin, source)
    new_element = clone_element(rsz, args.clone, args.new_id, position=args.clone_position,
                                rotation=args.rotate, rotation_delta=delta, keep_guid=args.keep_guid,
                                donor=donor, guid=args.guid, effect_resource=args.effect_resource,
                                clear_groups=args.clear_groups, color_enable=args.color_enable)
    rotation = rsz.parsed_elements[new_element]['Rotation']

    output = handler.rebuild()

    # --- verify against a freshly parsed copy
    verifier = open_pfb(SOURCE, output)
    after_rsz = verifier.rsz_file
    after_root = find_root(after_rsz, verifier.type_registry)
    after = element_list(after_rsz, verifier.type_registry, after_root)
    assert len(after) == len(before) + 1, (len(after), len(before))
    for position, (element_id, description) in enumerate(before):
        assert after[position] == (element_id, description), f'element {position} (ID {element_id}) changed'
    print(f'existing elements unchanged: {len(before)} (ordered, duplicates included)')
    new_description = after[-1][1]
    expected['ID'] = args.new_id
    expected['Rotation'] = tuple(round(float(getattr(rotation, axis)), 4) for axis in ('x', 'y', 'z'))
    if not args.keep_guid:
        expected['GUID'] = str(args.guid) if args.guid else rsz.parsed_elements[new_element]['GUID'].guid_str
    if args.color_enable is not None:
        expected['ColorEnable'] = args.color_enable
    if args.clear_groups:
        expected.update(GroupInfoList=[], GroupNameParameters=[])
    if args.effect_resource:
        expected['v0'] = [args.effect_resource + '\0']
    if args.effect_resource or args.donor:
        resources = {path.rstrip('\0') for path in expected['v0']} - {''}
        if not resources.issubset(after_rsz._resource_str_map.values()):
            raise ValueError('Missing cloned EPV resource registration')
    if new_description != expected:
        raise ValueError(f'Cloned element {args.new_id} differs from the requested values')
    print(f'new element ID={args.new_id} verified')
    after_root_index = find_root(after_rsz, verifier.type_registry)
    assert after_root_index == len(after_rsz.instance_infos) - 1, \
        f'container root must stay the last instance, got #{after_root_index} of {len(after_rsz.instance_infos)}'
    print(f'container root is still the last instance: #{after_root_index} of {len(after_rsz.instance_infos)}')
    verifier_handler_output = verifier.rebuild()
    assert verifier_handler_output == output, 'not stable'


    return bytes(output)
