import os
import json
from copy import deepcopy

SETTINGS_FILE = os.path.join(os.getcwd(), "settings.json")
SHORTCUT_SCHEME_VERSION = 2
LEGACY_SHORTCUT_DEFAULTS = {
    "view_prev_tab": "PgDown",
    "view_next_tab": "PgUp",
    "view_debug_console": "Ctrl+Shift+D",
}
DEFAULT_SETTINGS = {
    "rcol_json_path": "", 
    "show_debug_console": False,
    "hunter_motion_editor": False,
    "show_rsz_advanced": True,
    "game_version": "RE4",
    "backup_on_save": True,
    "ui_language": "system",
    "translation_target_language": "en",
    "tree_highlight_color": "#00aaff",
    "discord_presence": False,
    "blender_path": "",
    "projects_dir": "",
    "project_folders": [],
    "wwise_install_paths": {},
    "keyboard_shortcuts": {
        "file_open": "Ctrl+O",
        "file_save": "Ctrl+S",
        "file_save_all": "Ctrl+Alt+S",
        "file_save_as": "Ctrl+Shift+S",
        "file_reload": "Ctrl+R",
        "file_close_tab": "Ctrl+W",
        "file_reopen_closed": "Ctrl+Shift+T",
        "find_search": "Ctrl+F",
        "find_project_search": "Ctrl+Shift+F",
        "find_rsz_field_value": "Ctrl+Alt+R",
        "view_prev_tab": "Ctrl+PgUp",
        "view_next_tab": "Ctrl+PgDown",
        "view_debug_console": "Ctrl+Shift+U",
        "editor_split_right": "Ctrl+\\",
        "editor_split_down": "Ctrl+Alt+\\"
    },
    "shortcut_scheme_version": SHORTCUT_SCHEME_VERSION,
    "workbench": {
        "restore_session": True,
        "state_version": 1,
        "window_geometry": "",
        "window_state": "",
        "project_browser": {},
        "session": {},
    },
    "confirmation_prompt": True,
    "verify_rsz_crc_on_open": True,
    "save_workspace_on_close": True,
    "recently_closed_files": [],
    "test_pak_folders": [],
    "enum_prompt_checked_json_path": "",
    "renderer_texture_quality": "balanced",
    "renderer_antialiasing": True,
    "mesh_viewer_fps_limit": 60,
    "mesh_viewer_wireframe_mode": "off",
    "mesh_viewer_lighting_mode": "fixed",
    "mesh_viewer_line_width": 1.5,
    "mesh_viewer_ambient": 0.35,
    "mesh_viewer_diffuse": 0.65,
    "mesh_viewer_show_bones": False,
    "parsed_shader_cache_mb": 2048,
}


def normalize_settings(settings=None):
    """Return an independent settings dictionary with all defaults applied."""
    normalized = deepcopy(DEFAULT_SETTINGS)
    if not isinstance(settings, dict):
        settings = {}

    if "renderer_texture_quality" not in settings and settings.get("mesh_viewer_prefer_streaming_tex"):
        normalized["renderer_texture_quality"] = "high"

    for key, value in settings.items():
        if key in ("dark_mode", "last_seen_version"):
            continue
        if key == "wwise_install_paths":
            normalized[key] = (
                {
                    str(game).strip().upper(): str(path).strip()
                    for game, path in value.items()
                    if str(game).strip() and str(path).strip()
                }
                if isinstance(value, dict)
                else {}
            )
            continue
        if key == "keyboard_shortcuts" and isinstance(value, dict):
            try:
                shortcut_scheme = int(settings.get("shortcut_scheme_version", 1) or 1)
            except (TypeError, ValueError):
                shortcut_scheme = 1
            legacy_scheme = shortcut_scheme < SHORTCUT_SCHEME_VERSION
            for name, shortcut in value.items():
                if name in {"view_dark_mode", "view_ai_chat", "find_search_guid", "find_search_text",
                            "find_search_number", "find_search_hex"}:
                    continue
                if legacy_scheme and LEGACY_SHORTCUT_DEFAULTS.get(name) == shortcut:
                    shortcut = DEFAULT_SETTINGS["keyboard_shortcuts"].get(name, shortcut)
                normalized[key][name] = shortcut
        elif key == "workbench":
            if isinstance(value, dict):
                normalized[key].update(value)
        elif key == "keyboard_shortcuts":
            continue
        else:
            normalized[key] = value

    normalized["shortcut_scheme_version"] = SHORTCUT_SCHEME_VERSION
    from utils.rsz_selection import select_registry
    if "rsz_json_overrides" in normalized:
        choices = normalized["rsz_json_overrides"]
        if isinstance(choices, dict):
            normalized["rsz_json_overrides"] = {k: v.strip() for k, v in choices.items()
                                                 if isinstance(v, str) and v.strip()}
        else:
            normalized.pop("rsz_json_overrides")
    select_registry(normalized, normalized["game_version"])

    budget = normalized.get("parsed_shader_cache_mb")
    if type(budget) is not int or budget < 0:
        normalized["parsed_shader_cache_mb"] = DEFAULT_SETTINGS["parsed_shader_cache_mb"]
    return normalized


def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r") as f:
                settings = json.load(f)
            return normalize_settings(settings)
        except (IOError, json.JSONDecodeError) as e:
            print("Error loading settings:", e)
    return normalize_settings()


def save_settings(settings):
    from utils.rsz_selection import persistent_settings
    try:
        with open(SETTINGS_FILE, "w") as f:
            json.dump(persistent_settings(settings), f, indent=4)
    except IOError as e:
        print("Error saving settings:", e)


def app_settings(app):
    settings = getattr(app, "settings", None)
    return settings if isinstance(settings, dict) else None


def remember_setting(app, key, value):
    settings = app_settings(app)
    if settings is None or settings.get(key) == value:
        return
    settings[key] = value
    save_settings(settings)

