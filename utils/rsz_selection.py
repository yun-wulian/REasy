"""Resolve the active game's registry, keeping user choices separate from runtime paths."""
from pathlib import Path

from ui.project_manager.rsz_jsons import DEFAULT_RSZ_JSONS, find_default_rsz_json_path, registry_choices
from utils.app_paths import application_root
from utils.rsz_bundle import registry_path

PRESET = 'builtin:'


def _legacy_choice(path, game):
    if not isinstance(path, str) or not path.strip():
        return ''
    path = path.strip()
    candidate = Path(path)
    root = application_root()
    standard = candidate.name.casefold() == DEFAULT_RSZ_JSONS.get(game, '').casefold()
    if standard and (not candidate.is_file() or candidate.resolve().parent in
                     (root.resolve(), (root / 'resources/data/dumps').resolve())):
        return ''
    if not candidate.is_file() and any(candidate.name == name for _, _, name in registry_choices()):
        return PRESET + candidate.name
    return path


def preferences(settings):
    if 'rsz_json_overrides' in settings:
        return dict(settings['rsz_json_overrides'])
    game = settings.get('game_version', 'RE4')
    value = _legacy_choice(settings.get('rcol_json_path', ''), game)
    return {game: value} if value else {}


def project_registry(folder, game, configured):
    if not isinstance(configured, str) or not configured.strip():
        return ''
    path = Path(folder) / configured.strip()
    choice = _legacy_choice(str(path.resolve()), game)
    return choice if choice.startswith(PRESET) or path.is_file() else ''


def resolve_choice(game, choice):
    if choice:
        if choice.startswith(PRESET):
            path = registry_path(application_root(), choice[len(PRESET):])
            return str(path) if path else ''
        return choice
    path = find_default_rsz_json_path(game, application_root())
    return str(path) if path else ''


def select_registry(settings, game, project_choice=''):
    overrides = preferences(settings)
    choice = overrides.get(game, '') or project_choice
    path = resolve_choice(game, choice)
    if path != settings.get('rcol_json_path', ''):
        settings['enum_prompt_checked_json_path'] = ''
    settings.update(game_version=game, rsz_json_overrides=overrides, rsz_json_auto=not choice,
                    rcol_json_path=path, _project_registry=project_choice)
    return path


def persistent_settings(settings):
    # Auto paths, project overrides and extracted archive locations are session state.
    saved = dict(settings)
    saved.pop('_project_registry', None)
    saved.pop('rsz_json_auto', None)
    if 'rsz_json_overrides' in saved:
        manual = saved['rsz_json_overrides'].get(saved.get('game_version'), '')
        saved['rcol_json_path'] = '' if manual.startswith(PRESET) else manual
        if not saved['rcol_json_path']:
            saved['enum_prompt_checked_json_path'] = ''
    return saved
