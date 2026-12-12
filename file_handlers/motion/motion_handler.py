from __future__ import annotations

from file_handlers.base_handler import DocumentHandler

lazy from .document import MotionDocument
lazy from .editor import MotionEditor

MAGICS = (b"mot ", b"mlst", b"mtre", b"mpck")


class MotionHandler(DocumentHandler):
    def __init__(self):
        super().__init__()
        self.document: MotionDocument | None = None

    @classmethod
    def can_handle(cls, data: bytes) -> bool:
        return data[4:8] in MAGICS

    def read(self, data: bytes) -> None:
        game = self.app.settings["game_version"]
        if data[4:8] == b"mlst" and int.from_bytes(data[:4], "little") == 528:
            game = "MHRise"
        self.document = MotionDocument.read(data, self, game)
        self.document.modified_changed.connect(self._set_modified)
        self.modified = False

    def create_viewer(self):
        return MotionEditor(self)
