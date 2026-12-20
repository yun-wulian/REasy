"""Rise Env_Water transparent pixel passes. Replaces the entire lighting calculation."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re

from file_handlers.sdf.dxc import disassemble_dxil
from file_handlers.sdf.shader_graph import ShaderContract, ShaderGraph, ShaderGraphError
from .hlsl_authoring import pixel_source
from .material_implementation import (
    MaterialProgramImplementation, implementation_contract, implementation_execution, implementation_routes,
)
from .material_project import (
    MaterialTextureDefinition, material_program_contract, material_program_routes, material_resource_dimension,
)
from .surface_meaning import shader_bytes


TEMPLATE = "MasterMaterial/Master/Env/Env_Water.mmtr.220427553"
TEXTURES = ("BaseMap", "Texture", "RenderTargetTexture", "ColorMap", "NormalMap", "AlphaMap",
            "FlowMap", "DynamicTransparentHDR")
DEFAULT_SOURCE = """float3 ShadeColor(float3 baseColor, float2 uv, float time, bool instanced)
{
    float wave = 0.5 + 0.5 * sin(36.0 * length(uv - 0.5) - time * 5.0);
    float3 tint = instanced ? float3(0.0, 2.0, 2.5) : float3(2.5, 0.0, 1.4);
    return 0.1 * baseColor + tint * (0.65 + 0.35 * wave);
}
"""


@dataclass(frozen=True)
class RiseWaterFunction:
    source: str
    stride: int
    color_offset: int

    def __post_init__(self):
        if not isinstance(self.source, str) or not self.source.strip() or len(self.source.encode()) > 4 * 1024 * 1024:
            raise ShaderGraphError("Enter a ShadeColor function of at most 4 MiB.")
        if (type(self.stride) is not int or type(self.color_offset) is not int
                or not 0 <= self.color_offset <= self.stride - 16 or self.color_offset % 4 or self.stride % 4):
            raise ShaderGraphError("Invalid instance material layout.")

    def to_dict(self):
        return dict(template=TEMPLATE, version=1, entry="ShadeColor", source=self.source,
                    stride=self.stride, color_offset=self.color_offset)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ShaderGraphError("Invalid HLSL function.")
        function = cls(value.get("source"), value.get("stride"), value.get("color_offset"))
        if value != function.to_dict():
            raise ShaderGraphError("Unknown HLSL template, version or entry point.")
        return function

    def generate(self, contract, *, early_depth_stencil=False):
        instanced = contract.resource("UserMaterialInstances") is not None
        scene = contract.resource("DynamicTransparentHDR") is not None
        color = (f"asfloat(UserMaterialInstances.Load4((uint)input.Input_NOINTERPOLATOR_0 * "
                 f"{self.stride}u + {self.color_offset}u))" if instanced else "ColorParam")
        body = f"""    float2 uv = input.Input_INTERPOLATOR_3;
    float4 albedo = ColorMap.Sample(AutomaticWrap, uv) * {color};
    float alpha = saturate(albedo.a);
    float3 baseColor = albedo.rgb;"""
        if scene:
            body += """
    float2 screenUV = input.Input_SV_Position_0.xy * screenInverseSize;
    baseColor += DynamicTransparentHDR.SampleLevel(BilinearWrap, screenUV, 0).rgb * 0.2;"""
        body += f"""
    float3 rgb = ShadeColor(baseColor, uv, cbPrimMeshEmitterTimer, {str(instanced).lower()});
    output.Output_SV_Target_0 = float4({'rgb * alpha' if scene else 'rgb'}, alpha);"""
        if contract.outputs[1].value_type == "float4":
            body += "\n    output.Output_SV_Target_1 = float4(alpha > 0.0 ? 1.0 : 0.0, 0, 0, alpha);"
        else:
            body += "\n    output.Output_SV_Target_1 = alpha;"
        return pixel_source(contract, early_depth_stencil=early_depth_stencil,
                            functions=f'#line 1 "ShadeColor.hlsl"\n{self.source}\n#line 1 "Env_Water.hlsl"', body=body)


@dataclass(frozen=True)
class WaterPass:
    route: tuple[int, int, str]
    name: str
    listed: bool
    contract: ShaderContract | None = None
    early_depth: bool = False
    error: str = ""


def water_layout(document):
    if (document.profile.shader_graph_profile.profile_id != "MHRISE"
            or document.profile.build_resource_version != 220427553 or document.material_family is not None):
        raise ShaderGraphError("Select the Rise Env_Water MMTR (220427553).")
    params = [v for v in document.material_interface.parameters if v.name == "ColorParam"]
    if (len(document.material_buffer_sizes) != 1 or len(params) != 1
            or params[0].byte_size != 16 or params[0].type_names != ("float4",)):
        raise ShaderGraphError("Env_Water needs one material layout with float4 ColorParam.")
    textures = {r.name: material_resource_dimension(r) for r in document.material_interface.resources
                if r.resource_kind == "shader_resource"}
    for name in TEXTURES:
        if textures.get(name) != "texture2d":
            raise ShaderGraphError(f"Env_Water needs a 2D texture named {name}.")
    return document.material_buffer_sizes[0], params[0].byte_offset


def _instance_address(code, index, stride, offset):
    # Follow the scalar index into the native byte address. It is a numeric float, not a bitcast.
    load = re.search(r"(%\d+) = call float @dx\.op\.loadInput\.f32\(i32 4, i32 " + str(index)
                     + r", i32 0, i8 0,", code)
    cast = load and re.search(r"(%\d+) = fptoui float " + load[1] + " to i32", code)
    base = cast and re.search(rf"(%\d+) = mul(?: nuw| nsw)* i32 {cast[1]}, {stride}\b", code)
    addr = base and re.search(rf"(%\d+) = (?:add|or)(?: nuw| nsw)* i32 {base[1]}, {offset}\b", code)
    return addr and re.search(rf"@dx\.op\.rawBufferLoad\.i32\([^\n]*, i32 {addr[1]},", code)


def _check_pass(program, contract, bytecode, stride, offset):
    if contract.target not in ("ps_6_2", "ps_6_6"):
        raise ShaderGraphError(f"Unsupported water shader model {contract.target}.")
    inputs = {f.display_name: f.value_type for f in contract.inputs}
    if inputs.get("SV_Position") != "float4" or inputs.get("INTERPOLATOR3") != "float2":
        raise ShaderGraphError("Missing SV_Position or float2 INTERPOLATOR3.")
    if (len(contract.outputs) != 2 or contract.outputs[0].display_name != "SV_Target"
            or contract.outputs[0].value_type != "float4" or contract.outputs[1].display_name != "SV_Target1"
            or contract.outputs[1].value_type not in ("float", "float4")):
        raise ShaderGraphError("Unexpected water render targets.")
    instanced = "Instancing" in program.name
    scene = "PrecalcLighting" not in program.name
    if (contract.resource("DynamicTransparentHDR") is not None) != scene:
        raise ShaderGraphError("Scene color binding disagrees with the pass.")
    if program.blend_state.render_targets[0].source_blend != ("one" if scene else "source-alpha"):
        raise ShaderGraphError("Unexpected source blend.")
    for name in (("ColorMap", "DynamicTransparentHDR") if scene else ("ColorMap",)):
        item = contract.resource(name)
        if item is None or item.dimension != "texture2d" or item.input_type != "texture":
            raise ShaderGraphError(f"Missing 2D texture {name}.")
    for name in (("AutomaticWrap", "BilinearWrap") if scene else ("AutomaticWrap",)):
        item = contract.resource(name)
        if item is None or item.input_type != "sampler":
            raise ShaderGraphError(f"Missing sampler {name}.")

    def field(buffer, name, kind):
        block = contract.buffer(buffer)
        item = block and next((v for v in block.variables if v.name == name), None)
        if not item or item.graph_type != kind:
            raise ShaderGraphError(f"Expected {kind} {buffer}.{name}.")
        return item

    field("PrimitiveMeshEmitterCB", "cbPrimMeshEmitterTimer", "float")
    if scene:
        field("SceneInfo", "screenInverseSize", "float2")
    instances = contract.resource("UserMaterialInstances")
    if instanced:
        index = next((i for i, f in enumerate(contract.inputs) if f.display_name == "NOINTERPOLATOR0"
                      and f.value_type == "float" and f.interpolation == "constant"), None)
        if (index is None or instances is None or instances.input_type != "byte-address-buffer"
                or contract.buffer("UserMaterial") or not _instance_address(disassemble_dxil(bytecode), index, stride, offset)):
            raise ShaderGraphError("Cannot verify the UserMaterialInstances index, stride and ColorParam offset.")
    elif (instances or field("UserMaterial", "ColorParam", "float4").byte_offset != offset
          or contract.buffer("UserMaterial").byte_size != stride):
        raise ShaderGraphError("Inconsistent UserMaterial layout.")


def water_passes(document, project):
    stride, offset = water_layout(document)
    listed = set(material_program_routes(document, project))
    rows = []
    for target in document.sdf.targets:
        for program in target.programs:
            shader = program.shader("pixel")
            if (not shader or not shader.present or "ZPrePass" in program.name
                    or program.blend_state.render_targets[0].destination_blend != "inverse-source-alpha"):
                continue
            key = target.index, program.program_index, "pixel"
            try:
                if shader.binary_format != "dxbc-container":
                    raise ShaderGraphError("This template requires DXIL.")
                code = shader_bytes(shader)
                base = material_program_contract(document, *key, allow_unreflected_material_fields=True)
                contract = implementation_contract(base, code)
                _check_pass(program, contract, code, stride, offset)
                early = implementation_execution(code).early_depth_stencil
                rows.append(WaterPass(key, program.name, key in listed, contract, early))
            except ValueError as exc:
                rows.append(WaterPass(key, program.name, key in listed, error=str(exc)))
    if not rows:
        raise ShaderGraphError("No transparent water passes found.")
    return tuple(rows)


def binding_changes(project, rows, layout):
    previous = project.hlsl_function
    if previous is None:
        return ()
    changes = []
    old_layout = previous.stride, previous.color_offset
    if old_layout != layout:
        changes.append(f"Instance stride / ColorParam offset: {old_layout} → {layout}")
    by_route = {row.route: row for row in rows}
    for route, item in implementation_routes(project).items():
        row = by_route.get(route)
        if row is None or row.error:
            changes.append(f"{route}: {row.error if row else 'no longer available'}")
            continue
        # A different function may consume fewer input components without changing their declarations.
        masks = {f.key: f.read_write_mask for f in item.contract.inputs}
        normalized = replace(row.contract, inputs=tuple(
            replace(f, read_write_mask=masks.get(f.key, f.read_write_mask)) for f in row.contract.inputs))
        if normalized.fingerprint != item.contract.fingerprint:
            changes.append(f"{row.name} {route[:2]}: renderer interface changed")
    return tuple(changes)


def water_project(document, project, source=DEFAULT_SOURCE, *, selected=None, rebind=False):
    layout = water_layout(document)
    function = RiseWaterFunction(source, *layout)
    rows = water_passes(document, project)
    if not rebind and (changes := binding_changes(project, rows, layout)):
        raise ShaderGraphError(f"{changes[0]}. Rebind to the current template before editing.")
    wanted = {row.route for row in rows} if selected is None else set(selected)
    if not wanted or wanted.difference(row.route for row in rows):
        raise ShaderGraphError("Select existing transparent water passes.")
    groups, routes = {}, []
    for row in rows:
        if row.route not in wanted:
            continue
        if row.error:
            raise ShaderGraphError(f"{row.name} {row.route}: {row.error}")
        routes.append((*row.route, row.name))
        groups.setdefault((row.contract.fingerprint, row.early_depth), []).append(row)
    bodies = [MaterialProgramImplementation(group[0].name, tuple(r.route for r in group), group[0].contract,
              ShaderGraph("pixel", group[0].contract.fingerprint), mode="function") for group in groups.values()]
    textures = [MaterialTextureDefinition("water:" + name, name, source_name=name) for name in TEXTURES]
    return replace(project, graph=ShaderGraph("material", ""), domain="implementation",
                   source_material_model="authored.rise-water", implementations=bodies,
                   renderer_template_routes=routes, textures=textures, source_texture_names=list(TEXTURES),
                   hlsl_function=function, _prepare_semantics=None)


def validate_water_project(document, project):
    layout = water_layout(document)
    if (tuple(project.source_texture_names) != TEXTURES
            or tuple(t.name for t in project.textures) != TEXTURES
            or any(t.source_name != t.name or t.dimension != "texture2d" for t in project.textures)):
        raise ShaderGraphError("The water template requires its original 2D texture slots.")
    candidates = water_passes(document, project)
    if changes := binding_changes(project, candidates, layout):
        raise ShaderGraphError(f"{changes[0]}. Rebind to the current template before building.")
