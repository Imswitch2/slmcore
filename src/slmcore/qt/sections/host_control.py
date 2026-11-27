"""Parameter-policy editor, independent of CGH state editing.

The registry catalog defines the *policy rows*. A linked host group is one
row and therefore can never receive conflicting per-member permissions.
SLM-wide policies are edited directly; section policies are opt-in customizations.
"""
from __future__ import annotations

from qtpy import QtCore, QtWidgets

from ...setup.host_control import (
    HostChangeCategory, HostParameterAccess, HostParameterPolicy,
)


ACCESS_CHOICES = (
    ("Not exposed", HostParameterAccess.NONE.value),
    ("Read only", HostParameterAccess.READ.value),
    ("Read / write", HostParameterAccess.WRITE.value),
)
CATEGORY_CHOICES = (
    ("Alignment", HostChangeCategory.ALIGNMENT.value),
    ("Normal", HostChangeCategory.NORMAL.value),
    ("Protected", HostChangeCategory.PROTECTED.value),
)


class HostControlPolicyEditor(QtWidgets.QWidget):
    """SLM-wide settings or opt-in section policies, grouped by registered item."""

    sigPoliciesChanged = QtCore.Signal()

    def __init__(self, *, catalog, policies, inherited=None, active_targets=(),
                 host_name=None, parent=None):
        super().__init__(parent)
        self._catalog = catalog
        self._host_name = (host_name or "").strip() or None
        self._inherited = None if inherited is None else dict(inherited)
        self._policies = dict(policies)
        self._rows = {}
        self._developer_eligible = {}
        self._scope_buttons = {}
        self._customized = set()
        self._active_targets = set(active_targets)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        actor = self._host_name or "an external application"
        if self._inherited is None:
            message = (
                "Classify parameter changes as Alignment, Normal or Protected, "
                f"and choose which settings {actor} can read or change directly "
                "through its controls and workflows. "
                "Sections use these SLM-wide policies unless customized."
            )
        else:
            message = (
                "This section uses the SLM-wide parameter policies by default. "
                "Choose Customize to change a parameter's protection category "
                f"or, where supported, its {actor} access."
            )
        note = QtWidgets.QLabel(message)
        note.setTextFormat(QtCore.Qt.PlainText)
        note.setWordWrap(True)
        self.description_label = note
        layout.addWidget(note)

        tree = QtWidgets.QTreeWidget(self)
        section_mode = self._inherited is not None
        tree.setColumnCount(4 if section_mode else 3)
        access_label = f"{self._host_name} access" if self._host_name else "Host access"
        headers = ["Parameter / group", access_label, "Change category"]
        if section_mode:
            headers.append("Section setting")
        tree.setHeaderLabels(headers)
        tree.setRootIsDecorated(True)
        tree.setAlternatingRowColors(True)
        tree.setIndentation(14)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col in (1, 2):
            tree.header().setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeToContents)
        if section_mode:
            # Ensure the longer "Use SLM settings" action is never clipped.
            tree.header().setSectionResizeMode(3, QtWidgets.QHeaderView.Fixed)
            tree.header().resizeSection(3, 140)
        layout.addWidget(tree, 1)
        self.tree = tree

        parents = {}
        for policy_key, members in catalog.policy_groups().items():
            if all(member.spec.hidden for member in members):
                continue  # Internal canonicalization auxiliaries are not user settings.
            sample = members[0]
            path = sample.path
            domain = {
                "patterns": "Patterns", "aberrations": "Aberrations",
                "cgh": "CGH targets / algorithms",
            }.get(path[0], path[0].replace("_", " ").title())
            group_parent = parents.get((domain,))
            if group_parent is None:
                group_parent = QtWidgets.QTreeWidgetItem(tree, [domain])
                parents[(domain,)] = group_parent
            # Flat sections (optics, corrections) have no registered item layer.
            if len(path) <= 2:
                item_parent = group_parent
            else:
                from ...core.engine.parameters.spec import make_display_name
                item_name = make_display_name(path[1])
                parent_key = (domain, item_name)
                if parent_key not in parents:
                    parents[parent_key] = QtWidgets.QTreeWidgetItem(group_parent,[item_name])
                item_parent = parents[parent_key]
            label = (
                sample.spec.host_group.replace("_", " ").title()
                if sample.spec.host_group else sample.label
            )
            item = QtWidgets.QTreeWidgetItem(item_parent, [label])
            members_description = "\n".join(entry.label for entry in members)
            if len(members) > 1:
                item.setToolTip(0, "Linked parameters (shared policy):\n" + members_description)
            if path[0] == "cgh" and len(path) >= 4 and self._active_targets and path[1] not in self._active_targets:
                item.setText(0, label + " (inactive)")
                item.setToolTip(0, item.toolTip(0) + "\nThe target is not active in this section.")

            access = QtWidgets.QComboBox(tree)
            category = QtWidgets.QComboBox(tree)
            for choice_label, value in ACCESS_CHOICES:
                access.addItem(choice_label, value)
                if len(members) > 1 and value == HostParameterAccess.WRITE.value:
                    model_item = access.model().item(access.count() - 1)
                    if model_item is not None:
                        model_item.setEnabled(False)  # Legacy policy may display write, not newly select it.
            for choice_label, value in CATEGORY_CHOICES:
                category.addItem(choice_label, value)
            self._rows[policy_key] = (access, category)
            eligible = all(member.spec.host_exposable for member in members)
            self._developer_eligible[policy_key] = eligible
            if not eligible:
                access.clear()
                access.addItem("Not available",HostParameterAccess.NONE.value)
                access.setEnabled(False)
                access.setToolTip("This parameter is not supported by the public application API. Its change category is still configurable.")
            tree.setItemWidget(item, 1, access)
            tree.setItemWidget(item, 2, category)

            if section_mode:
                button = QtWidgets.QToolButton(tree)
                button.setAutoRaise(True)
                button.clicked.connect(
                    lambda _checked=False, key=policy_key: self._toggle_custom(key)
                )
                self._scope_buttons[policy_key] = button
                tree.setItemWidget(item, 3, button)

            access.currentIndexChanged.connect(
                lambda _=None, key=policy_key: self._on_policy_edited(key)
            )
            category.currentIndexChanged.connect(
                lambda _=None, key=policy_key: self._on_policy_edited(key)
            )
        tree.expandAll()
        self.load_policies(self._policies)

    def _set_values(self, key, policy: HostParameterPolicy) -> None:
        access, category = self._rows[key]
        if not self._developer_eligible[key]:
            policy = HostParameterPolicy(HostParameterAccess.NONE, policy.category)
        old_access = access.blockSignals(True)
        old_category = category.blockSignals(True)
        try:
            access.setCurrentIndex(access.findData(policy.access.value))
            category.setCurrentIndex(category.findData(policy.category.value))
        finally:
            access.blockSignals(old_access)
            category.blockSignals(old_category)

    def _show_section_scope(self, key) -> None:
        if self._inherited is None:
            return
        access, category = self._rows[key]
        custom = key in self._customized
        if not custom:
            self._set_values(
                key, self._inherited.get(key, HostParameterPolicy()),
            )
        access.setEnabled(custom and self._developer_eligible[key])
        category.setEnabled(custom)
        button = self._scope_buttons[key]
        if custom:
            button.setText("Use SLM settings")
            button.setToolTip("Remove this section's customization and use the SLM-wide policy.")
            if self._developer_eligible[key]:
                access.setToolTip("Customized for this section.")
            category.setToolTip("Customized for this section.")
        else:
            button.setText("Customize")
            button.setToolTip("Give this section its own permission and change category.")
            if self._developer_eligible[key]:
                access.setToolTip("Uses the SLM-wide Host Control setting.")
            category.setToolTip("Uses the SLM-wide Host Control setting.")

    def _toggle_custom(self, key) -> None:
        if key in self._customized:
            self._customized.remove(key)
        else:
            # The displayed effective values become the starting point for
            # this section's policy, without modifying any other row.
            self._customized.add(key)
        self._show_section_scope(key)
        self.sigPoliciesChanged.emit()

    def _on_policy_edited(self, key) -> None:
        if self._inherited is not None and key not in self._customized:
            return
        self.sigPoliciesChanged.emit()

    def set_inherited(self, defaults) -> None:
        """Refresh only SLM-controlled rows; keep section edits intact."""
        if self._inherited is not None:
            self._inherited = dict(defaults)
            for key in self._rows:
                if key not in self._customized:
                    self._show_section_scope(key)

    def load_policies(self, policies) -> None:
        self._policies = dict(policies)
        self._customized = (
            set(self._policies) & set(self._rows)
            if self._inherited is not None else set()
        )
        for key in self._rows:
            policy = self._policies.get(key, HostParameterPolicy())
            self._set_values(key, policy)
            self._show_section_scope(key)

    def policies(self):
        """Return only explicitly customized section rows or non-default SLM rows."""
        result = {}
        for key, (access, category) in self._rows.items():
            if self._inherited is not None and key not in self._customized:
                continue
            policy = HostParameterPolicy(
                access.currentData() if self._developer_eligible[key] else HostParameterAccess.NONE,
                category.currentData(),
            )
            if self._inherited is None and policy == HostParameterPolicy():
                continue
            result[key] = policy
        return result
