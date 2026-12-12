"""Native field metadata and bounded, one-level inspection for schema and search."""
from pathlib import Path

from services.resource_edits import index, parts, pointer, resolve
from .runtime import MHR_REGISTRY


# Query terms are hints. Availability and argument definitions come from the parser.
KEYWORDS = {
    'fsm state-transition': 'blend blending interpolation transition maps 混合 插值 交错淡入 衔接 过渡 跳帧 混合帧数',
    'fsm transitions': 'blend interpolation transition maps ownership 映射 衔接 混合 过渡表 共享',
    'fsm state-own-map': 'detach transition maps 独立 共享 拆分 过渡',
    'fsm action-edit': 'action parameters fields enum 动作参数 字段 枚举',
    'fsm condition-edit': 'condition parameters states fields enum 条件 派生 字段 枚举',
    'fsm event-edit': 'transition event parameters fields incoming enum 过渡事件 字段 枚举',
    'fsm state-add': '派生 过渡',
    'motion bake': 'retime speed 动作 烘焙 变速',
    'motion tracks': 'joint keyframes translation rotation scale 骨骼 轨道 关键帧',
    'motion track-edit': 'joint animation translation rotation scale quaternion keyframe 骨骼 轨道 四元数 关键帧',
    'clip sequence-edit': 'metadata authored_id filter pages duration 序列 时长',
    'clip key-edit': 'interpolation terminal value curve 关键帧 末帧 插值 曲线',
    'clip speed-edit': 'speed point 速率 速度点',
    'motion duplicate': '动画 复制 动作',
    'motion import-wilds': '动画 动作 导入 移植',
    'clip event-move': 'timing trigger 事件 帧 音效 特效',
    'rcol shape-edit': 'geometry hitbox 骨骼 挂点 碰撞 形状 半径',
    'rcol group-detach': 'collision private group shared 独立 分离 共享 形状组',
    'rcol table-edit': 'ignore_tags joints metadata 忽略标签 自动生成骨骼',
    'rcol request-info': 'group_index status key_name 请求分组 重分配',
    'rcol shape-add': 'mirror sphere shape userdata 镜像 形状 碰撞',
    'rcol userdata-edit': 'shape request fields array reference 碰撞 关联对象 判定参数',
    'rcol request-edit': 'request hit timing parameters 碰撞 请求 参数',
    'rsz dependencies': 'recursive resource graph 资源 递归 依赖 引用',
    'rsz graph': 'incoming outgoing references slots 对象图 引用 入边 出边',
    'rsz targets': 'compatible instances import donor link 兼容 引用 候选',
    'rsz types': 'registry classes parent fields 类型 继承 字段',
    'rsz copy': 'deep clone 深拷贝 数组',
    'rsz import': 'donor 跨文件 导入 对象',
    'rsz link': '引用 关联',
    'rsz set': 'typed fields 字段 枚举',
    'efx set': 'particles emission 粒子 喷流 特效',
    'efx types': 'schema attribute field enum vector layout 字段 特效 属性 枚举',
    'efx channels': 'keyframe formula animation curve expression 曲线 插值 关键帧 表达式 通道',
    'efx convert-sunbreak': 'shader renderer port 特效 转换 着色器 移植',
    'efx curve-set': '曲线 关键帧',
    'efx preset-export': '预设 导出',
    'efx preset-import': '预设 导入',
    'mdf set': 'shader texture 材质 贴图 着色器',
    'mdf adapt': 'shader material remap MMTR 材质 着色器 适配 映射',
    'mmtr query': 'shader programs stages DXBC 着色器 材质 模板',
    'mmtr replace': 'shader compatibility 着色器 替换',
    'mesh geometry': 'vertices triangles normals weights buffers LOD 网格 几何 顶点 蒙皮',
    'mesh edit': 'vertex indices normals weights UV material 网格 顶点 蒙皮 材质',
    'mesh edit-pair': 'streaming vertex normals UV 网格 流式 顶点',
    'uvs set': 'atlas flipbook 序列 贴图',
    'uvs insert': 'texture sequence cutout 纹理 序列 裁切点',
    'gui set': 'layout property animation transition binding keyframe 界面 布局 属性 绑定 动画 关键帧',
    'gui insert': 'dependency binding keyframe 资源 引用 绑定 关键帧',
    'ift atlas': 'UV icon glyph texture 图标 字形 图集',
    'gcf set': 'font language style 字体 语言 样式',
    'oft glyphs': 'metrics kerning coverage 字宽 字距 缺字 字形',
    'msg insert': 'localization column user parameter 语言 文本 参数 列',
    'timeline set': 'keyframe curve 关键帧 曲线',
    'uvar set': 'variables expression output node parameters connection 变量 嵌套 表达式 输出节点 连接 参数',
    'uvar insert': 'expression node parameters connection relation 表达式 节点 连接',
    'msg set': 'translation 文本 翻译',
    'wel set': 'audio trigger 音效 事件',
    'pak pack': '打包 封包',
    'pak extract': '解包 提取',
    'bnk replace': '音频 音效 替换',
    'bnk hirc': 'sound event actions object references targets settings Wwise 音频 对象图 引用',
    'bnk hirc-edit': 'event action children references fields settings clone rename Wwise 音频 事件 对象图',
    'plan': 'multi file staging 多文件 批量',
}

# Patterns describe supported write targets. The reader supplies actual indices and values.
PATHS = {
    'timeline': ('properties/N/keys/N/frame', 'properties/N/keys/N/value', 'properties/N/keys/N/rate',
                 'properties/N/speed_points/N/rate', 'properties/N/extra_keys/N/value', 'properties/N/last_keys/N/value',
                 'tracks/N/group_name', 'clip_infos/N/unicode_name', 'nodes/N/name', 'properties/N/name',
                 'properties/N/type', 'user_data_assets/N/path_unicode', 'total_frame'),
    'gui': ('objects/N/name', 'objects/N/properties/N/value', 'objects/N/animation_defaults/N/value',
            'objects/N/special/borders', 'objects/N/special/cells/N/repeat_size', 'objects/N/special/entries/N/bounds',
            'assets/N', 'imports/N', 'bindings/N/property/value', 'animations/N/name', 'animations/N/loop',
            'animations/N/transition', 'animations/N/total_frame', 'animations/N/tracks/N/keys/N/value',
            'animations/N/tracks/N/keys/N/frame', 'animations/N/tracks/N/keys/N/interpolation',
            'animations/N/tracks/N/keys/N/curve', 'animations/N/tracks/N/last_key/value'),
    'gcf': ('delay_language_font_load', 'default_ruby_size_ratio', 'icon_font_asset_path',
            'language_fonts/N', 'color_path', 'style_path', 'root_values/N', 'asset_language_triplets/N/N',
            'message_asset_paths/N', 'localize_assets/N/path', 'font_slots/N/asset_paths/N', 'font_slots/N/adjust_scale/N'),
    'ift': ('font_size', 'descent', 'uv_sequence_path', 'entries/N/name', 'entries/N/uv_sequence_no',
            'entries/N/uv_pattern_no', 'entries/N/width', 'entries/N/height'),
    'msg': ('entries/N/content/N', 'entries/N/attributes/N', 'entries/N/name', 'entries/N/SoundID',
            'entries/N/uuid', 'languages/N/code', 'user_params/N/name'),
    'cfil': ('layer_index', 'mask_ids/N', 'status', 'layer_guid', 'material_guid', 'attributes/N', 'mask_guids/N'),
    'mdf': ('materials/N/name', 'materials/N/mmtr_path', 'materials/N/shader_type', 'materials/N/material_flags',
            'materials/N/textures/N/path', 'materials/N/textures/N/type', 'materials/N/parameters/N/value'),
    'uvs': ('attributes', 'textures/N/path', 'textures/N/normal_path', 'textures/N/specular_path',
            'textures/N/alpha_path', 'sequences/N/patterns/N/flags', 'sequences/N/patterns/N/texture_index',
            'sequences/N/patterns/N/left', 'sequences/N/patterns/N/top', 'sequences/N/patterns/N/right',
            'sequences/N/patterns/N/bottom', 'sequences/N/patterns/N/cutout_uvs'),
    'uvar': ('variables/N/name', 'variables/N/value', 'embedded/N/variables/N/value',
             'variables/N/expression', 'variables/N/expression/output_node_id',
             'variables/N/expression/nodes/N/parameters/N/value', 'variables/N/expression/relations/N'),
    'motbank': ('uvar_path', 'jmap_path', 'items/N/path', 'items/N/bank_id', 'items/N/bank_type', 'items/N/bank_type_mask_bits'),
    'mcambank': ('user_variables_path', 'joint_map_path', 'items/N/path', 'items/N/bank_id',
                 'items/N/bank_type', 'items/N/bank_type_mask_bit', 'items/N/padding'),
    'efx': ('entries/N/attributes/N/fields', 'bones', 'groups', 'actions', 'expression_parameters', 'field_parameters'),
}
ARRAYS = {'timeline': ['properties/N/keys', 'properties/N/last_keys', 'properties/N/extra_keys',
                       'properties/N/speed_points', 'roots', 'tracks', 'tracks/N/nodes', 'tracks/N/clips',
                       'clip_infos/N/roots', 'nodes/N/children', 'nodes/N/properties', 'properties/N/children',
                       'user_data_assets'], 'msg': ['entries', 'languages', 'user_params'],
          'cfil': ['mask_ids', 'mask_guids', 'attributes'],
          'gcf': ['message_asset_paths', 'localize_assets'], 'ift': ['entries'],
          'gui': ['assets', 'imports', 'bindings', 'animations/N/tracks/N/keys'],
          'mdf': ['materials', 'materials/N/parameters', 'materials/N/textures', 'materials/N/gpu_buffers',
                  'materials/N/shader_lod_redirects'],
          'uvar': ['variables', 'embedded/N/variables', 'variables/N/expression/nodes',
                   'variables/N/expression/relations', 'variables/N/expression/nodes/N/parameters'],
          'motbank': ['items'], 'mcambank': ['items'],
          'wel': ['events'], 'uvs': ['sequences/N/patterns', 'textures', 'sequences',
                                     'sequences/N/patterns/N/cutout_uvs']}


def _shape_fields():
    from file_handlers.rcol.shape_types import SHAPE_MAP
    return {name.name: [k for k in vars(cls()) if k != 'padding'] for name, cls in SHAPE_MAP.items()}


def terms(path):
    name = ' '.join(path)
    group, op = path[0], path[-1]
    names = ()
    if name in ('fsm state-transition', 'fsm transitions'):
        from file_handlers.motfsm.transitions import ORDER
        names = ORDER
    elif name == 'rcol shape-edit':
        names = sorted({'joint', 'secondary_joint'} | {k for v in _shape_fields().values() for k in v})
    elif name == 'wel set':
        from file_handlers.wel.wel_file import WELEventEntry
        names = ['bank_path', *('events/N/' + k for k in WELEventEntry.__annotations__)]
    elif op in ('insert', 'move', 'delete', 'copy'):
        names = ARRAYS.get(group, ())
    elif op in ('get', 'set'):
        names = PATHS.get(group, ())
    return names, KEYWORDS.get(name, '')


def _transition_fields(args):
    from file_handlers.motfsm.transitions import ORDER, BIT_FIELDS, SCALARS, TransitionTables
    from file_handlers.motfsm.motfsm_file import MotfsmFile
    from file_handlers.motfsm.selection import resolve_node
    from utils.enum_manager import registry_enums
    current, result = {}, {}
    registry = args.registry or MHR_REGISTRY
    if args.source:
        doc = MotfsmFile()
        if args.registry:
            doc.set_rsz_type_info_path(args.registry)
        doc.read(args.source.read_bytes())
        tables = TransitionTables(doc)
        registry = doc.type_registry.json_path
        result['layout'] = tables.stride
        if args.node is not None:
            node = doc.bhvt.nodes[resolve_node(doc, args.node)]
            state = node.states[index(args.state, len(node.states))]
            record = tables.resolve(state.TransitionMaps)
            if record is None:
                raise ValueError('Selected state has no transition record')
            current = {f.name: f.value for f in tables.fields(record)}
            result.update(map_id=state.TransitionMaps, data_index=record)
    enums = registry_enums(str(registry))
    rows = {}
    for field in ORDER:
        if field in BIT_FIELDS:
            shift, width, kind = BIT_FIELDS[field]
            if result.get('layout') == 24 and shift >= 18:
                continue
            meta = dict(type='bool' if width == 1 else 'int', minimum=0, maximum=(1 << width) - 1)
            if kind:
                meta['enum'] = {m['name']: m['value'] for m in enums.get(kind, ())}
        else:
            offset, fmt = SCALARS[field]
            if offset >= result.get('layout', 36):
                continue
            meta = dict(type='float32', finite=True) if fmt == 'f' else dict(type='uint16', minimum=0, maximum=65535)
        if field in current:
            meta['value'] = current[field]
        rows[field] = meta
    result.update(registry=Path(registry).name, fields=rows)
    if args.field_path:
        result['fields'] = {args.field_path: resolve(rows, [args.field_path])}
    return result


def _summary(value):
    if isinstance(value, (dict, list, tuple)):
        return dict(type='object' if isinstance(value, dict) else 'array', count=len(value))
    info = dict(type=type(value).__name__)
    if isinstance(value, str) and len(value) > 160:
        info['length'] = len(value)
    else:
        info['value'] = value
    return info


def _children(data, args):
    path = parts(args.field_path)
    item = resolve(data, path)
    result = dict(path=pointer(path), **_summary(item))
    if isinstance(item, (dict, list)):
        keys = list(item) if isinstance(item, dict) else range(len(item))
        end = args.offset + args.limit
        result['children'] = {pointer([*path, k]): _summary(item[k]) for k in keys[args.offset:end]}
        result['next_offset'] = end if end < len(keys) else None
    return result


def _variable(data, args):
    info = _children(data, args)
    path = parts(args.field_path)
    if len(path) >= 3 and path[-3] == 'variables' and path[-1] == 'value':
        record = resolve(data, path[:-1])
        kind = record['type']
        info.update(native_type=kind, flags=record['flags'])
        if record['flags'] & 0x40:
            info['components'] = 3
        if kind.startswith(('Int', 'Uint')) or kind == 'Enum':
            signed = not kind.startswith('Uint')
            width = 32 if kind == 'Enum' else int(kind[3:] if signed else kind[4:])
            info.update(minimum=-(1 << (width - 1)) if signed else 0, maximum=(1 << (width - signed)) - 1)
    return info


def _rsz_fields(doc, instance, field_path, args):
    from file_handlers.rsz.inspection import type_name
    from file_handlers.rsz.authoring_info import describe
    from file_handlers.rsz.authoring import locate
    if instance is None:
        if field_path:
            raise ValueError('A field path requires --instance')
        end = min(1 + args.offset + args.limit, len(doc.instance_infos))
        return dict(instances={str(i): type_name(doc, i) for i in range(1 + args.offset, end)},
                    next_offset=end - 1 if end < len(doc.instance_infos) else None)
    _, _, item = locate(doc, instance, field_path or '')
    if isinstance(item, dict):
        table = item
    else:
        table = {field_path: item}
    enums, rows = {}, {}
    for k in list(table)[args.offset:args.offset + args.limit]:
        rows[k] = describe(doc, table[k], enums)
    end = args.offset + len(rows)
    return dict(instance=instance, fields=rows, enums=enums, next_offset=end if end < len(table) else None)


def fields(path, args):
    from .formats import documents
    domain = path[0]
    name = ' '.join(path)
    if args.limit <= 0 or args.offset < 0:
        raise ValueError('Expected a positive limit and nonnegative offset')
    transition = name in ('fsm state-transition', 'fsm transitions')
    if domain == 'fsm':
        from .formats.fsm.field_help import SELECTORS, describe
        if path[-1] in SELECTORS:
            return describe(path[-1], args)
    if args.klass is not None or args.position is not None or args.states is not None or args.incoming or args.exact:
        raise ValueError('Use Action, Condition or Event selectors with the matching fsm editing command')
    if args.node is not None or args.state is not None:
        if not transition or args.node is None or args.state is None or not args.source:
            raise ValueError('Use --source, --node and --state together for a transition')
    if args.instance is not None and (domain not in ('rsz', 'pfb') or not args.source):
        raise ValueError('--instance requires a PFB or RSZ source')
    if args.registry and not (transition or domain in ('rsz', 'pfb', 'rcol')):
        raise ValueError('--registry is not used by this domain')
    if name == 'motion track-edit' or domain == 'clip' and path[-1] in (
            'node-edit', 'key-edit', 'speed-edit', 'property-edit', 'sequence-edit'):
        from .formats.motion_fields import fields as motion_fields
        return motion_fields(path, args)
    if transition:
        return _transition_fields(args)
    if args.field_path and not args.source:
        raise ValueError('--field-path requires --source')
    if args.source:
        if name in ('mesh edit', 'mesh geometry', 'mesh edit-pair'):
            from .formats.mesh import geometry
            from argparse import Namespace
            opts = Namespace(source=args.source, stream=args.stream, lod=args.lod, group=args.group,
                             submesh=args.submesh, command='geometry', field=args.field_path, start=args.offset,
                             limit=args.limit)
            return geometry(opts)
        if name in ('bnk hirc', 'bnk hirc-edit'):
            from file_handlers.sound.authoring import inspect
            from file_handlers.sound.bnk_parser import parse_bnk
            if args.id is None and not args.chunk:
                raise ValueError('Select a HIRC --id or settings --chunk')
            report = inspect(parse_bnk(args.source.read_bytes()), short_id=args.id, chunk=args.chunk,
                             find=args.field_path or '', offset=args.offset, limit=args.limit)
            report['fields'] = {f['path']: f for f in report['fields']}
            return report
        if domain in ('rsz', 'pfb'):
            from file_handlers.rsz.inspection import load_rsz
            from utils.type_registry import TypeRegistry
            doc = load_rsz(args.source, TypeRegistry(str(args.registry or MHR_REGISTRY)))
            return _rsz_fields(doc, args.instance, args.field_path, args)
        if domain in documents.FORMATS:
            view = documents.load(domain, args.source, args.source.read_bytes()).snapshot()
            if domain == 'uvar':
                return _variable(view, args)
            if domain == 'gui':
                result = _children(view, args)
                keys = parts(args.field_path)
                result['layout'] = view['summary']['version']
                if keys and keys[-1] == 'value':
                    record = resolve(view, keys[:-1])
                    if 'type' in record:
                        result.update(native_type=record['type'], mask=record['mask'], components=record['components'])
                    elif 'tracks' in keys:
                        track = resolve(view, keys[:4])
                        result.update(native_type=track['type'], interpolation=record['interpolation'])
                    if isinstance(record['value'], list) and len(record['value']) <= 16:
                        result['value'] = record['value']
                return result
        elif domain == 'efx':
            from .formats.efx import document_data, load_editable
            from file_handlers.efx.authoring_info import channel_info, field_info
            doc = load_editable(args.source)
            if args.field_path and path[-1].startswith(('curve-', 'expression-')):
                return channel_info(doc, args.field_path, channel=args.channel, material=args.material,
                                    offset=args.offset, limit=args.limit, kind=path[-1].split('-')[0])
            view = document_data(doc)
            info = _children(view, args)
            if args.field_path and parts(args.field_path)[0] in (
                    'entries', 'actions', 'bones', 'groups', 'field_parameters', 'expression_parameters'):
                if parts(args.field_path)[-1] not in ('position', 'type_id', 'parent_bone', 'type'):
                    info.update(field_info(doc, args.field_path))
            return info
        elif domain == 'rcol':
            from .formats.rcol.shape import _read, describe
            from argparse import Namespace
            doc = _read(Namespace(source=args.source, registry=args.registry or MHR_REGISTRY),
                        args.source.read_bytes()).rcol
            if args.request_index is not None:
                from .formats.rcol.structure import userdata_root
                i = index(args.request_index, len(doc.request_sets))
                root = userdata_root(doc, i, args.shape)
                result = _rsz_fields(doc.rsz, root, args.field_path, args)
                result.update(request=i, group=doc.request_sets[i].info.group_index, shape=args.shape)
                return result
            from file_handlers.rcol.auxiliary import tables
            view = dict(groups=[dict(name=g.info.name, layer_index=g.info.layer_index, mask_bits=g.info.mask_bits,
                                     shapes=[dict(name=s.info.name, **describe(s)) for s in g.shapes],
                                     mirrors=[dict(name=s.info.name, **describe(s)) for s in g.extra_shapes])
                                for g in doc.groups], **tables(doc))
        else:
            raise ValueError(f'No source field reader for {name}. Use discover {domain} --kind read')
        return _children(view, args)
    if name in ('rcol request-edit', 'rcol userdata-edit'):
        return dict(selectors=['--source', '--registry', '--request-index', '--field-path'] +
                    (['--shape'] if name == 'rcol userdata-edit' else []))
    if name == 'rcol table-edit':
        return dict(ignore_tags='string', joints=['name', 'parent_index', 'symmetry_index', 'quaternion',
                                                'position', 'scale', 'segment_scale'], extended='RCOL 20+')
    if name == 'rcol request-info':
        return dict(paths=['name', 'key_name', 'status', 'group_index'], group='matching shape count')
    if name == 'rcol group-edit':
        return dict(paths=['name', 'layer_index', 'mask_bits'])
    if name in ('rcol shape-edit', 'rcol shape-add'):
        return dict(shapes=_shape_fields(), joints=['joint', 'secondary_joint'], minimum={'radius': 0, 'extent': 0},
                    metadata=['name', 'type', 'status', 'layer_index', 'attribute', 'skip_id_bits', 'ignore_tag_bits'],
                    mirror='RCOL 25+')
    if name in ('mesh edit', 'mesh geometry', 'mesh edit-pair'):
        return dict(position='XYZ float32', uv='UV float16', color='RGBA bytes', normal='XYZ signed normalized bytes',
                    tangent='XYZ signed normalized bytes', skin='deform indices and native weight bytes',
                    indices='submesh-local vertex indices', material='material table index')
    if name == 'bnk hirc-edit':
        return dict(fields='map of decoded paths to values', actions='ordered Action IDs', children='ordered child IDs',
                    copy='new ShortID', rename='new ShortID', delete='no value', reference=['offset', 'target'],
                    properties=['values', 'ranges'], create=['type', 'fields'],
                    lookup=['bnk', 'hirc', 'sample.bnk', '--id', '1'])
    if domain == 'efx' and path[-1].startswith(('curve-', 'expression-')):
        result = dict(selectors=['--source', '--field-path', '--channel', '--material'], channel_minimum=0,
                      material_count_changes='explicit indices required')
        if path[-1] == 'curve-set':
            result.update(value_type={3: 'int32', 5: 'float32'}, keys=dict(minimum=1, time='nonnegative, nondecreasing',
                          required=['time', 'value', 'interpolation'], bezier_code=5,
                          tangents=['out_x', 'out_y', 'in_x', 'in_y']))
        if path[-1] == 'expression-set':
            from file_handlers.efx.expressions import FUNCTIONS, SYMBOLS
            result.update(formula=dict(operators=SYMBOLS, arity={k: v[1] for k, v in FUNCTIONS.items()}))
        return result
    if domain in ('rsz', 'pfb'):
        return dict(selectors=['--source', '--registry', '--instance', '--field-path'])
    names, _ = terms(path)
    result = {'paths': list(names)} if names else {}
    if name in ('timeline insert', 'timeline set'):
        from file_handlers.clip.authoring import FIELDS, PropertyType
        result.update(record_fields=FIELDS, property_types={k.name: int(k) for k in PropertyType},
                      keys='frame, optional value and native key fields',
                      version_limits={'last_keys': '<=43', 'extra_keys': '>=53. Insert index is slot 0..3',
                                      'user_data_assets': '>=62', 'clip_infos/N/roots': '>=85'})
    if name in ('gui set', 'gui insert'):
        from file_handlers.motion.mot_clip.model import ClipInterpolation
        result.update(layouts=[270020, 430033], transition='animation index or null',
                      key_fields=['frame', 'value', 'rate', 'offset_frame', 'interpolation', 'curve'],
                      interpolation=[k.name for k in ClipInterpolation],
                      binding=dict(target_path='string', target_type='string', property=['name', 'type', 'value', 'mask?']))
    if name == 'ift insert':
        result.update(required=['name', 'uv_sequence_no', 'uv_pattern_no', 'width', 'height'],
                      positive=['width', 'height'], unique='name')
    if name == 'msg insert':
        result.update(entries=['name', 'content?', 'attributes?', 'SoundID?', 'uuid?'], languages='uint32',
                      user_params=['name', 'type', 'default?'], types={-1: 'string', 0: 'int64', 1: 'double', 2: 'string'})
    if name == 'gcf insert':
        result.update(message_asset_paths='resource path', localize_assets=['slot_index', 'path'])
    if name == 'gcf set':
        result.update(layouts={'15': ['delay_language_font_load'],
                               '26': ['language_fonts', 'style_path', 'color_path', 'root_values']})
    if name in ('uvar insert', 'uvar set'):
        from file_handlers.uvar.node_parameter import FORMATS, ParamType
        result['expression'] = dict(node=['name', 'parameters', 'class_name_hash', 'node_type'],
                                    parameter=['hash', 'type', 'value', 'attribute'],
                                    type_codes={int(k): k.name for k in (*FORMATS, ParamType.Guid)},
                                    connection=['src_node', 'src_port', 'dst_node', 'dst_port'],
                                    output='output_node_id', maximum_nodes=32767, maximum_connections=32767)
    if name == 'uvar insert':
        from file_handlers.uvar.uvar_types import TypeKind, get_python_type
        result.update(required=['name', 'type', 'value'], optional=['guid', 'flags'],
                      types=[kind.name for kind in TypeKind if get_python_type(kind, 0) is not None])
    if domain in documents.FORMATS or domain == 'efx':
        result['selectors'] = ['--source', '--field-path', '--limit', '--offset']
    return result
