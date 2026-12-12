from __future__ import annotations

from pathlib import Path
from utils.app_paths import application_root
from utils import rsz_bundle


DEFAULT_RSZ_JSONS: dict[str, str] = {
    "DD2": "rszdd2.json",
    "DMC5": "rszdmc5.json",
    "MHRise": "rszmhrise.json",
    "MHST3": "rszmhst3.json",
    "MHWilds": "rszmhwilds.json",
    "MHWA": "rszmhwa.json",
    "O2": "rszo2.json",
    "OnimushaWOTS": "rszoniwots.json",
    "Pragmata": "rszpragmata.json",
    "RE2RT": "rszre2rt.json",
    "RE2": "rszre2.json",
    "RE3RT": "rszre3rt.json",
    "RE3": "rszre3.json",
    "RE4": "rszre4.json",
    "RE7RT": "rszre7rt.json",
    "RE7": "rszre7.json",
    "RE8": "rszre8.json",
    "SF6": "rszsf6.json",
    "RE9": "rszre9.json",
    "REResistance": "rszreresistance.json",
    "KunitsuGami": "rszkunitsugami.json",
    "DRDR": "rszdrdr.json",
}


def registry_choices():
    """Explicit build choices; a beta registry does not replace retail defaults."""
    entries = [(game, game, filename) for game, filename in DEFAULT_RSZ_JSONS.items()]
    entries.append(('MHWilds OBT', 'MHWilds', 'rszmhwilds_obt.json'))
    root = application_root()
    return [(label, game, filename) for label, game, filename in sorted(entries)
            if rsz_bundle.available(root, filename)]


def builtin_rsz_json_presets():
    return [(label, game, rsz_bundle.registry_path(application_root(), name))
            for label, game, name in registry_choices()]


def find_default_rsz_json_path(game: str | None, base_dir: Path) -> Path | None:
    key = (game or '').strip().casefold()
    name = next((file for title, file in DEFAULT_RSZ_JSONS.items() if title.casefold() == key), None)
    return rsz_bundle.registry_path(Path(base_dir), name) if name else None


def resolve_rsz_json_path(
    project_dir: Path | str,
    game: str | None,
    base_dir: Path,
    configured_path: object = None,
) -> Path | None:
    if isinstance(configured_path, str) and configured_path.strip():
        candidate = Path(configured_path.strip())
        if not candidate.is_absolute():
            candidate = Path(project_dir) / candidate
        if candidate.is_file():
            return candidate.resolve()

    default_path = find_default_rsz_json_path(game, base_dir)
    return default_path.resolve() if default_path else None
