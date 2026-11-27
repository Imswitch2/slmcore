from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping,Sequence

from qtpy import QtCore,QtGui,QtWidgets


def exec_dialog(dialog) -> int:
    return dialog.exec_() if hasattr(dialog,"exec_") else dialog.exec()


def confirm_destructive_change(parent,title: str,message: str) -> bool:
    result = QtWidgets.QMessageBox.question(
        parent,title,str(message),
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel,
        QtWidgets.QMessageBox.Cancel,
    )
    return result == QtWidgets.QMessageBox.Yes


@dataclass(frozen=True)
class ConfigSaveDecision:
    name: str
    info: str
    restore_paths: tuple[tuple[str,tuple[str,...]],...] = ()
    restore_overrides: tuple[tuple[str,tuple[str,...]],...] = ()


def _add_change_review(layout, report, parent):
    """Review live-state changes with a single prominent protected warning.

    CGH target and feedback changes remain review-only: this dialog does not
    become an editing interface or expose raw feedback matrices.
    """
    selections = []
    if report is None:
        return selections

    protected = [change for change in report.changes if change.category == "protected"]
    choices = [change for change in protected
               if change.path is not None
               and change.group not in ("CGH target", "CGH feedback")
               and (change.can_restore or change.temporary)]
    if protected:
        warning = QtWidgets.QWidget(parent)
        warning_layout = QtWidgets.QVBoxLayout(warning)
        warning_layout.setContentsMargins(4, 4, 4, 6)
        warning_title = QtWidgets.QLabel("⚠ Protected parameters have changed",warning)
        warning_title.setObjectName("protectedChangesWarning")
        warning_title.setStyleSheet("color: #d97706; font-weight: bold;")
        warning_layout.addWidget(warning_title)
        explanation = QtWidgets.QLabel(warning)
        explanation.setWordWrap(True)
        warning_layout.addWidget(explanation)
        for change in choices:
            section_name = change.section_title or change.section
            label = (
                f"{section_name} — {change.label}: restore {change.previous}"
                + (f" ({change.host_source})" if change.temporary else "")
            )
            checkbox = QtWidgets.QCheckBox(label,warning)
            checkbox.setChecked(bool(change.temporary))
            checkbox.setToolTip(
                "Restores this ordinary parameter in the live SLM state before saving. "
                "Other changes, including CGH corrections, remain untouched."
            )
            warning_layout.addWidget(checkbox)
            selections.append((checkbox,change))

        def update_explanation(_checked=None):
            selected = sum(checkbox.isChecked() for checkbox,_ in selections)
            remaining = len(protected) - selected
            if choices:
                explanation.setText(
                    "Select the protected values to restore before saving. "
                    f"{remaining} protected change(s) will remain in the saved configuration."
                )
            else:
                explanation.setText(
                    "These protected changes are review-only here. "
                    "You can inspect them below before deciding whether to save."
                )
        for checkbox,_change in selections:
            checkbox.toggled.connect(update_explanation)
        update_explanation()
        layout.addWidget(warning)

    title = QtWidgets.QLabel("Configuration changes")
    font = QtGui.QFont(title.font()); font.setBold(True); title.setFont(font)
    layout.addWidget(title)
    tree = QtWidgets.QTreeWidget(parent)
    tree.setHeaderLabels(("Area", "Change", "Saved", "Current"))
    tree.setRootIsDecorated(True)
    tree.setAlternatingRowColors(True)
    sections = {}
    groups = {}
    for change in report.changes:
        section = sections.get(change.section)
        if section is None:
            section = QtWidgets.QTreeWidgetItem(tree,(change.section_title or change.section,))
            sections[change.section] = section
        heading = "Temporary overrides" if change.temporary else change.group
        key = (change.section,heading)
        parent_item = groups.get(key)
        if parent_item is None:
            parent_item = QtWidgets.QTreeWidgetItem(section,(heading,))
            groups[key] = parent_item
        is_feedback = change.group == "CGH feedback"
        row = QtWidgets.QTreeWidgetItem(parent_item,(
            "Protected" if change.category == "protected" else "",
            change.label,
            "" if is_feedback else change.previous,
            "" if is_feedback else change.current,
        ))
        if change.category == "protected":
            row.setToolTip(1,"Protected setting: review before saving")
        if change.host_source:
            row.setToolTip(1,f"Temporary override from {change.host_source}")
    if report.compiled_frame_changed and not report.changes:
        QtWidgets.QTreeWidgetItem(tree,("Compiled SLM frame", "Frame changed"))
    if not report.changes and not report.compiled_frame_changed:
        QtWidgets.QTreeWidgetItem(tree,("No changes",))
    tree.expandAll()
    tree.header().setStretchLastSection(False)
    for index in range(4):
        tree.header().setSectionResizeMode(index,QtWidgets.QHeaderView.Interactive)
    tree.setMinimumHeight(175)
    layout.addWidget(tree,1)

    # Proportional initial sizing; the user can subsequently resize each column.
    def set_initial_widths():
        width = max(tree.viewport().width(), 500)
        for index,fraction in enumerate((0.22, 0.34, 0.22, 0.22)):
            tree.setColumnWidth(index,int(width*fraction))
    QtCore.QTimer.singleShot(0,set_initial_widths)
    return selections


def _selected_restores(selections):
    manual = []
    host = []
    for checkbox,change in selections:
        if checkbox.isChecked():
            target = (change.section,change.path)
            (host if change.temporary else manual).append(target)
    return tuple(manual),tuple(host)


def request_save_as(parent,existing_stems,report=None):
    while True:
        dialog = QtWidgets.QDialog(parent)
        dialog.setWindowTitle("Save SLM config as...")
        dialog.resize(680,480 if report is not None else 180)
        layout = QtWidgets.QVBoxLayout(dialog)
        form = QtWidgets.QFormLayout()
        name = QtWidgets.QLineEdit()
        info = QtWidgets.QLineEdit()
        form.addRow("Config name:",name)
        form.addRow("Config info:",info)
        layout.addLayout(form)
        selections = _add_change_review(layout,report,dialog)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if exec_dialog(dialog) != QtWidgets.QDialog.Accepted:
            return None
        value = str(name.text() or "").strip()
        if not value:
            return None
        stem = os.path.splitext(value)[0]
        if stem in set(existing_stems):
            QtWidgets.QMessageBox.critical(
                parent,"Save Config Error",
                "A configuration named '%s' already exists." % value,
            )
            continue
        manual,host = _selected_restores(selections)
        return ConfigSaveDecision(value,str(info.text() or ""),manual,host)


def request_name(parent,title: str,label: str,default: str="") -> str | None:
    value,ok = QtWidgets.QInputDialog.getText(
        parent,title,label,text=str(default or ""),
    )
    text = str(value or "").strip()
    return text if ok and text else None


def confirm_delete(parent,name: str) -> bool:
    return confirm_destructive_change(
        parent,"Delete config",
        "Are you sure you want to delete the configuration '%s'?" % name,
    )


def request_update_info(
    parent,config_name: str,changes,current_info: str="",
) -> ConfigSaveDecision | None:
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle("Update SLM config")
    dialog.resize(680,480)
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel("This will overwrite '%s'." % config_name))
    selections = _add_change_review(layout,changes,dialog)
    form = QtWidgets.QFormLayout()
    info = QtWidgets.QLineEdit(str(current_info or ""))
    form.addRow("Config info:",info)
    layout.addLayout(form)
    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
    )
    buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Update")
    buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if exec_dialog(dialog) != QtWidgets.QDialog.Accepted:
        return None
    manual,host = _selected_restores(selections)
    return ConfigSaveDecision(config_name,str(info.text() or ""),manual,host)


def show_config_inspection(parent,title: str,details: Sequence[Mapping],selected_path=None) -> None:
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(760,460)
    main = QtWidgets.QHBoxLayout(dialog)
    config_list = QtWidgets.QListWidget(); config_list.setMinimumWidth(220)
    for detail in details:
        path = detail.get("path")
        if not path:
            continue
        item = QtWidgets.QListWidgetItem(str(detail.get("name") or os.path.basename(str(path))))
        item.setData(QtCore.Qt.UserRole,dict(detail))
        item.setToolTip(str(detail.get("tooltip") or ""))
        config_list.addItem(item)
    main.addWidget(config_list,0)
    right = QtWidgets.QWidget(); layout = QtWidgets.QVBoxLayout(right)
    name = QtWidgets.QLabel(); f=QtGui.QFont(name.font()); f.setBold(True); name.setFont(f)
    created=QtWidgets.QLabel(); info=QtWidgets.QLabel(); info.setWordWrap(True)
    warnings=QtWidgets.QLabel(); warnings.setWordWrap(True); warnings.setStyleSheet("color: #a66;")
    layout.addWidget(name)
    form=QtWidgets.QFormLayout(); form.addRow("Created:",created); form.addRow("Info:",info); form.addRow("Warnings:",warnings); layout.addLayout(form)
    dump=QtWidgets.QPlainTextEdit(); dump.setReadOnly(True); layout.addWidget(dump,1)
    buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close); buttons.rejected.connect(dialog.reject); layout.addWidget(buttons)
    main.addWidget(right,1)
    def update(index):
        item=config_list.item(index)
        detail={} if item is None else (item.data(QtCore.Qt.UserRole) or {})
        path=str(detail.get("path") or "")
        name.setText(os.path.basename(path) if path else "No configs")
        created.setText(str(detail.get("created_at") or ""))
        info.setText(str(detail.get("info") or ""))
        warnings.setText(str(detail.get("warnings") or ""))
        dump.setPlainText(str(detail.get("summary") or ""))
    config_list.currentRowChanged.connect(update)
    row=0
    if selected_path:
        target=os.path.normcase(os.path.abspath(str(selected_path)))
        for i in range(config_list.count()):
            detail=config_list.item(i).data(QtCore.Qt.UserRole) or {}
            if detail.get("path") and os.path.normcase(os.path.abspath(str(detail["path"]))) == target:
                row=i; break
    if config_list.count(): config_list.setCurrentRow(row)
    else: update(-1)
    exec_dialog(dialog)
