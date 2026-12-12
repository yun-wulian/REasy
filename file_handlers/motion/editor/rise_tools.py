"""Run the Hunter codecs on a snapshot and commit one slot to the visual document."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QMenu, QMessageBox, QSpinBox, QToolButton)

from file_handlers.document_commands import ReplaceContents
from ui.background_jobs import run_job
from ui.editor_widgets import tool_button
from ..document import read_file, write_file
from ..mhr.codec import MHR_MOTION_FORMAT_CODEC as RISE
from ..mhr.editing import next_motion_id
from ..mhr.importing import import_motion, verify_native_contract
from ..model import Motion, MotionListEntry
from ..preview.mhr_assets import MhrPreviewAssets, preview_context, weapon_family
from ..preview.mhr_bake_dialog import MotionBakeDialog


def prepare_slot(target, motion_id, *, segments=None, sources=None, donor=None, source_id=None,
                 assets=None, replace_existing=False, **options):
    """Work on an isolated native model. No QObject or live document is mutated here."""
    rig = None
    if donor is None and sources is None:
        from ..mhr.bake import bake_segments
        result, _ = bake_segments(target, segments, motion_id, replace_existing=True, **options)
    else:
        from ..wilds.bake import bake_lmt_segments, bake_wilds_segments
        family = weapon_family(target.name)
        if not family or not target.name.lower().startswith("plw_"):
            raise ValueError("Select a Rise player motion list for cross-game import.")
        _, rig = assets.mesh("player/mod/m/bone/m_shadow.mesh.2109148288")
        hold = target
        if target.name.lower() != f"plw_{family}_100":
            path = f"player/mot/plw_{family}_100.motlist.528"
            hold = RISE.parse(assets.resource(path)[1], label=path)
        options.update(family=family, replace_existing=replace_existing)
        if sources is not None:
            result, _ = bake_lmt_segments(target, sources, segments, rig, hold, motion_id, **options)
        elif segments is not None:
            result, _ = bake_wilds_segments(target, donor, segments, rig, hold, motion_id, **options)
        else:
            slot, = (s for s in donor.slots if s.motion_id == source_id and s.payload)
            result = import_motion(target, slot.payload.value, rig, hold, motion_id,
                                   source_overrides=slot.overrides, **options)
    root = read_file(RISE.write(result))
    entry, = (e for e in root.entries if e.motion_id == motion_id)
    if not isinstance(entry.item, Motion):
        raise ValueError("The operation did not produce an embedded motion.")
    return entry, rig


def commit_slot(document, entry, rig, text):
    root = document.root
    old = next((e for e in root.entries if e.motion_id == entry.motion_id), None)
    if old and isinstance(old.item, Motion) and old.item.skeleton and not entry.item.skeleton:
        if rig is not None:
            raise ValueError("Choose a destination that does not own the shared skeleton.")
        # Splitting a native alias can move the skeleton to a later slot.
        entry.item.skeleton = old.item.skeleton
    entries = [old for old in root.entries if old.motion_id != entry.motion_id]
    entries.append(entry)
    entries.sort(key=lambda e: e.motion_id)
    data = write_file(replace(root, entries=entries))
    reopened = RISE.parse(data)
    if RISE.write(reopened) != data or write_file(read_file(data)) != data:
        raise ValueError("The edited list cannot be reopened identically by both editors.")
    if rig is not None:
        slot, = (s for s in reopened.slots if s.motion_id == entry.motion_id)
        verify_native_contract(reopened, entry.motion_id, slot.payload.value, rig)
    document.push(ReplaceContents(document, root, "entries", entries, text))


def _wilds_selection(editor, target, selected, source, bake):
    dialog = QDialog(editor)
    dialog.setWindowTitle(editor.tr("Bake Wilds segments") if bake else editor.tr("Import Wilds motion"))
    form = QFormLayout(dialog)
    motion = QComboBox(dialog)
    for slot in source.slots:
        if slot.payload:
            motion.addItem(f"{slot.motion_id}: {slot.payload.value.name}", slot.motion_id)
    if not motion.count():
        raise ValueError("The selected list contains no embedded motions.")
    form.addRow(editor.tr("Source motion"), motion)
    mode = QComboBox(dialog)
    mode.addItem(editor.tr("Append"), False)
    if selected is not None:
        mode.addItem(editor.tr("Replace selected motion"), True)
    form.addRow(editor.tr("Destination"), mode)
    target_id = QSpinBox(dialog)
    target_id.setRange(0, 65535)
    target_id.setValue(next_motion_id(target))
    def changed():
        target_id.setEnabled(not mode.currentData())
        target_id.setValue(selected if mode.currentData() else next_motion_id(target))
    mode.currentIndexChanged.connect(changed)
    form.addRow(editor.tr("Motion ID"), target_id)
    events = QComboBox(dialog)
    events.addItem(editor.tr("Transfer hand switches"), "weapon-hold")
    events.addItem(editor.tr("Use idle hold"), "none")
    form.addRow(editor.tr("Events"), events)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    try:
        if dialog.exec():
            return target_id.value(), dict(donor=source, source_id=motion.currentData(),
                                           replace_existing=mode.currentData(), events=events.currentData())
    finally:
        dialog.deleteLater()


def _run(editor, mode, title):
    from ..preview.lmt_bake_dialog import LmtBakeDialog, load_lmt_source
    from ..wilds.codec import WILDS_MOTION_FORMAT_CODECS
    doc = editor.document
    row = editor.state.current
    while row is not None and not isinstance(row, MotionListEntry):
        row = doc.parent(row)
    selected = row.motion_id if row and isinstance(row.item, Motion) else None
    if mode == "local" and selected is None:
        raise ValueError(editor.tr("Select an embedded animation to replace."))
    if mode != "local":
        pattern = "LMT (*.lmt)" if mode == "lmt" else "Wilds (*.motlist.992 *.motlist.1296)"
        path, _ = QFileDialog.getOpenFileName(editor, title, "", pattern)
        if not path:
            return
    editor.transport.stop()
    snapshot = doc.write()
    target = RISE.parse(snapshot)
    assets = MhrPreviewAssets(preview_context(editor.handler)) if mode != "local" else None

    def commit(mid, **options):
        entry, rig = run_job(editor, title, lambda *_: prepare_slot(target, mid, assets=assets, **options),
                             status=title)
        if doc.write() != snapshot:
            raise ValueError(editor.tr("The target changed. Reopen the operation to use the latest edits."))
        commit_slot(doc, entry, rig, title)
        editor.state.select([entry])

    if mode == "local":
        dialog = MotionBakeDialog(target, selected, lambda segments, **kw: commit(
            selected, segments=segments, **kw), editor)
    elif mode == "lmt":
        path, source = load_lmt_source(path)
        dialog = LmtBakeDialog(target, selected if selected is not None else next_motion_id(target), path,
                               source, lambda sources, segments, mid, **kw: commit(
                                   mid, sources=sources, segments=segments, **kw), editor)
    else:
        raw = Path(path).read_bytes()
        codec = next((c for c in WILDS_MOTION_FORMAT_CODECS if c.matches(raw)), None)
        if codec is None:
            raise ValueError(editor.tr("Select a Wilds .992 or .1296 motion list."))
        donor = run_job(editor, title, lambda *_: codec.parse(raw, label=path), status=title)
        choice = _wilds_selection(editor, target, selected, donor, mode == "segments")
        if not choice:
            return
        mid, options = choice
        if mode == "import":
            commit(mid, **options)
            return
        dialog = MotionBakeDialog(donor, options["source_id"], lambda segments, **kw: commit(
            mid, segments=segments, **options, **kw), editor)
        dialog.setWindowTitle(title)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()


def rise_menu(editor):
    button = tool_button("import", editor.tr("Rise motion tools"), text=editor.tr("Rise"))
    menu = QMenu(button)
    button.setMenu(menu)
    button.setPopupMode(QToolButton.InstantPopup)
    for key, text in (("local", "Bake Rise segments…"), ("import", "Import Wilds motion…"),
                      ("segments", "Bake Wilds segments…"), ("lmt", "Bake LMT segments…")):
        menu.addAction(editor.tr(text)).setData(key)

    def activate(action):
        try:
            _run(editor, action.data(), action.text())
        except (ValueError, OSError, RuntimeError) as exc:
            QMessageBox.warning(editor, action.text(), str(exc))
    menu.triggered.connect(activate)
    return button
