"""Full pixel-shader entry points using a reflected renderer interface."""

from __future__ import annotations

from dataclasses import replace

from file_handlers.sdf.hlsl_contract import contract_cbuffer, contract_structures, resource_declaration
from file_handlers.sdf.shader_graph import ShaderGraph, ShaderGraphError, signature_declaration, signature_member


def source_project(document, project):
    """Keep only explicitly authored HLSL routes and the native material interface."""
    from .material_implementation import implementation_routes

    if not project.implementations or any(item.mode != "hlsl" for item in project.implementations):
        raise ShaderGraphError("Provide full HLSL for each override before switching to HLSL only.")
    routes = [(*route, document.sdf.targets[route[0]].programs[route[1]].name)
              for route in implementation_routes(project)]
    return replace(project, graph=ShaderGraph("material", ""), domain="implementation",
                   source_material_model="authored.hlsl", renderer_template_routes=routes,
                   _prepare_semantics=None)


def pixel_source(contract, *, early_depth_stencil=False, functions="", body=""):
    if contract.stage != "pixel" or not contract.outputs:
        raise ShaderGraphError("A pixel shader with render targets is required.")
    parts = [contract_structures(*contract.constant_buffers, *contract.structured_buffers)]
    for buffer in contract.constant_buffers:
        block, _ = contract_cbuffer(buffer, lambda _buffer, field: field.name)
        parts.append(block)
    for resource in contract.resources:
        if resource.register_class != "b":
            parts.append(resource_declaration(resource, contract.structured_buffer(resource.name)))
    for prefix, fields in (("Input", contract.inputs), ("Output", contract.outputs)):
        if fields:
            parts.extend((f"struct {prefix}", "{"))
            parts.extend(signature_declaration(field, signature_member(prefix, field)) for field in fields)
            parts.append("};")
    if functions:
        parts.append(functions)
    if early_depth_stencil:
        parts.append("[earlydepthstencil]")
    argument = "Input input" if contract.inputs else ""
    parts.extend((f"Output main({argument})", "{", "    Output output = (Output)0;"))
    if body:
        parts.append(body)
    else:
        for field in contract.outputs:
            parts.append(f"    output.{signature_member('Output', field)} = ({field.value_type})0;")
    parts.extend(("    return output;", "}", ""))
    return "\n".join(parts)
