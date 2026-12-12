from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

lazy import numpy as np

lazy from file_handlers.mmtr.draw_rules import MESH_DECAL_RECEIVE


@dataclass(slots=True)
class SceneDrawBatch:
    indices: np.ndarray
    material_name: str = ""
    part_index: int | None = None
    alpha_test: bool = False
    transparent: bool = False
    # (LOD, number in ``mesh_lod_parts`` order) of the main geometry submesh; None for other batches.
    submesh: tuple[int, int] | None = None
    # Submeshes from ``submesh`` the batch draws: a meshlet run (``meshlet_runs``) holds more than one.
    submeshes: int = 1


@dataclass(slots=True)
class SceneDrawMesh:
    key: str
    vertices: np.ndarray
    indices: np.ndarray
    color: tuple[float, float, float] | tuple[float, float, float, float]
    force_solid: bool = False
    ignore_highlight_filter: bool = False
    normals: np.ndarray | None = None
    tangents: np.ndarray | None = None
    uvs: np.ndarray | None = None
    uv1: np.ndarray | None = None
    uv2: np.ndarray | None = None
    colors: np.ndarray | None = None
    # Skin influences (n x k): bone remap entries and weights.
    bones: np.ndarray | None = None
    weights: np.ndarray | None = None
    material_name: str = ""
    batches: list[SceneDrawBatch] = field(default_factory=list)
    transform_matrix: np.ndarray | None = None
    bounds_minimum: np.ndarray | None = None
    bounds_maximum: np.ndarray | None = None
    # Whether the recalculated normals leave the edges' out (``via.render.Mesh``'s ``NREdgeExcluded``).
    edge_excluded: bool = False
    decal_receive: tuple[str, str | None] = MESH_DECAL_RECEIVE
    # ``via.render.Mesh``'s ``TransparentBias``; 0 is its default.
    transparent_bias: float = 0.0
    # One of ``stmesh_file.PLACEMENTS``.
    speedtree_placement: str | None = None
    blend_normal: bool = True
    chain_flags: tuple[bool, bool] = (True, False)
    draw_state: Mapping[str, object] | None = None
    lod_parent_mesh: bool = False


@dataclass(frozen=True, slots=True)
class SceneSkinningBinding:
    """Immutable bind-pose vertex data for a renderer skinning backend."""

    positions: np.ndarray
    normals: np.ndarray | None
    joint_indices: np.ndarray
    weights: np.ndarray

    def __post_init__(self) -> None:
        positions = np.ascontiguousarray(
            self.positions,
            dtype=np.float32,
        ).reshape(-1, 3)
        normals = (
            np.ascontiguousarray(self.normals, dtype=np.float32).reshape(-1, 3)
            if self.normals is not None
            else None
        )
        joints = np.ascontiguousarray(self.joint_indices, dtype=np.uint16)
        weights = np.ascontiguousarray(self.weights, dtype=np.float32)
        if joints.ndim != 2 or weights.shape != joints.shape:
            raise ValueError(
                "skin joint indices and weights must have the same 2D layout"
            )
        if not len(positions):
            raise ValueError("skinning data has no vertices")
        if len(positions) != len(joints):
            raise ValueError(
                "skin influences must match the bind-pose vertex count"
            )
        if normals is not None and len(normals) != len(positions):
            raise ValueError(
                "bind-pose normals must match the vertex count"
            )
        if joints.shape[1] < 1:
            raise ValueError("skinned vertices need at least one influence")
        if not np.isfinite(positions).all() or not np.isfinite(weights).all():
            raise ValueError("skinning data contains a non-finite value")
        if normals is not None and not np.isfinite(normals).all():
            raise ValueError("skinning normals contain a non-finite value")
        if np.any(weights < 0.0) or np.any(np.sum(weights, axis=1) <= 0.0):
            raise ValueError(
                "every skinned vertex must have positive influence weight"
            )
        object.__setattr__(self, "positions", positions)
        object.__setattr__(self, "normals", normals)
        object.__setattr__(self, "joint_indices", joints)
        object.__setattr__(self, "weights", weights)

    @property
    def group_count(self) -> int:
        return (self.joint_indices.shape[1] + 3) // 4
