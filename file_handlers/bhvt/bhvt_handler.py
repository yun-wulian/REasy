"""See docs/internals/bhvt-editor.md."""

from __future__ import annotations

from file_handlers.base_handler import DocumentHandler

from .files import MAGICS
lazy from utils.registry_manager import RegistryManager
lazy from .document import BhvtDocument
lazy from .editor import BhvtEditor
lazy from .rsz_blocks import RszBlocks


class BhvtHandler(DocumentHandler):
    @staticmethod
    def needs_json_path() -> bool:
        return True

    def __init__(self):
        super().__init__()
        self.document: BhvtDocument | None = None

    @classmethod
    def can_handle(cls, data: bytes) -> bool:
        return any(data[at:at + 4] == magic for at, magic in MAGICS)

    def read(self, data: bytes) -> None:
        from utils.rsz_game import infer_registry_game
        settings = self.registry_settings
        registry = RegistryManager.instance().get_registry(settings.get("rcol_json_path"))
        if registry is None and settings.get("rcol_json_path"):
            raise ValueError(f"Cannot load RSZ registry: {settings['rcol_json_path']}")
        game = settings.get("game_version", "RE4")
        if infer_registry_game(settings.get("rcol_json_path") or "") == "MHRise":
            game = "MHRise"
        blocks = RszBlocks(registry, game, self.filepath)
        self.document = BhvtDocument.read(data, self.filepath, blocks, self)
        self._saved_source = bytes(data)
        self.modified = False

    def create_viewer(self):
        editor = BhvtEditor(self.document, self)
        editor.modified_changed.connect(self._set_modified)
        return editor
