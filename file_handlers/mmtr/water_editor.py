"""Shared HLSL function editor for Rise transparent water variants."""

from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from file_handlers.sdf.shader_graph_editor import show_status
from services.file_io import write_files_atomically
from ui.styles import set_style_role
from .material_implementation import implementation_routes
from .material_project import build_material_project
from .rise_water import DEFAULT_SOURCE, RiseWaterFunction, binding_changes, water_layout, water_passes, water_project


class WaterFunctionDialog(QDialog):
    def __init__(self, project, document, parent=None):
        super().__init__(parent)
        self.project = project
        self.document = document
        self.layout_values = water_layout(document)
        self.rows = water_passes(document, project)
        self.setWindowTitle(self.tr("Rise · Env_Water · HLSL Function"))
        self.resize(1200, 760)
        root = QVBoxLayout(self)
        note = QLabel(self.tr(
            "Saving replaces the material graph and overrides with the selected pixel passes. "
            "Lighting, alpha and auxiliary output are experimental. Other stages keep their original code."))
        note.setWordWrap(True)
        set_style_role(note, banner="warning")
        root.addWidget(note)
        changes = binding_changes(project, self.rows, self.layout_values)
        self.rebind = QCheckBox(self.tr("Rebind to this template"))
        if changes:
            self.rebind.setText(self.tr("Rebind to this template ({count} changes) · {first}").format(
                count=len(changes), first=changes[0]))
            self.rebind.setToolTip("\n".join(changes))
        self.rebind.setVisible(bool(changes))
        root.addWidget(self.rebind)
        bar = QHBoxLayout()
        for text, slot in ((self.tr("Open HLSL…"), self.open_source), (self.tr("Save HLSL…"), self.save_source),
                           (self.tr("Check selected"), self.check)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            bar.addWidget(button)
        self.summary = QLabel()
        bar.addStretch()
        bar.addWidget(self.summary)
        root.addLayout(bar)
        split = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([self.tr("Pixel passes"), self.tr("Target"), self.tr("In project")])
        self.tree.setColumnWidth(0, 365)
        self.tree.setColumnWidth(1, 65)
        split.addWidget(self.tree)
        self.tabs = QTabWidget()
        self.source = QPlainTextEdit()
        self.preview = QPlainTextEdit()
        for editor in (self.source, self.preview):
            editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            set_style_role(editor, mono=True)
        self.preview.setReadOnly(True)
        self.tabs.addTab(self.source, "ShadeColor.hlsl")
        self.tabs.addTab(self.preview, self.tr("Generated HLSL"))
        split.addWidget(self.tabs)
        split.setSizes([530, 650])
        root.addWidget(split, 1)
        self.inputs = QLabel(self.tr(
            "ColorMap × ColorParam · UV from INTERPOLATOR3 · cbPrimMeshEmitterTimer (units unverified) · "
            "NOINTERPOLATOR0 for instances · DynamicTransparentHDR where available"))
        self.inputs.setWordWrap(True)
        root.addWidget(self.inputs)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        previous = project.hlsl_function
        self.source.setPlainText(previous.source if previous else DEFAULT_SOURCE)
        owners = implementation_routes(project) if previous else {}
        self.items = []
        groups = {}
        for row in self.rows:
            contract = row.contract
            if row.error:
                label = self.tr("Unavailable")
            else:
                label = " · ".join((contract.target,
                    self.tr("Instances") if contract.resource("UserMaterialInstances") else self.tr("Standard"),
                    self.tr("Scene color") if contract.resource("DynamicTransparentHDR") else self.tr("Precalculated")))
            if label not in groups:
                group = groups[label] = QTreeWidgetItem(self.tree, [label])
                group.setFlags(group.flags() | Qt.ItemFlag.ItemIsAutoTristate)
                group.setExpanded(True)
            target, index, _ = row.route
            item = QTreeWidgetItem(groups[label], [row.name, f"{target}:{index}", "✓" if row.listed else ""])
            item.setData(0, Qt.ItemDataRole.UserRole, len(self.items))
            self.items.append(item)
            if row.error:
                item.setToolTip(0, row.error)
                item.setDisabled(True)
            else:
                selected = not previous or row.route in owners
                item.setCheckState(0, Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.tree.setCurrentItem(self.items[0])
        self.tree.itemChanged.connect(self.refresh)
        self.tree.currentItemChanged.connect(self.refresh)
        self.tabs.currentChanged.connect(self.refresh)
        self.source.textChanged.connect(self.refresh)
        self.refresh()

    def selected(self):
        return [row.route for item, row in zip(self.items, self.rows)
                if not row.error and item.checkState(0) == Qt.CheckState.Checked]

    def refresh(self, *_):
        errors = [f"{row.name} {row.route[:2]}: {row.error}" for row in self.rows if row.error]
        self.summary.setText(self.tr("{selected}/{total} selected · {listed} in project · {bad} unavailable").format(
            selected=len(self.selected()), total=len(self.rows), listed=sum(row.listed for row in self.rows),
            bad=len(errors)))
        show_status(self.status, errors[0] if errors else "", "danger" if errors else "")
        if self.tabs.currentWidget() != self.preview:
            return
        item = self.tree.currentItem()
        if item and item.childCount():
            item = item.child(0)
        if not item:
            return
        row = self.rows[item.data(0, Qt.ItemDataRole.UserRole)]
        try:
            function = RiseWaterFunction(self.source.toPlainText(), *self.layout_values)
            self.preview.setPlainText(row.error or function.generate(row.contract, early_depth_stencil=row.early_depth))
        except ValueError as exc:
            self.preview.setPlainText(str(exc))

    def open_source(self):
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Open function"), "", "HLSL (*.hlsl)")
        if path:
            try:
                self.source.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
                self.tabs.setCurrentWidget(self.source)
            except (OSError, UnicodeError) as exc:
                show_status(self.status, str(exc), "danger")

    def save_source(self):
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Save function"), "ShadeColor.hlsl", "HLSL (*.hlsl)")
        if path:
            try:
                write_files_atomically({path: self.source.toPlainText().encode()})
            except OSError as exc:
                show_status(self.status, str(exc), "danger")

    def check(self):
        try:
            candidate = water_project(self.document, self.project, self.source.toPlainText(),
                                      selected=self.selected(), rebind=self.rebind.isChecked())
            build = build_material_project(candidate, self.document)
        except ValueError as exc:
            message = (getattr(exc, "technical_details", "") or str(exc)).rstrip("\0")
            hit = re.search(r"ShadeColor\.hlsl:(\d+):(\d+)", message)
            if hit:
                self.tabs.setCurrentWidget(self.source)
                block = self.source.document().findBlockByNumber(int(hit[1]) - 1)
                if block.isValid():
                    cursor = self.source.textCursor()
                    cursor.setPosition(block.position() + min(int(hit[2]) - 1, len(block.text())))
                    self.source.setTextCursor(cursor)
                    self.source.setFocus()
            show_status(self.status, message, "danger")
            return None
        show_status(self.status, self.tr("Verified {count} passes · {groups} compiled interfaces").format(
            count=len(build.replacements), groups=build.compiled_contracts), "success")
        return candidate

    def accept(self):
        project = self.check()
        if project is not None:
            self.project = project
            super().accept()
