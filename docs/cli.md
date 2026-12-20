# REasy resource CLI

Run from the repository root with its Python environment:

```powershell
.\.venv315\Scripts\python.exe -m tools --help
.\.venv315\Scripts\python.exe -m tools clip --help
.\.venv315\Scripts\python.exe -m tools clip event-move --help
```

## Command groups

| Group | Commands |
| --- | --- |
| `discover`, `search`, `inspect` | Browse domains, search command and field names, identify an input file |
| `capabilities`, `schema` | Handler coverage, arguments, field metadata and example argv |
| `fsm` | Query/dump, transitions, validation, `variables`, `callback-add`, `callback-remove`, `logic-set`, `logic-not`, node/Action/Condition/State edits, cloning, derivations, events. See the [detailed guide](fsm_cli.md) |
| `motion` | `query`, `tracks`, `track-edit`, `validate`, `diff`, `duplicate`, `bake`, `import-wilds`, `import-lmt`, `convert-weapon`, `joint-graph`, `build` |
| `motbank`, `mcambank` | Motion and camera bank entries and paths |
| `timeline` | Standalone CLIP, TML and UCurve tracks, nodes, properties, keys and references |
| `audio` | `prepare`, `prepare-music` (jobs from an import IR), `build` (bound playback graph jobs), `add-one-shots` |
| `clip` | Embedded CLIP inspection, validation, sequence/node/property/key copy, edit and delete, speed points, tracks, events, `cues`, `add-cues`, property ranges and Boolean windows |
| `pfb` | `query`, `elements`, `element-add`, `element-edit`, `import-wilds` |
| `rcol` | Requests, shape groups, geometry, typed userdata, ignore tags and generated joints |
| `rsz` | Typed fields, arrays, references, object graphs, dependencies, validation, `compare` and `transfer` for PFB, SCN, USER and bare RSZ including WCC |
| `uvar` | Typed variables, nested groups, expression nodes, connections and parameters |
| `pak` | `query`, `extract`, `pack` with offline pack verification |
| `mdf`, `uvs` | MDF2 parameters, texture and MMTR paths, material `compare` and `transfer`, UV patterns and sequences |
| `mmtr` | SDF shader program inventory, interface comparison and experimental shader replacement |
| `mesh` | `query`, `geometry`, `edit`, `edit-pair`, `batch` for existing MESH buffers |
| `tex`, `dds` | `query`, `validate`, `tex export-dds`, `dds encode-tex28` |
| `bnk`, `pck`, `wem`, `wel` | HIRC graphs, settings, media replacement, AKPK inventory and extraction, WEM metadata and WEL events |
| `msg`, `cfil` | Localized messages, `compare`, `copy-text`, language and parameter columns, collision filters |
| `gui`, `gcf`, `ift`, `oft`, `fol` | GUI properties and animations, font resources, icon atlases, SFNT metrics and payloads, foliage metadata |
| `efx` | `query`, `sample`, `references`, `validate`, `diff`, `new`, `set`, `insert`, `copy`, `delete`, `move`, `replace`, `import`, `preset-export/import`, `parameter-value`, `material-value`, `curve-set/delete`, `expression-set/delete`, `sequence`, `uvs-edit`, `apply`, `batch`, `convert-sunbreak`, `audit-sunbreak`. World 711800 has inspection only |
| `batch` | Chain editing commands against one candidate file |
| `plan` | Stage edits for multiple resources, then publish together |
| `move` | `check`, `retime`: validate or retime an explicit MOTLIST/FSM/RCOL bundle |

## Visual editing from the CLI

Use the Rise registry for these FSM commands. Bank 0 contains local variables. Banks 1 and above refer to base variables. `callback-add` joins a new condition to the expression. `logic-set` changes an existing AND or OR operator. `logic-not` wraps a branch in NOT or removes the selected NOT. These commands default to the root. Pass `--node INDEX` to edit a nested node. Choose a `branch: true` node from `variables` for callback insertion. All uses of that Boolean output are routed through the new operator.

`callback-remove` requires a callback node index. It removes a single child of a binary AND or OR, reconnects the remaining child and frees an unshared condition. Removing a sole callback clears the expression. Remove an enclosing NOT first. Use the returned node indices for the next command, since deletion can renumber nodes.

```powershell
python -m tools fsm variables input.motfsm2.43 --bank 0 --json
python -m tools fsm callback-add input.motfsm2.43 --variable Tree_A3AC5DB6_71966264 --condition snow.player.fsm.PlayerFsm2ConditionStick --join or -o added.motfsm2.43
python -m tools fsm logic-set added.motfsm2.43 --variable Tree_A3AC5DB6_71966264 --operator and -o joined.motfsm2.43
python -m tools fsm logic-not input.motfsm2.43 --variable Tree_A3AC5DB6_71966264 --node 1 -o inverted.motfsm2.43
python -m tools fsm callback-remove added.motfsm2.43 --variable Tree_A3AC5DB6_71966264 --node 3 -o removed.motfsm2.43
python -m tools efx sample input.efx.2818730 --entry 0 --frame 12.5 --seed 4 --json
python -m tools efx render input.efx.2818730 --group "0:Slash_L" --frame 4 --game-dir "D:\Games\MonsterHunterRise" --renderer gpu -o preview.png --json
python -m tools msg compare base.msg.539100710 --donor translated.msg.539100710 --language SimplifiedChinese --json
python -m tools msg copy-text base.msg.539100710 --donor translated.msg.539100710 --language 13 -o result.msg.539100710
```

EFX sampling uses the same particle approximation as Preview and reports unsupported channels. For a Rise hit preview, `efx render` accepts a named group or repeated `--entry` indices. It resolves UVS, TEX, MESH and MDF2 files from the project or game directory. Group reports list omitted layers. Explicit entry requests fail if a layer is unavailable. CPU rendering is the CLI default. GPU rendering requires desktop OpenGL 3.3.

For a strain ribbon attached to a bone, supply its position in emitter-local coordinates, for example `--anchor R_Weapon_00 1 0 0`. Repeat for additional bones. The preview uses a fixed anchor and does not track a live skeleton. Material previews use the primary texture or MDF base map, supported overrides and vertex animation atlases. Shader programs, random motion, scene depth and external behavior scripts can differ in game.

MSG transfers match UUIDs by default. Use `--match name` for unique names. Repeat `--entry` or `--language` to narrow the transfer. Only shared entries and languages are copied. The target retains its sound IDs, attributes and entry order.

## MDF and RSZ value transfers

The first file is the target. `compare` reports proposed changes and `transfer` writes a separate candidate. Without `--base`, donor values replace selected target values. With a common ancestor, local-only changes are kept. If both sides changed the same field differently, the report includes all three values and transfer stops before publishing. A vector parameter counts as one field.

```powershell
python -m tools mdf query target.mdf2.23 --json
python -m tools mdf compare target.mdf2.23 --donor edit.mdf2.23 --base original.mdf2.23 --material Hair --parameter Hair_Color --json
python -m tools mdf transfer target.mdf2.23 --donor edit.mdf2.23 --base original.mdf2.23 --material Hair --parameter Hair_Color --texture BaseAlphaMap -o candidate.mdf2.23
python -m tools rsz compare target.user.2 --donor edit.user.2 --base original.user.2 --instance 1 --field _SymbolColor1 --json
python -m tools rsz transfer target.user.2 --donor edit.user.2 --instance 1 --donor-instance 3 --field _SymbolColor1 -o candidate.user.2
```

MDF matches the target material by exact name. Use `--donor-material` to map a different donor name. Without selectors, every target parameter and texture slot is requested and the templates must match. Explicit selectors allow different templates, with matching parameter widths required. Texture transfers copy the path only.

RSZ requires at least one `--field`. Use `--base-instance` and `--donor-instance` if indices differ. Use `--registry`, `--donor-registry` and `--base-registry` for the corresponding RSZ dumps. The owner class and selected field types must match. For one selection, `--donor-field` and `--base-field` can select different names or zero-based array positions.

```powershell
python -m tools rsz transfer target.user.2 --donor edit.user.2 --instance 1 --donor-instance 2 --field _SkillList -o array.user.2
python -m tools rsz compare target.user.2 --donor edit.user.2 --instance 1901 --field "_Param[0]" --donor-field "_Param[1]" --merge-objects --json
```

Use `rsz query` to find the indices in your own files. Whole arrays replace the selection, including length. A copied object reference imports its reachable graph, preserving shared references inside the copy. Existing instances remain available to other references. Read `target_instance` in the output before chaining commands because insertion can move the target. Object imports require compatible registries. External userdata links retain their resource paths. Embedded userdata needs its own editor.

Use `--merge-objects` to keep existing target references and reconcile matching fields by name, including across layouts. The merge follows existing links, checks sharing and pairs object arrays by position. Select individual elements when lengths differ. Review `skipped` for layout-specific fields and `conflicts` for edits made on both sides. Changes to a shared target object affect all its references.

Motion/CLIP and effect/attack recipes target MHR MOTLIST 528, MOT 495, CLIP 43,
PFB 17, and RCOL 20. Wilds import reads MOTLIST 992/1296 and writes a Rise target.
RSZ commands accept `--registry PATH`; the default is the bundled MHRise registry.
They use the existing format handlers and reject registry mismatches.

Wilds OBT resources use `resources/data/dumps/rszmhwilds_obt.json`; the retail
`rszmhwilds.json` remains separate. In Settings, **RSZ JSON Path → Presets → MHWilds OBT**
pins the bundled beta registry for MHWilds. Check **Automatic RSZ JSON** to restore
automatic selection. EPV providers and ShellEffectParam USER files have an
**Effects (read only)** tab with filtering, joint controls, resource paths, and raw fields.
Right-click an element to copy paths or open a referenced resource through the current
project's resource context.
Stripped `v0`/`v1` names are retained. The read-only view does not apply retail enum labels.

```powershell
$obt = 'resources/data/dumps/rszmhwilds_obt.json'
& $py -m tools rsz effects epvr_it03.pfb.18 --registry $obt --json
& $py -m tools rsz effects epvr_it03.pfb.18 --registry $obt --root 74 --fixed-id 6 --fields --json
& $py -m tools rsz effects unpacked/natives/stm --registry $obt --recursive --json
```

`rsz effects` reports every EPV container, its selectors, element array position, base
`ID`, Expert `ElementID_Fixed`, mount/timing controls, and EFX/PFB/USER references with
their physical instance/field paths. `--id` filters the base ID; `--fixed-id` filters
the separate Expert field. IDs can repeat across containers; `--root` selects a container
instance. `--fields` includes full typed element fields. This command reads resources;
the existing PFB editing recipes retain their Rise format contract.
Native edit APIs and JSON inspection views live under `file_handlers`; MHR composition
and audio toolchain APIs live under `services/mhr` and `services/audio`. CLI modules
under `tools/cli/formats` adapt those APIs.
Offline format-validation generators and manual Lua checks live under `tests/fixtures`.

## Discover commands and edit a resource

Start with a file, a keyword or the domain list. Each line below is independent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m tools discover --compact
& $py -m tools discover fsm --kind read --compact
& $py -m tools inspect state.motfsm2.43 --compact
& $py -m tools search interpolation --format motfsm2 --kind write --json
& $py -m tools schema fsm state-transition --fields --examples --compact
```

`discover` lists domains with one-line summaries. Add a domain or `--format` to list actions.
`search` matches all supplied keywords across names, options, descriptions, known field paths and
selected English and Chinese keywords. It returns ten matches by default. Use `--limit` and
`--offset` to continue from `next_offset`. Normal search results include a suggested `next` argument array.

`inspect` reads up to 256 bytes and reports candidate operations. It uses signatures where available,
and filename routing for WEL and MOV. The filename version and binary header version may differ.
Use the suggested query or a format-specific validation command to check layout support.
For standalone CLIP use `timeline`. MOTLIST files offer `motion` and embedded `clip` commands.

`--compact` implies JSON and removes formatting whitespace. Discovery results omit redundant hints and
schema arguments omit help strings. Use ordinary `--json` for the complete contract.
Each array under `examples`, `next` or `query` contains arguments following `python -m tools`.
Pass them as individual arguments without shell interpolation. Examples use sample paths, identifiers and
values. Match them to the actual resource before running. Every writing example includes `--dry-run`.

### Follow a transition from discovery to verification

```powershell
& $py -m tools fsm transitions state.motfsm2.43 --limit 3 --compact
& $py -m tools schema fsm state-transition --source state.motfsm2.43 --node index:0 --state 0 --fields --field-path interpolationFrame --examples --compact
& $py -m tools fsm state-transition state.motfsm2.43 --node index:0 --state 0 --set interpolationFrame=10 -o candidate.motfsm2.43 --dry-run --compact
```

Use the `node` and `state` indices from a matching map's `owners` array. All-state owners have a separate
`all_state_owners` array. Compact results default to five maps and five items per reference list.
Continue maps with `--offset`, or request one `--map-id` with `--detail-offset` and `--detail-limit`.
`counts` and `next_detail_offset` describe the reference lists. Omit `--field-path` to see all fields.
Without a file the transition schema shows the full field set and uses the default MHRise enum registry.
With a file it respects the transition layout. The optional `--registry` also applies to the edit.

### Inspect actual fields one level at a time

```powershell
& $py -m tools schema rsz set --fields --source sample.user.2 --limit 5 --compact
& $py -m tools schema rsz set --fields --source sample.user.2 --instance 4 --compact
& $py -m tools schema uvar set --fields --source sample.uvar.3 --field-path variables/0/value --compact
& $py -m tools schema efx set --fields --source sample.efx.2818730 --field-path entries/0/attributes --limit 5 --compact
```

Field descriptions are available for selected commands. RSZ returns instance types first, then fields and
known enum values. Document adapters, EFX and RCOL geometry return a bounded view of the selected path.
Use a child path to drill down, or `--offset` for more siblings. Inspection can include read-only values.
Without `--source`, path patterns use `N` for a zero-based index.

### Action, Condition and Event fields

```powershell
& $py -m tools schema fsm action-edit --source state.motfsm2.43 --node index:0 --position 0 --fields --examples --compact
& $py -m tools schema fsm condition-edit --source state.motfsm2.43 --node index:0 --states 0,1 --fields --compact
& $py -m tools schema fsm event-edit --source state.motfsm2.43 --node index:0 --incoming --fields --compact
```

Choose nodes and positions from `fsm query` or `fsm dump`. Use `--class` to filter Actions or Events.
The field reader uses the same native object selectors as the writer. It reports the RSZ block and
instance, field storage, integer ranges, enum members and shared owners. Action identities are protected.
Object and userdata fields require compatible references within the same block. Edits to a shared
Action apply to all owners. Shared conditions and events require an explicit `--allow-shared`.
Resource-specific examples are omitted when several instances match, when the selected field is
read-only or when editing requires consent to change other owners. Use `--registry` for an explicit
type registry on the query, schema and scalar edit commands.

### EFX types and channels

```powershell
& $py -m tools efx types sample.efx.2818730 --find RotationOrder --compact
& $py -m tools efx types sample.efx.2818730 --attribute Transform3D --compact
& $py -m tools efx channels sample.efx.2818730 --path entries/0/attributes/2 --compact
& $py -m tools efx channels sample.efx.2818730 --path entries/0/attributes/2 --channel 1 --limit 5 --compact
```

`efx types` follows the file's resolved layout. Pass a field's `Classname` to `--struct` for nested structures.
`efx set` accepts native enum labels as JSON strings for enum fields. Managed counts and bit sets must
be changed through their structural operation. `efx channels` reports active channels, key counts or
formula lengths. Select a channel to see its key times, interpolation, tangents or expression text.
`--material` selects material slots. Keep the indices and shader headers required by the operation.
Inspect the payload requirements with `schema efx curve-set --fields` or `schema efx expression-set --fields`.

### Joint tracks and embedded CLIP 43

```powershell
& $py -m tools motion tracks sample.motlist.528 --motion 1 --compact
& $py -m tools motion tracks sample.motlist.528 --motion 1 --joint Root --channel translation --limit 5 --compact
& $py -m tools motion track-edit sample.motlist.528 --motion 1 --joint Root --channel translation --key-index 0 --value '{"value":[0,0,0]}' -o result.motlist.528 --dry-run
& $py -m tools schema clip key-edit --fields --source sample.motlist.528 --motion 1 --sequence 0 --property-index 0 --compact
& $py -m tools clip key-edit sample.motlist.528 --motion 1 --sequence 0 --property-index 0 --key-index 0 --value '{"rate":0.8}' -o result.motlist.528 --dry-run
```

Use the MotionID and either a joint name or an animation node index. `motion track-edit` supports
`set`, `insert`, `delete` and `replace` on existing MOT 495 channels. Frames are unsigned integers in
nondecreasing order. Equal frames retain their order. Values are XYZ for translation and scale,
and XYZW for rotation. Edited tracks use native full-precision keys. Supply an array of frame/value
records for replacement. The writer separates a shared motion payload before editing.

For embedded sequences choose `--scope motion` or `--scope override`. Use `clip sequence-edit` for
category, duration and track metadata, `node-edit` for names, `property-edit` for timing and flags,
`key-edit` for typed values and interpolation, and `speed-edit` for speed points. Use `--terminal`
to target a property's active last key. Curve edits require an existing curve of the same dimension.

### Wilds weapon joints

```powershell
& $py -m tools motion joint-graph blade.jntexprgraph.6 --mesh blade.mesh.2109148288 --json
& $py -m tools motion convert-weapon blade.motlist.992 --mesh blade.mesh.2109148288 --motion 1:101 -o out/blade.motlist.528 --dry-run --json
```

`joint-graph` reads single-layer JEXG v6 scalar graphs. It reports node order, pins, links and
local position coefficients in metres per unit of the upstream signal. Pass a Rise mesh or a
Wilds `.mesh.241111606` with its optional `--mesh-stream` to resolve joint hashes.
An unmatched hash retains a null joint. Wave phase and runtime input values remain external.
`convert-weapon` separately bakes selected local tracks for a rig with aligned joint axes.
Repeat `--motion` to select other slots. Use `--bone-map` for renamed joints.

### Synchronized Rise impact effects and sounds

Start with a MOTLIST 528 containing CLIP 43 point tracks. Inspect both the template and the target.
The following example uses the Great Sword landing provider and two contacts in motion 117.
Choose unused IDs in your own provider and audio banks.

```powershell
& $py -m tools clip cues plw_greatsword_100.motlist.528 --motion 102 --json
& $py -m tools clip cues plw_greatsword_100.motlist.528 --motion 117 --effect 0-0 --json
& $py -m tools clip add-cues plw_greatsword_100.motlist.528 --template-motion 102 --vfx-track 0 --sound-track 11 --cues hits.json -o out/plw_greatsword_100.motlist.528 --dry-run --json
```

Use a JSON array in `hits.json`. Track indices and occurrences start at zero. Each row adds
an effect, a trigger or both. Anchors count opening keys in frame and track order on the original
timeline. Paired range ends are ignored. A negative shift stops at frame zero. An explicit
`frame` replaces `anchor`, `occurrence` and `shift`. Specify an offset when the anchor lacks
an exact position. Use single-key templates without curves. Shared or overridden target slots
require separate preparation.

```json
[
  {"motion":117,"anchor":"0-0","occurrence":0,"shift":-2,"effect":"50-17811","offset":[-0.17,0,4.38],"scale":[1,1,1],"trigger":1712092501},
  {"motion":117,"anchor":"0-0","occurrence":1,"shift":-2,"effect":"50-17810","scale":[1,1,1],"trigger":1712092500}
]
```

Register each new element in the provider selected by the effect prefix. The example below
adds the first contact. Repeat with the resulting provider as input for the next element.
`--clear-groups` removes the cloned terrain selectors. Omit it to retain the group graph.
`--effect-resource` updates a single v0 link and the PFB resource table. Supply the actual
EFX separately. For repeatable builds, use a distinct `--guid` per element.

```powershell
& $py -m tools pfb element-add weapon.pfb.17 --donor landing.pfb.17 --clone 0 --new-id 17811 --clear-groups --color-enable --effect-resource vfx/custom/contact.efx -o out/weapon.pfb.17 --dry-run --json
```

For new audio, use a WEL 11 and matching split Wwise v140 banks. The template must route a
single Play action through a one-item, non-looping container under a mixer to embedded Vorbis
media. The original trigger and its sound remain available. Prepare Rise-compatible mono
48 kHz Vorbis WEM files. Their paths resolve relative to `sounds.json`.

```json
[
  {"trigger":1712092501,"event":3718926142,"action":721860356,"group":721860357,"sound":721860358,"source":721860359,"wem":"contact.wem"},
  {"trigger":1712092500,"event":3718926141,"action":721860352,"group":721860353,"sound":721860354,"source":721860355,"wem":"impact.wem"}
]
```

```powershell
& $py -m tools audio add-one-shots pl_wp_g_swd_com.wel.11 --bank pl_wp_g_swd_com.bnk.2.x64 --media pl_wp_g_swd_com_media.bnk.2.x64 --template-trigger 1710458914 --cues sounds.json -o out/audio --dry-run --json
```

Remove `--dry-run` to publish each verified edit. The audio command writes all three
original filenames into one directory. Place each under its original game-relative path.

### RCOL group ownership

```powershell
& $py -m tools rcol query source.rcol.20 --index 1 --userdata --compact
& $py -m tools rcol group-detach source.rcol.20 --index 1 --name Separate -o private.rcol.20
& $py -m tools schema rcol userdata-edit --fields --source private.rcol.20 --request-index 1 --shape 0 --compact
```

Request table indices, authoring IDs, field0 values, object slots and RSZ instances are separate identifiers.
Use the returned group index for `shape-copy`, `shape-move` and `shape-delete`. These operations update
the corresponding userdata slots for every request sharing that group. `userdata-edit` operates on a request
root, or on the selected request's shape root when `--shape` is supplied. Choose an RSZ operation with
`--operation` and give array positions with `--item` and `--from`.

`request-info` edits name, key name, status or group index. Reassignment requires the same number
of shapes. `request-move` and `request-delete` rebind object slots while retaining other authoring IDs.
Deletion unlinks roots and preserves instance records. `group-add` creates an empty group.
`group-edit` takes a JSON object with `name`, `layer_index` or `mask_bits`. Only unused groups can
be deleted and one must remain. `shape-add` starts with a sphere. Supply `--class` for new userdata
or `--mirror` for mirrored geometry on v25+. `shape-edit` accepts a native `type` name and fields
for that type. Use `table-edit` with `--table joints` or `--table ignore_tags` to edit indexed tables.

### UVAR expressions

Use `uvar get` with `--path variables/0/expression` to read the output node, nodes and connections.
An `embedded/N/` prefix selects a child block. Set the whole expression to a graph object to create or
replace it. Setting it to JSON `null` clears it. Structural operations address `nodes`, `relations`
and `nodes/N/parameters` below the expression. A node has a name and optional parameters with native
hash, type code and value. Connections use `src_node`, `src_port`, `dst_node` and `dst_port`.
Moving nodes remaps links and `output_node_id`. Deleting a node removes its incident links. Select
another output before deleting the current output node. Inspect type codes with `schema uvar set --fields`.

### Full inventory

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m tools capabilities --json
& $py -m tools capabilities --format mdf2 --json
& $py -m tools schema rsz import --json
& $py -m tools schema uvar --json
```

`capabilities` lists registered command domains and summarizes the supported operations for each format.
A handler with a CLI entry may expose only a subset of its features. Version and layout restrictions still apply.
FOL exposes metadata only. MOV playback remains external. Use `validate` on a supported document
to check native serialization before editing. `identical` reports byte equality separately.
`schema` accepts an optional domain and command. Its argument records come from the live command parser.

Document commands use `query`, `get --path`, `diff --other`, `validate` and `set --path --value`.
Paths use zero-based indices and JSON Pointer escapes. Values use JSON, including quotes around strings.
For structural commands, pass the array path, `--from` for a source index and `--index` for an insertion,
move or deletion position. Insertion defaults to append. Use `schema` to check which operations are supported.

```powershell
& $py -m tools uvar get sample.uvar.3 --path embedded/0/variables/0/value --json
& $py -m tools uvar copy sample.uvar.3 --path variables --from 0 --name Radius2 -o copy.uvar.3 --dry-run
& $py -m tools mdf set asset.mdf2.23 --path materials/0/parameters/0/value/0 --value 0.75 -o out.mdf2.23
& $py -m tools timeline get curve.clip.43 --path properties/0/keys --json
& $py -m tools fsm transitions state.motfsm2.43 --node root --json
& $py -m tools rcol shape-edit source.rcol.20 --group 0 --shape 0 --value '{"radius":0.2}' -o out.rcol.20 --dry-run --json
```

UVAR copies get a new GUID. Insertions accept a JSON object containing `name`, a native `type` such as
`Single`, and `value`, with optional `flags` and `guid`. Existing expressions are retained. MSG versions that
order entries by name reject arbitrary moves. RCOL shape edits affect every request using that group.
The result lists those request indices. `fsm transitions` lists both map owners and the maps sharing a data record.

### Standalone timelines

`timeline query` returns lookup tables. Use owning arrays for structural edits. Select
`tracks/N/clips` for ClipInfo ownership from v40 onward. Untracked legacy files keep `roots`,
tracked files before v85 use `tracks/N/nodes`, and v85+ uses `clip_infos/N/roots`. Other
owners include `nodes/N/children`, `nodes/N/properties` and `properties/N/children`.
Deleting a node or property removes its subgraph everywhere. Changing a property to a container
can discard keys. Review `--dry-run` changes and `timeline diff` before adoption.

Use `properties/N/keys` and `properties/N/speed_points` for chronological edits. Legacy
`last_keys` supports slot zero through v43. From v53, `extra_keys` insertion takes a native
slot in 0–3. The `user_data_assets` table starts at v62. See `schema timeline insert --fields`.

```powershell
& $py -m tools timeline insert data.clip.43 --path nodes/0/properties --value '{"name":"Alpha","type":"F32"}' -o out.clip.43 --dry-run --compact
& $py -m tools timeline set data.clip.43 --path properties/0/keys/0/value --value 0.5 -o out.clip.43 --dry-run --compact
```

### GUI layouts, localization and fonts

`gui` reads 270020 and provides a headless adapter for 430033 with embedded CLIP 43.
The latter preserves object flags, ordering, property hashes and unchanged animation bytes.
Nonempty parameter extensions, extra state references and unknown special payloads are rejected.
Object ownership stays fixed. Rename via `objects/N/name`. Edit `properties` and
`animation_defaults` under an object, texture entries, nine-slice cells and borders under `special`,
`imports`, `assets`, `bindings` and `animations`. Transitions use an animation index or null.
Inspect `animations/N/tracks` for leaf tracks before editing a key. State names with ambiguous
layer ownership cannot be changed. Rendering and external dependencies need separate checks.

```powershell
& $py -m tools schema gui set --source ui.gui.430033 --field-path objects/0/properties/0 --fields --compact
& $py -m tools gui set ui.gui.430033 --path animations/0/loop --value true -o out.gui.430033 --dry-run --compact
& $py -m tools gui insert ui.gui.430033 --path animations/0/tracks/1/keys --value '{"frame":12,"value":0.5}' -o out.gui.430033 --dry-run --compact
& $py -m tools gcf get ui.gcf.26 --path language_fonts --compact
& $py -m tools ift atlas icons.ift.1 --uvs atlas.uvs.7 --name Icon --compact
& $py -m tools oft glyphs font.oft.1 --text 'AV' --compact
& $py -m tools msg insert labels.msg.539100710 --path user_params --value '{"name":"Count","type":0,"default":1}' -o out.msg.539100710 --dry-run --compact
```

GCF 15 and 26 support `font_slots/N/asset_paths/N`, `font_slots/N/adjust_scale/N`, message paths
and localized assets. The delayed loading flag belongs to 15. Layout 26 adds per-language font tables,
16 slots per language, `color_path`, `style_path` and three unnamed `root_values`. Unknown extensions
are rejected. `ift copy` requires a unique `--name`. Omit `--name` from `ift atlas` to check every binding.
`oft glyphs` reports glyph IDs, coverage, metrics and horizontal pair kerning in native units.
A font with a missing vertical metrics table can be inspected horizontally with a warning.
Font replacement requires a valid SFNT. `msg` operations on `languages` and `user_params` update
the matching column in every entry. Copy with a new `--code` or `--name`.
UVS structural operations accept `textures`, `sequences`, `sequences/N/patterns` and
`sequences/N/patterns/N/cutout_uvs`. Texture references follow reordering. Removing a texture sets
its references to -1. Check external IFT and EFX references separately.

### Native MESH buffers

```powershell
& $py -m tools mesh geometry model.mesh.2109148288 --lod 0 --group 0 --submesh 0 --field position --limit 3 --compact
& $py -m tools mesh edit model.mesh.2109148288 --field uv0 --start 0 --value '[[0.5,0.25]]' -o out.mesh.2109148288 --dry-run --compact
& $py -m tools mesh edit-pair model.mesh.241111606 --stream streaming/model.mesh.241111606 --lod 1 --field position --data points.json -o out/model.mesh.241111606 --output-stream out/streaming/model.mesh.241111606 --dry-run --compact
```

Use the actual `.mesh.<version>` suffix. `geometry` reports available fields. `--start` is local
to the selected buffer range. Supply an array inline or in a JSON file. Existing vertex and index
counts stay fixed. Supported channels include position, normal, tangent, UVs, color, packed skin,
indices and material. Shared buffer ranges affect every owner. Edited positions expand the overall
bounds when needed. `edit-pair` checks both outputs before publishing. MPLY is inspection-only.
Static VFX conversion uses `efx convert-sunbreak`.

### Material tables and shader programs

Use `mdf insert`, `copy`, `move` and `delete` on `materials` or the selected material's
`parameters`, `textures`, `gpu_buffers` or `shader_lod_redirects`. GPU buffers require MDF2 v19+
and shader LOD redirects require v31+. Parameter values have one to four numeric components.
`mdf copy --path materials --from 0 --donor other.mdf2.23 --name Copy` accepts the same native layout.
For different layouts, `mdf adapt` keeps a target material's shader, layout and binding names.
It copies values by name and checks component counts. Use `--map` for explicit donor-to-target aliases.
Unmapped donor fields fail unless `--allow-unmapped` is requested. Reports include omissions and target defaults.

```powershell
& $py -m tools mdf adapt target.mdf2.23 --donor source.mdf2.13 --from 0 --to 0 --map '{"parameters":{"Tint":"Color"}}' -o candidate.mdf2.23 --dry-run --json
& $py -m tools mmtr query target.mmtr.220427553 --record 0 --compact
& $py -m tools mmtr compare target.mmtr.220427553 --record 0 --slot 1 --donor other.mmtr.220427553 --from 1 --compact
```

MMTR uses physical program records and slots for the 264-byte SDF table with DXBC containers.
`mmtr replace --experimental` requires matching shader models and reflected interfaces. Aliases of
that slot within the selected record change together. All other records keep their original shader
payloads. Reflection checks do not guarantee runtime rendering or cross-game shader compatibility.

### BNK objects and settings

```powershell
& $py -m tools bnk query sample.bnk --compact
& $py -m tools bnk hirc sample.bnk --id 30 --compact
& $py -m tools bnk hirc sample.bnk --id 30 --targets-at 5 --compact
& $py -m tools bnk hirc-edit sample.bnk --id 30 --operation actions --value '[22,23]' -o edited.bnk --dry-run --json
```

Use a unique ShortID or a settings `--chunk`. Query decoded field paths before applying a JSON map of
field updates. `--targets-at` takes an offset returned in the reference list. The `reference` operation
accepts an offset and target ID. `actions` and `children` accept ordered ID arrays, `copy` and `rename`
take a new ShortID, and `delete` rejects outstanding local references. `properties` uses native bit
records. `create` requires v140 and a complete native type and field map. The writer checks the HIRC
payloads, settings and media index after reopening. External bank dependencies still require runtime checks.

`motion validate` and `motion diff` cover parsed slot metadata. The corresponding `clip` commands include
embedded CLIP trees. Select one or more slots with repeated `--motion`. `timeline` uses the standalone
CLIP reader and its key value text format. `efx diff` compares the structured inspection view.
`efx validate` calls the native RE Engine serializer. Validation reports apply to the specified fields
and binary layout. Rendering and playback still require the target runtime.

## RSZ graphs

```powershell
& $py -m tools rsz schema source.user.2 --instance 4 --json
& $py -m tools rsz get source.user.2 --instance 4 --path Items/0 --json
& $py -m tools rsz copy source.user.2 --instance 4 --path Items --from 0 -o copy.user.2
& $py -m tools rsz import source.user.2 --instance 4 --path Items --donor other.user.2 --from-instance 2 -o imported.user.2
& $py -m tools rsz dependencies source.user.2 --root unpacked --recursive --json
& $py -m tools rsz types --find Color --limit 5 --compact
& $py -m tools rsz graph source.user.2 --instance 4 --direction in --compact
& $py -m tools rsz targets source.user.2 --instance 4 --path Items --donor other.user.2 --compact
```

Use `rsz set` for typed values and `rsz link` for an existing reference. `insert` can add a compatible
reference to an array. `copy` deep-copies an owned graph, `new --class` creates a typed object and
`import` copies from a donor using the same registry. Newly inserted objects can renumber existing
instances. Read the returned owner and inserted IDs before addressing another object.
`delete` removes an array element and leaves unreferenced instances in the table.
`types` searches the selected registry, including parent types via `--base` and full definitions via `--class`.
`graph` lists reference edges, nested member paths and object-table slots. `targets` uses assignability
to find compatible instances in the source or possible import roots in a donor.
`dependencies` reports object references and resource paths. With `--root` it distinguishes missing,
unique and ambiguous loose files. Recursive traversal follows unique PFB, SCN and USER matches.

## Archives and multi-file plans

```powershell
& $py -m tools pak query data.pak --list files.list --filter sample --limit 20 --json
& $py -m tools pak extract data.pak --path natives/stm/data/sample.user.2 -o unpacked
& $py -m tools pak pack unpacked -o candidate.pak --dry-run --json
& $py -m tools plan job.json -o candidates --dry-run --json
```

PAK queries show hashes when no name list or exact paths are provided. Repeat `--path` for multiple
entries. Extraction stages the selected payloads in memory. Packing uses the installed REE.Packer
without an update check and compares each decoded archive entry with its source file.

For Wwise AKPK packages, `pck query` lists records and availability. Filter by `--table` and
`--language`. Use `pck extract sample.pck --table sounds --language 0 --id 123 -o sample.wem` for a
unique locally stored entry. External and incomplete entries cannot be extracted.
`audio prepare` and `audio prepare-music` support `--dry-run` with temporary job staging.

A plan is a nonempty JSON array. Each job has one source, a unique output relative to the destination
directory and a nonempty array of steps. Each step names a domain, a single-file editing command
and its argument strings. Use relative input paths from the plan directory for source files and
path-typed options such as `--donor`. Omit step-level source, output and dry-run arguments.

```json
[
  {"source":"sample.uvar.3","output":"data/sample.uvar.3","steps":[
    ["uvar","set","--path","variables/0/value","--value","1.25"]
  ]},
  {"source":"sample.motbank.3","output":"motion/sample.motbank.3","steps":[
    ["motbank","copy","--path","items","--from","0"],
    ["motbank","set","--path","items/1/bank_id","--value","7"]
  ]}
]
```

The second job assumes an input bank with one item. All candidates are built before publication.
Each file replacement is atomic and the publisher restores previous files on a replacement error.
A crash can interrupt a multi-file publication. Keep the original inputs separate.

## Agent contract

- Pass `--json` for one JSON document on stdout. Loader diagnostics and verification logs go to stderr.
- Query results carry typed field values and native identifiers; normal numbers remain JSON numbers.
- Editing commands take `SOURCE -o OUTPUT_FILE`. Every input is protected from overwrite, including import donors and registries.
- Edits return verified bytes to one common publisher. The candidate is replaced atomically after verification succeeds.
- `--dry-run` performs the complete edit and verification without publishing. It also works for batches.
- Single-file edit results include source/output paths, byte sizes, SHA-256 hashes, `changed`, and operation-specific `details`.
- Success exits 0; input or verification errors exit 2 and contain `status: "error"` in JSON mode.
- Run without Python `-O`: structural verification uses assertions.

No command deploys a candidate to a game automatically. Read-back verification and game behavior are separate checks.

### Native motion and audio builds

```powershell
.\.venv315\Scripts\python.exe -m tools motion build batch_plan.json --report out\motion-report.json --dry-run --json
.\.venv315\Scripts\python.exe -m tools audio build jobs.json -o out\audio --dry-run --json
```

`motion build` takes the [schema 1 native motion plan](mhr_motion_writer.md).
Each document/bank names its own output file; `--report` is optional. This differs
from the argument-array `motion batch`, which chains commands against one file.

`audio build` takes `{"schema":"reasy.playback-batch/1","jobs":[...]}`. Prepare
jobs with `audio prepare` or `audio prepare-music`, which write `jobs.json` and the
extracted graphs into `-o OUTPUT_DIR` and attempt a first build; then resolve the reported media, object and external bindings. A build with unresolved
bindings returns exit 2 and keeps the full `unbound` report; no banks are published.
Without `--dry-run`, that report is saved as `build-report.json` even if unbound.

Both builds interpret paths inside their plans relative to the working directory.
They verify all resources before publication and protect input files. Each output replacement is atomic; a later
replacement failure restores previously replaced outputs. This is not a transaction
across a process or machine crash. `--dry-run` writes neither candidates nor reports.

### EFX structural editing

EFX paths use **zero-based list positions**, not native entry IDs. Attribute fields
are addressed as `entries/0/attributes/1/fields/LocalPosition`; append `/1` for one
vector component. Actions, bones, groups and embedded `PlayEmitter` files use the
same path vocabulary. Numeric file versions are taken from the source filename.
Known resource tags select their registered layout directly. Unknown tags (or
missing suffixes where the container can be identified) are tested against the
implemented layouts with structural validation. A failed or ambiguous match is
an error; it is never replaced with the numerically closest version. Readers
retain the declared tag separately from the chosen layout, including on save.

```powershell
.\.venv315\Scripts\python.exe -m tools efx copy effect.efx.2818730 --from entries/1 --path entries --name FlameCopy -o candidate.efx.2818730 --dry-run --json
.\.venv315\Scripts\python.exe -m tools efx set effect.efx.2818730 --path entries/1/attributes/2/fields/LocalPosition --value '[0, 1, 2]' -o candidate.efx.2818730 --json
.\.venv315\Scripts\python.exe -m tools efx apply effect.efx.2818730 --plan edits.json -o candidate.efx.2818730 --json
```

`apply` accepts an array of operation objects and publishes only after every edit
succeeds. `insert` targets a collection; `delete` and `move` target an element.
Attribute insertion takes `{"type": "Transform3D", "fields": {...}}` with explicit
field values. Missing game defaults are not guessed. `new SOURCE -o OUTPUT` creates
an empty EFX using SOURCE's version, optionally with `--dimension 0` for 2D.

```json
[
  {"op": "copy", "source": "entries/1", "path": "entries", "name": "FlameCopy"},
  {"op": "insert", "path": "groups", "value": {"name": "Flames", "indices": [1]}},
  {"op": "move", "path": "entries/1", "index": 0}
]
```

Entry moves update group membership; action moves update particle action
references. Referenced actions and bones must be retargeted before deletion.
Attribute IDs are allocated on copy, and attribute insertion retains type order.
Variable-length arrays keep their per-element binary metadata during edits.
The GUI exposes these operations plus undo/redo through the EFX toolbar and
context menu. `Copy to…` copies an attribute to another entry in the same scope.

`import --donor FILE --from PATH --path COLLECTION` copies across files/scopes with
reachable actions, bones, expression/field parameters and group membership.
Conflicting parameter names are renamed and hashes updated; `--conflicts error`
rejects collisions instead. Incompatible UVAR bindings are rejected. Donor files
are input protected. `preset-export --from PATH` writes a portable native snapshot;
`preset-import --donor PRESET --path COLLECTION` restores its selected node and
dependencies. The GUI exposes the same format through Import, Copy/Paste and Save preset.

`replace --path RECORD --value JSON` rebuilds a structure, including behavior
variants and embedded EFX. `parameter-value` edits logical expression parameters
(Float, packed RGBA Color, three-component Range, Float2). `material-value` edits
an MDF property's four floats or texture slot. Texture table moves remap slots;
path edits update native UTF-16 lengths. Referenced slots cannot be deleted.
`dimension`, `header_flags` (raw header word 11), entry `index` and attribute
`unique_id` are also addressable. Derived counts/hashes are managed by the writer.

`curve-set` / `curve-delete` take an attribute `--path` and zero-based `--channel`.
A set value contains `value_type` (Float=5, raw Int=3) and ordered `keys` with
`time`, `value`, and the native `interpolation` code. Code 5 also requires
`tangents: {out_x,out_y,in_x,in_y}`. Channel edits update bit sets, packed frame
tables, tangent tables, durations and byte sizes together. Interpolation codes
whose behavior is unresolved retain their native numeric names. The key graph
connects control points; it does not claim to reproduce native interpolation.

`expression-set` compiles a `formula` into native postfix tokens or accepts explicit
`parameters` / `components`. Formulas support `+ - * / % **`, unary signs and the
native functions (`sin`, `cos`, `lerp`, `clamp`, `smoothstep`, `remap`, etc.). A bare
name or `p("name")` resolves a global parameter; `ext("TIMER")` declares an external
parameter; `const("name", 1.0)` declares a constant. Explicit unsigned hashes are
also accepted. `a | b` preserves the native two-root representation, whose runtime
selection semantics are unresolved. Expressions are parsed, never evaluated as Python.

Example `apply` plan (replace the attribute positions with those from `query`):

```json
[
  {"op":"curve-set","path":"entries/1/attributes/3","channel":0,
   "value":{"value_type":5,"keys":[
     {"time":0,"value":0,"interpolation":2},
     {"time":30,"value":1,"interpolation":2}]}},
  {"op":"expression-set","path":"entries/1/attributes/4","channel":0,
   "value":{"formula":"sin(ext(\"TIMER\")) * 0.5 + 0.5"}}
]
```

Material curves use slot positions and a `material` metadata object. Material
expressions use `--material` and explicit `unkn1`, `unkn2`, `mdfPropertyHash`, and
`propertyComponentIndex` in their value. Adding/deleting material channels requires
the complete `--indices` JSON table; this table's shader-specific meaning is not guessed.
Material curve flag words can be supplied with `--bits`.
Attributes with a separate `materialExpressionCount` / `materialPropertyCount`
also require explicit `--headers` values when adding/deleting material expressions.

The GUI's **Parameters** opens typed attribute forms; **Curves** and **Expressions**
edit channels and stage one undoable transaction. **Preview** supports local/loaded-PAK
UVS textures, sequence playback, a fixed random seed, timeline seeking and basic
point/box/sphere/cylinder particle approximation. Native shaders, mesh/trail rendering,
collision, sub-effect simulation, curves, expressions and bone attachment are outside
this preview renderer. Existing data for those features remains editable. A stable
serialization or editor preview does not certify an arbitrary effect's game behavior.

### Ascendance to Sunbreak effect conversion

`efx convert-sunbreak` converts one asset per command. Use the exact version
suffixes below. Keep the resource paths referenced by the effect when placing
converted files under `natives/STM`.

| Input | Output | Requirements |
| --- | --- | --- |
| `.efx.5571972`, `.efx.6227468` | `.efx.2818730` | Supply native Rise effects with matching primitives and shaders using repeated `--template` options. |
| `.tex.241106027` | `.tex.28` | A resident single-image 2D texture with all mip levels. |
| `.uvs.8` | `.uvs.7` | Valid texture indices and UV frames. Texture links are preserved. |
| `.uvar.3` | `.uvar.3` | The external variable table must round-trip byte for byte. |
| `.mesh.241111606` | `.mesh.2109148288` | One compatible native Rise MESH template. Extracts one static LOD with one material, UV0 and 16-bit indices. Supply the streaming companion for streamed geometry. |

```powershell
.\.venv\Scripts\python.exe -m tools efx convert-sunbreak beta/flare.efx.6227468 --template rise/sparks.efx.2818730 --template rise/ribbons.efx.2818730 -o output/flare.efx.2818730 --dry-run --json
.\.venv\Scripts\python.exe -m tools efx convert-sunbreak beta/flare.tex.241106027 -o output/flare.tex.28 --json
.\.venv\Scripts\python.exe -m tools efx convert-sunbreak beta/flare.uvs.8 -o output/flare.uvs.7 --json
.\.venv\Scripts\python.exe -m tools efx convert-sunbreak beta/ring.mesh.241111606 --template rise/static.mesh.2109148288 -o output/ring.mesh.2109148288 --json
```

Conversion stops by default if a feature requires a substitution or omission.
For a preview, add `--allow-approximations --dry-run --json` and review
`details.issues` for omitted layers, native defaults and shader substitutions.
Remove `--dry-run` to write the candidate. The optional `--rotate-y-180` applies
the hit direction correction to Transform3D and EmitterShape3D. External assets,
material authoring and gameplay bindings require separate work.

Use `--delay-expressions` to translate fixed rotation and size start delays into
particle-age multipliers on active additive channels. Variable delays and existing
overlapping animation clips or expressions require manual handling. They stop strict
conversion or appear in the issues list with `--allow-approximations`.

For `PtBehavior`, supply a native effect containing the same script. The
converter matches property names and value layouts. Pass
`--behavior-registry resources/data/dumps/rszmhrise.json` to allow additional
scalar fields declared by the target class when a compatible native layout
exists. Missing scripts, unsupported fields and bound variables require
`--allow-approximations` and appear in `details.issues`.

The converter reads the beta division count, texture repeat, length or stretch
range and direction from ribbon records. RGB channel timings retain separate
appear, keep and vanish ranges. A native GPU follow template can keep the GPU
particle and segment counts.

Template order has no priority. The converter matches the primitive, split RGB
and distortion roles, then prefers a matching shader CRC and the closest native
feature set. Provide templates with the same inputs as the source, especially
for distortion, texture units and color grading. With approximations enabled,
a compatible single-color shader can retain a billboard, ribbon, polygon or
trail when the split RGB shader is unavailable. Check the selected shader,
tint and original channel settings in `details.issues`. Excluded emitters keep
their original attributes and group names in the report. A successful audit
does not imply visual parity.

### Static mesh emitters

For a standalone MESH use `--mesh-stream` with the matching file under
`streaming/`. The default `--lod-index 0` selects the highest detail.
If the source omits vertex colors, the converter adds opaque white to the
Rise vertex stream. The source positions, normals, tangents, UVs and triangle
indices are kept. A missing stream or invalid LOD fails conversion.

```powershell
& $py -m tools efx convert-sunbreak beta/model.mesh.241111606 --mesh-stream beta/streaming/model.mesh.241111606 --template rise/model.mesh.2109148288 -o output/model.mesh.2109148288 --json
```

For a static `TypeMesh` layer use `--mesh-plan` on the **EFX** conversion.
The plan binds each source MDF2 to an explicit Rise material. Supply at least
one `--template` EFX containing a native TypeMesh with that material path
and matching constant buffer size. Supply other renderer templates as usual.
Use extracted resource directories containing the referenced versioned files.
Both roots are relative to the plan file unless absolute. Other paths in
the plan are game resource names without version numbers.

```json
{
  "source_root": "beta/natives/STM",
  "rise_root": "rise/natives/STM",
  "mesh_template": "vfx/models/reference.mesh",
  "materials": {
    "Art/VFX/Mesh/Example/surface.mdf2": {
      "template": "vfx/shader/reference.mdf2",
      "parameters": {"OpacityPower": "AlphaPow"},
      "textures": {"BaseDielectricMap": "BaseMap"}
    }
  }
}
```

```powershell
& $py -m tools efx convert-sunbreak beta/natives/STM/Art/VFX/Example.efx.6227468 --template rise/reference.efx.2818730 --mesh-plan bindings.json --vfx-root vfx/custom --allow-approximations --dry-run -o output/effect.zip --json
```

Omit the optional `parameters` and `textures` maps for exact name matching.
Use a null destination to leave a slot at its Rise default. Numeric parameters
must have the same component count. The converter matches EFX overrides by
property hash and rewrites indices to match the new material and override array.
Supported scalar material curves keep their expression data. Check
`details.issues` for unmapped slots, overrides and animation channels.

Remove `--dry-run` to write a ZIP under the `natives/STM` layout. It includes
the converted EFX, static meshes, MDF2 files and converted render dependencies.
Rise master materials and stock textures remain native references. A bundle
does not include external gameplay bindings or other EFX files.

**Experimental VFX may not work in game.** Add `--experimental-vfx` with
`--allow-approximations --mesh-plan` and a matching native `TypeGpuMesh`
or `TypeMeshClip` template. Use `--json` for diagnostics.
An explicit scalar target can use `{"name":"Packed","component":1}` in
`parameters`. For a billboard, use `{"billboard_texture":"BaseMap"}` or
`{"billboard_texture":null}` to keep its UV sequence. GPU trails and skinned
meshes remain unsupported.

### Importing effect provider elements

Use `rsz effects` with the matching OBT registry to locate the donor element's
physical `instance`. Standard and Expert containers can reuse the same ID.
The target must have a single Rise standard provider. Each import adds one
element with a fresh identity. The importer translates group metadata, group
names, external parameters and LOD children into the Rise registry. Review
`details.unmapped` for source-only values, including Expert selectors. Use
`details.attachment` to compare the joint, child ID and parent degree.

```powershell
$obt = 'resources/data/dumps/rszmhwilds_obt.json'
& $py -m tools rsz effects beta/provider.pfb.18 --registry $obt --json
& $py -m tools pfb elements rise/provider.pfb.17 --json
& $py -m tools pfb import-wilds rise/provider.pfb.17 --donor beta/provider.pfb.18 --donor-registry $obt --instance $sourceInstance --new-id $unusedId --vfx-root vfx/custom --allow-approximations --dry-run -o output/provider.pfb.17 --json
```

Set `$sourceInstance` to the donor instance you selected and `$unusedId` to
an ID available in the target provider. Override `--joint`, `--child` and
`--parent-degree` independently of offset, rotation, scale and timing.
Omit them to retain the original values. For joints inside an EFX, pass
`--bone-map '{"SourceJoint":"TargetJoint","ExtraJoint":null}'` to `efx convert-sunbreak`.
A null target detaches that binding. Names are case-sensitive.

Use the same `--vfx-root` on PFB, EFX and UVS conversions to remap
`Art/VFX/...` links to a relative directory under `natives/STM`.
`details.links` lists the remapped paths. Place converted files at those
paths with the appropriate version suffix. The converter leaves the linked
files themselves untouched. The UVAR pass preserves authored variables
and does not supply gameplay events that drive them at runtime.

### Auditing a converted effect

```powershell
.\.venv\Scripts\python.exe -m tools efx audit-sunbreak output/flare.efx.2818730 --json
.\.venv\Scripts\python.exe -m tools efx audit-sunbreak output/flare.efx.2818730 --game-dir $RiseDir --json
```

The audit checks attribute byte lengths against independent layout rules,
round-trip stability, internal references and RibbonFollow spawn capacity.
Unknown boundaries fail the audit. Set `$RiseDir` to the Rise installation
directory to check linked UV frames, textures, UVAR tables, mesh allocations and MDF
bindings. Loose files take precedence over PAK entries. This checks the assets
available under that directory. Verify appearance and timing in game.

### EFX sequence asset bundles (Rise/Sunbreak)

`sequence` generates TEX 28, UVS 7 and EFX 2818730 from an existing donor emitter
that has `UVSequence`. It retains the donor document and its shader/behavior setup,
and changes the selected emitter's UVS reference and playback range/speed.

```powershell
.\.venv315\Scripts\python.exe -m tools efx sequence donor.efx.2818730 --entry entries/1 --frames frame_00.png frame_01.png frame_02.png --resource vfx/custom/fire --fps 30 --padding 4 --compression bc7 -o output/fire_bundle --dry-run --json
.\.venv315\Scripts\python.exe -m tools efx sequence donor.efx.2818730 --entry entries/1 --atlas atlas.png --rectangles '[[0,0,128,128],[128,0,128,128]]' --resource vfx/custom/fire -o output/fire_bundle --json
```

PNG arguments and rectangle lists preserve their supplied order. GUI **Sequence**
natural-sorts selected PNG names and supports explicit reordering, removal and atlas
grid slicing. Frames share a centered canvas. Power-of-two atlas cells retain transparent
padding; alpha-weighted mipmaps are filtered in linear light for sRGB inputs and stop
before crossing cell boundaries. BC7 uses `ispc_texcomp`; `--compression rgba8` is
lossless. `--linear` declares linear input; `--no-mipmaps` disables mip generation.
Playback uses the Rise authoring convention `PlaySpeed = fps / 60` and selects the
single generated sequence; runtime playback remains subject to the donor's flags.

Output must be a **new directory**. All native outputs are verified before publication.
`manifest.json` records generated resources and external references.
`--dependency-root UNPACKED_ROOT` copies resolvable dependencies, recursively following
EFX and UVS references. The GUI can resolve these from its current resource context.
Missing resources are recorded as `unresolved_dependencies`; opaque shader/material
containers are copied unchanged and their internal dependencies are not crawled.

**Linked UVS** edits an existing UVS with EFX references loaded. CLI equivalent:

```powershell
.\.venv315\Scripts\python.exe -m tools efx uvs-edit donor.efx.2818730 --uvs original.uvs.7 --resource vfx/original.uvs --effect-resource vfx/custom/effect --plan uvs_edits.json -o output/linked_bundle --json
```

Plans use `sequence-`, `frame-`, or `texture-` plus `insert/set/copy/delete/move`.
`index` is the selected position, `to` is a copy/move destination, and frame operations
also specify `sequence`. Insert/set take `value` objects (UV rectangles, texture paths,
or `patterns` for a sequence). An `efx` operation wraps a normal EFX operation under
`operation` for explicit retargeting. Sequence/frame selections are remapped as
half-open ranges (equal endpoints retain a fixed selection). Deleting referenced slots
or splitting a random range into non-contiguous positions is rejected. Linked edits
save EFX and UVS together, with optional dependency copying.

For corpus verification, `scripts/dev/audit_efx.py --exercise-edits` clones/removes an emitter
and undoes back to the original bytes. `--exercise-construction` reconstructs an example
of every encountered attribute type and validates curve/expression structures;
`--exercise-imports` imports representative native entries with their dependencies.

### RSZ field metadata

`rsz query/scan`, `pfb elements`, and `rcol query` retain numeric `value`, storage
`type`, and `reference`, and include `native_type`. Enum fields also report
`enum_name`, all matching aliases in `enum_names`, `enum_value`, and `enum_matched`.
Unknown values retain their raw number with a null name and `enum_matched: false`;
combined bit flags are not guessed. As in the client, signed/unsigned 32-bit enum
matches are recognized without changing the stored `value`.

The top-level `enums` map contains the used types' member definitions, selected
from the document registry rather than the GUI's active game. Arrays and embedded
structs expose recursive `items` records and `count` alongside their raw values.
FSM queries/dumps expose the same metadata in each instance's `field_details`,
while retaining the existing `fields`, `field_types`, and `native_types` maps.

## Examples

### Bake animation ranges

```powershell
.\.venv315\Scripts\python.exe -m tools motion bake path\to\plw_LongSword_100.motlist.528 --target 620 --replace --segment 101 10 40 2 --segment 102 20 80 0.5 -o out\baked.motlist.528 --json
```

Each repeatable `--segment MOTION START END SPEED` selects an inclusive frame range
from the input MOTLIST (`END` can be `end` for the source's final frame).
`2` means twice the playback speed; `0.5` means half speed.
One segment performs a crop; multiple segments are baked in argument order. Omit
`--replace` to create an unused target MotionID, optionally with `--name`.
An existing target may also be a source. `--dry-run` verifies without writing.

The output uses **60 FPS** and integer key frames. Source sampling advances at the
requested speed; if the end falls between output frames, the endpoint is sampled
on the next integer frame. Only that final interval is shortened in source time.
In this example A occupies frames 0–15 and B occupies 16–136. Continuous ranges
of the same motion and Root policy share their boundary key; speed changes add no
duplicate frame. A single-frame range contributes one pose.

`--root-transform relative` (CLI default) normalizes each cut's initial Root
translation, rotation and scale, then continues from the preceding cut's final
transform. The row-vector rule is `current × inverse(start) × previous_end`.
`identity` clears the Root transform throughout (T=0, R=identity, S=1); `authored`
keeps the original transforms. `--segment-root-transform` supplies one policy per
segment, in the same order, overriding the global setting. A speed change within
the same continuous clip/policy retains its original normalization reference.

`--segment-root-translation-scale 1 0.3 1` scales only the second segment's Root
displacement to 30%. Supply one nonnegative multiplier per segment (default 1).
Rotation and scale are unchanged. The next segment continues from the resulting
position; returning to 1 restores the original displacement increments without
snapping back to the unscaled trajectory. The editor exposes this as **Root travel ×**.

`--waist-rotation align` (default) aligns each cut's starting `Waist_00` rotation to
the first cut's starting rotation, preserving its subsequent relative rotation.
Use `authored` to disable alignment. Waist translation and scale are unchanged.
`--blend-frames 3` (default) uses three existing frames before and three after each
cut. The outer poses anchor a smoothstep interpolation of translation/scale and a
shortest-path quaternion SLERP of rotation. No frames are inserted or removed.
Root retains its segment policy; Waist_00 blends **rotation only**. IK goals are
rebuilt from the final pose. `--blend-frames 0` disables blending. Continuous speed
changes do not create blend windows. Overlapping windows require a smaller count.

Sources and target must share a skeleton/rest pose. Channels are combined by bone
hash; a channel absent in one segment uses its known rest value. Missing external
bone defaults and differing per-bone weights are rejected. Shared target payloads
are detached before editing. Output is nonlooping, with playback range 0–end.

Only animation channels and duration are baked. Existing target CLIP events,
overrides, and slot metadata stay unchanged; a new slot inherits the first source's
events. Donor events, weapon attachment timing, FSM and RCOL timing are not merged
or retimed. Use the CLIP/FSM/RCOL commands separately when needed.

In the Rise editor, select the target slot and choose **Bake segments…**. Select
source animations, start/end frames, speed and Root transform policy in row order;
choose waist alignment and blend frames per side. Accepting updates the preview and marks the document modified for normal
Save. Duplicate the target first if a new slot is desired.

### Bake Wilds ranges directly into Rise

Pass a 992/1296 `--donor` to `motion bake` to retarget selected source frames directly
into one 528 slot. No intermediate imported animation slots are created. It uses
the same hunter rig, weapon-family carriers, IK goal baking and native payload
verification as `motion import-wilds`. `--game-dir` and `--hold-template` select
the same resources as that command.

This example appends Gunlance 620: 295 frames 38–67 at 1.6× with Root cleared, then
296 frames 30–80 at 1.6× and 80–end at 1×, preserving relative Root transforms,
aligning waist rotations and blending three frames on each side of the cut.
Run it from the REasy project directory; the inputs are the local corpus under `tests/TESTFILE`:

```powershell
$py = '.\.venv315\Scripts\python.exe'
$target = 'tests/TESTFILE/natives/STM/player/mot/plw_GunLance_100.motlist.528'
& $py -m tools motion bake $target `
  --donor 'tests/TESTFILE/Weapon/gunlance/wp07_00/wp07_00.motlist.992' `
  --hold-template $target --target 620 `
  --segment 295 38 67 1.6 --segment 296 30 80 1.6 --segment 296 80 end 1 `
  --segment-root-transform identity relative relative --waist-rotation align --blend-frames 3 `
  -o 'out/plw_GunLance_100.motlist.528' --json
```

The output ranges are 0–19, 20–52 and 52–169 at 60 FPS (2.816667 seconds). The first
segment samples 38, 39.6, …, 66.8, 67; the second samples 30, 31.6, …, 79.6, 80.
The endpoint rounding adds 0.875 and 0.75 output-frame intervals respectively.
The blend window is 17–22; frame 52 changes speed without resetting alignment,
Root normalization, or introducing another blend. All resulting keys use the
60 FPS integer grid.

Root transforms are processed after retargeting; world matrices and native IK goals
are rebuilt from the adjusted pose. Explicit Wilds `WeaponVisual` and `SubWeaponVisual`
`_OverwriteWpConstType` mount keys become native WeaponHold keys at sampled output times.
Other source events are omitted. When holding keys are converted, replacement preserves
other target CLIP tracks and overrides at their original times. `--events none` uses
the native idle hold instead.
This command does not change FSM/RCOL, deploy to the game, or create a playback link.

### Bake LMT segments from multiple files

Use repeated `--lmt-source NAME PATH` declarations and `--segment NAME:MOTION START END SPEED`.
Sources must be XX LMT v67; they cannot be combined with `--donor` or other formats.
Names are case-sensitive and start with a letter, followed by letters, digits, `_` or `-`.
Each segment uses its own source file's MotionID; equal IDs in different files remain distinct.
Frame ranges are inclusive; `end` selects the source animation's final frame.

From the REasy project directory, this appends a short test composite of regular and hunter-art clips:

```powershell
$py = '.\.venv315\Scripts\python.exe'
$target = 'tests/TESTFILE/natives/STM/player/mot/plw_SlashAxe_100.motlist.528'
& $py -m tools motion query 'tests/TESTFILE/xx/slashaxe.lmt' --motion 122 --json
& $py -m tools motion bake $target `
  --lmt-source base 'tests/TESTFILE/xx/slashaxe.lmt' `
  --lmt-source arts 'tests/TESTFILE/xx/slashaxe_hunterart.lmt' `
  --segment base:122 32 36 1 --segment arts:1 0 4 2 `
  --target next --hold-template $target --blend-frames 1 `
  -o '.cache/lmt-composite/plw_SlashAxe_100.motlist.528' --dry-run --json
```

`--target next` allocates a free ID. To replace an existing animation, use its numeric
`--target ID --replace`; `next` and `--replace` cannot be combined. Remove `--dry-run`
to publish the verified output. Inputs are never overwritten, including every named LMT source.
The JSON report includes resolved source aliases, per-segment source/output frame ranges,
resulting MotionID, duration, blend windows, and pose/IK verification errors.
The command also works inside a `motion batch` argument-array plan.

The XX hunter rig is bundled; `--skeleton` optionally overrides it for all LMT sources.
The target's weapon family selects its native `001_Loop` template unless `--hold-template`
is supplied. Known main-weapon events become WeaponHold keys at the sampled output times;
sub-weapon bindings keep their native template states. Replacement preserves the target's
other CLIP tracks and overrides with their existing timing. New slots do not inherit extra
sound/effect/camera tracks. `--segment-root-transform`, `--segment-root-translation-scale`,
`--waist-rotation` and `--blend-frames` use the same policies as the GUI LMT baker.

To append generated transition frames after all source segments, add
`--transition-to base:1 0 10`. This adds exactly 10 new frames leading to source
`base` MotionID 1 frame 0. Existing frames are not trimmed or overlapped. Local
translation/scale use smoothstep interpolation and rotations use shortest-path
SLERP; the final Root transform stays fixed, so the character settles at its
current position. The last added frame reaches the target pose for every non-Root
joint. WeaponHold retains the outgoing state during the transition and takes the
reference pose's state on its last frame. The JSON `transition` record reports
the reference and generated frame range. With a single `--donor`, use a plain
MotionID instead of `NAME:MOTION`. This is independent of `--blend-frames` and
`--waist-rotation`; use `--blend-frames 0 --waist-rotation authored` to leave the
source segments' body rotations unaltered.

### Other resource operations

```powershell
$py = '.\.venv315\Scripts\python.exe'
$mot = 'path\to\plw_LongSword_100.motlist.528'
$pfb = 'path\to\effects.pfb.17'
$rcol = 'path\to\LongSword.rcol.20'

& $py -m tools motion query $mot --json
& $py -m tools clip dump $mot --motion 101 --json
& $py -m tools motion duplicate $mot --motion 101 --new-id 620 -o out\motion.motlist.528 --json
& $py -m tools clip event-move $mot --motion 101 --track-index 0 --delta 3 -o out\retimed.motlist.528 --json

& $py -m tools pfb elements $pfb --json
& $py -m tools pfb element-edit $pfb --id 15 --rotate-delta 0,0,10 -o out\effects.pfb.17 --json
& $py -m tools pfb element-add $pfb --clone 15 --new-id 99 -o out\cloned.pfb.17 --json

& $py -m tools rcol query $rcol --json
& $py -m tools rcol request-edit $rcol --id 32 --set _HitEndDelay=7 -o out\LongSword.rcol.20 --json
& $py -m tools rcol request-add $rcol --template-id 32 --name new_attack -o out\added.rcol.20 --json

& $py -m tools rsz query $pfb --class EPVStandardData.Element --limit 10 --json
& $py -m tools rsz field-edit $pfb --instance 5 --set PlaySpeed=1.25 -o out\speed.pfb.17 --json
& $py -m tools rsz scan path\to\resources --recursive --class EPVStandardData.Element --field ID --json
```

Inspect the actual input to choose IDs and instances; example IDs are not universal defaults.
PFB element IDs can repeat: cloning an ambiguous ID requires `--clone-position`, as reported by `pfb elements`.
PFB cloning preserves rotation unless a rotation option is given.
RSZ `field-edit` edits scalar values; arrays and object references require their native structural operations.

Wilds import accepts MOTLIST 992 and Ascendance MOTLIST 1296. It takes the Rise 528 target as its primary source and the Wilds list as `--donor`. Main `wp03_00` and EX `wpEX03_00` list names, for example, select the same weapon family and preview meshes:

```powershell
& $py -m tools motion import-wilds $mot --donor source.motlist.992 --motion 203:620 --hold-template $mot -o out\imported.motlist.528 --json
& $py -m tools motion import-wilds $mot --donor wpEX03_00.motlist.1296 --motion 60:620 --hold-template $mot -o out\imported_ex.motlist.528 --json
```

It retains native rig, IK, payload-layout, and WeaponHold verification. Retarget evaluation includes mapped hunter joints and their complete ancestor chains; separate weapon/prop mesh channels are not transferred to the Rise hunter rig. CLIP 85/95 graphs, typed key tables and slot overrides are readable through `motion dump` and `motion layout`; CLIP 95 stripped names use the bundled hash dictionary, with unresolved hashes shown explicitly. Wilds preview includes a read-only CLIP tree and known mount switching.

Only explicit `_OverwriteWpConstType` keys in `WeaponVisual`/`SubWeaponVisual` are transferred. Left/right/back mounts and `NONE` (return to the target idle mount) are supported, including simultaneous main/sub mounts and slot overrides. Conditional filters, porter mounts and unsupported timing fail explicitly; `--events none` omits conversion. Reserve mounts, visibility, weapon animation/state, damage, sound and effect events are parsed but not transferred. The same donors work with `motion bake` for frame ranges, speed changes, and segment transitions. Source 992/1296 writing remains unavailable.

## Structural CLIP edits

`clip dump` reports sequence positions, parsed `node_index` and `property_index`, and
`key_index` within each property. It also reports slot `overrides`. Indices describe
the current input: inspect again after structural edits before reusing indices.

```powershell
& $py -m tools clip sequence-copy $mot --from 101 --to 620 --categories SOUND,VFX --shift 3 -o out\copied.motlist.528
& $py -m tools clip sequence-delete $mot --motion 620 --sequence 1 -o out\deleted.motlist.528
& $py -m tools clip node-copy $mot --from 101 --to 620 --source-category VFX --category VFX --node-index 1 --target-node-index 0 -o out\node.motlist.528
& $py -m tools clip property-delete $mot --motion 620 --category VFX --property-index 2 -o out\property.motlist.528
& $py -m tools clip key-copy $mot --from 101 --to 620 --source-category SOUND --category SOUND --property-index 0 --key-index 1 --target-property-index 0 --frame 15 -o out\key.motlist.528
```

Sequence copying defaults to `SOUND,VFX`; use repeatable `--sequence` instead to
select exact source positions. Sequence deletion requires an explicit selector.
Category selectors must resolve uniquely. Copy commands accept `--donor PATH`
for another MOTLIST. `--scope override` selects target slot overrides;
`--source-scope override` selects source slot overrides. Graph copy indices select
the source object; `--target-node-index` or `--target-property-index` selects its
new owner. Graph delete indices select the target object. Node operations include
the subtree, and property operations include keys. Property copies can target a
node or a container property. Root-child node edits also update their native track
metadata. A nested source node has no root track metadata and therefore cannot be
copied directly to the root. Shared MOT payloads are separated for the selected slot.
`key-delete` removes the key record; `events-drop` retains its existing value-zeroing behavior.

## Batch plans

A top-level plan contains argument arrays beginning with group and operation:

```json
[
  ["motion", "duplicate", "--motion", "101", "--new-id", "620"],
  ["clip", "events-drop", "--motion", "620", "--from-frame", "100"]
]
```

```powershell
& $py -m tools batch $mot --plan edits.json -o out\edited.motlist.528 --json
```

Omit the source, output, and `--dry-run` from individual steps. Each step reads the previous verified candidate.
Failure preserves an existing final output and removes intermediates. Paths in options are relative to the
working directory; absolute input paths are convenient for agents.
Group-local batches such as `tools clip batch` and `tools fsm batch` omit the group name in each step.

## Format-specific contracts

- Structural CLIP edits rebuild native tables and relocate recorded pointers, including slot overrides;
  the target may be any physical payload. Candidates are reopened and verified before publication.
- `track-add` replaces both old track scripts. It inserts a four-key BOOL leaf into a flat compact CLIP root,
  preserves native curve/speed/terminal-key sections and extra ranges, and relocates only recorded pointers.
- `effect-set` requires the replacement string to occupy the same encoded length and refuses shared storage.
- `property-range` extends a selected property's end and last key; it does not shorten the range.
- `bool-window` retimes a four-key BOOL track in place: keys become `(0,False) (on,True) (off,True) (off+1,False)`
  and the property range becomes `0 .. off+1`; the file size does not change.
- Fixed-size event edits use `file_handlers.motion.mhr.events` and reject changes
  that would also change another motion slot sharing the same storage. Structural
  CLIP operations can detach shared payloads before such edits.
- RCOL request `id`, table position, and `field0` are distinct. Inspect `rcol query` before editing.
- RCOL query/edit selectors are `--id`, `--index`, or `--field0`. Request cloning allocates a fresh field0 independently of its authoring ID.
- Motion duplication/import keeps slot rows and pointers sorted by MotionID; physical payload order stays independent of slot order.
- EFX queries expose header words and printable strings; they do not infer semantic effect IDs from arbitrary byte patterns.

## Move bundles

A move plan names authored FSM nodes explicitly. Paths are relative to the plan file.
Choose the actual IDs and bank from the source; the values below are examples:

```json
{
  "motion": {"path": "plw_LongSword_100.motlist.528", "id": 620, "bank": 100},
  "fsm": {"path": "LongSword.motfsm2.43", "nodes": ["atk_620"]},
  "rcol": {"path": "LongSword.rcol.20", "field0": [72]}
}
```

```powershell
& $py -m tools move check move.json --json
& $py -m tools move retime move.json --frames 79 -o out\candidate --dry-run --json
& $py -m tools move retime move.json --frames 79 -o out\candidate --json
```

`check` reports authored motion/bank references, state-map ownership, field0 hit
references, CLIP timing, derivation windows, and hit/just windows. A window starting
after the animation ends is reported as a warning; invalid references fail with exit 2.
It does not infer inherited runtime branches or prove game behavior.

`retime` resamples animation channels to the requested end frame and scales CLIP
keys/ranges/extra spans, PlayerFsm2Command StartFrame/PreFrame/EndFrame, SetEffect
_Frame, and RCOL
Hit/Just StartDelay plus EndDelay **duration**. EndFrame=0 remains unbounded. Integer
windows round their start and endpoint separately; hitstop, armor/invulnerability
timers, IDs, and other parameters remain unchanged. Shared motion payloads, command
conditions, and hit requests must be separated before changing their timing.
CLIP curve/speed/relative-key retiming is currently rejected with an explicit error.

The output directory must be new. All three resources and a reusable `move.json`
are staged, reopened, checked together, then published by directory rename. Failure
leaves no partial candidate; `--dry-run` leaves no candidate directory. Bundle
results contain before/after checks and the applied frame factor.

## Script migration

Standalone resource scripts expose commands under `tools/cli/formats`, with shared
native operations in `file_handlers` and composed workflows in `services`.
Replace positional `SOURCE OUTDIR` with `SOURCE -o OUTPUT_FILE`.

| Former script | Command |
| --- | --- |
| `dump_clip.py`, `dump_sequence_layout.py` | `clip dump`, `clip layout` |
| `copy_clip_sequences.py` | `clip sequence-copy` |
| `add_clip_track.py`, `insert_clip_track.py` | `clip track-add` |
| `drop_clip_events.py`, `move_clip_effect.py` | `clip events-drop`, `clip event-move` |
| `set_clip_effect_id.py`, `set_clip_property_range.py` | `clip effect-set`, `clip property-range` |
| `dump_pfb.py` | `rsz query` / `pfb elements` |
| `add_pfb_element.py`, `edit_pfb_element.py` | `pfb element-add`, `pfb element-edit` |
| `add_rcol_request.py`, `edit_rcol_request.py` | `rcol request-add`, `rcol request-edit` |
| `dump_efx.py` | `efx query` |
| `import_wilds_motion.py` | `motion import-wilds` (Rise target first; Wilds source becomes `--donor`) |

Historical engine conventions and combined workflows are preserved in [MHR notes](mhr_cli_notes.md).
