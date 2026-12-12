lazy from utils.app_paths import application_root
from utils.registry_manager import RegistryManager
lazy import ui.project_manager.rsz_jsons as rsz_jsons


def default_rsz_json_path(game: str):
    return rsz_jsons.find_default_rsz_json_path(game, application_root())


def game_type_registry(game: str):
    path = default_rsz_json_path(game)
    return RegistryManager.instance().get_registry(str(path)) if path else None
