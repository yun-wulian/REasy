"""Bundled Rise authoring resources; callers can supply their own registries."""
from pathlib import Path

from file_handlers.rsz.game_registry import default_rsz_json_path

MHR_REGISTRY = default_rsz_json_path('MHRise') or Path(__file__).resolve().parents[2] / 'resources/data/dumps/rszmhrise.json'
