"""Compact host-access policy editor, independent of CGH state editing.

The registry catalog defines the *policy rows*. A linked host group is one
row and therefore can never receive conflicting per-member permissions.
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
    """SLM defaults or sparse section overrides, grouped by registered item."""

    def __init__(self, *, catalog, policies, inherited=None, active_targets=(), parent=None):
        super().__init__(parent)
        self._catalog = catalog
        self._inherited = inherited  # None when editing SLM-wide defaults
        self._policies = dict(policies)
        self._rows = {}
        self._active_targets = set(active_targets)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        note = QtWidgets.QLabel(
            "Access is denied unless explicitly enabled. Linked parameters "
            "share one policy."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        tree = QtWidgets.QTreeWidget(self)
        tree.setColumnCount(3)
        tree.setHeaderLabels(("Parameter / group", "Host access", "Change category"))
        tree.setRootIsDecorated(True)
        tree.setAlternatingRowColors(True)
        tree.setIndentation(14)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col in (1, 2):
            tree.header().setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeToContents)
        layout.addWidget(tree, 1)
        self.tree = tree
        parents = {}
        for policy_key, members in catalog.policy_groups().items():
            sample = members[0]
            path = sample.path
            domain = {
                "patterns": "Patterns", "aberrations": "Aberrations",
                "cgh": "CGH targets / algorithms",
            }.get(path[0], path[0].replace("_", " ").title())
            item_name = path[1].replace("_", " ").title() if len(path) > 1 else "General"
            parent_key = (domain, item_name)
            if parent_key not in parents:
                group_parent = parents.get((domain,))
                if group_parent is None:
                    group_parent = QtWidgets.QTreeWidgetItem(tree, [domain])
                    parents[(domain,)] = group_parent
                parents[parent_key] = QtWidgets.QTreeWidgetItem(group_parent, [item_name])
            label = (
                sample.spec.host_group.replace("_", " ").title()
                if sample.spec.host_group else sample.label
            )
            item = QtWidgets.QTreeWidgetItem(parents[parent_key], [label])
            members_description = "\n".join(entry.label for entry in members)
            if len(members) > 1:
                item.setToolTip(0, "Linked parameters (shared policy):\n" + members_description)
            if path[0] == "cgh" and self._active_targets and path[1] not in self._active_targets:
                item.setText(0, label + " (inactive)")
                item.setToolTip(0, item.toolTip(0) + "\nThe target is not active in this section.")

            access = QtWidgets.QComboBox(tree)
            category = QtWidgets.QComboBox(tree)
            if inherited is not None:
                access.addItem("Inherit SLM defaults", "inherit")
            for label_, value in ACCESS_CHOICES:
                access.addItem(label_, value)
                if len(members) > 1 and value == HostParameterAccess.WRITE.value:
                    model_item = access.model().item(access.count()-1)
                    if model_item is not None:
                        model_item.setEnabled(False)  # Display legacy policy, but no new writes.
            for label_, value in CATEGORY_CHOICES:
                category.addItem(label_, value)
            self._rows[policy_key] = (access, category)
            tree.setItemWidget(item, 1, access)
            tree.setItemWidget(item, 2, category)
            access.currentIndexChanged.connect(
                lambda _=None, key=policy_key: self._on_access_changed(key)
            )
        tree.expandAll()
        self.load_policies(self._policies)

    def set_inherited(self, defaults):
        if self._inherited is not None:
            self._inherited = dict(defaults)
            for key in self._rows:
                self._on_access_changed(key)

    def load_policies(self, policies):
        self._policies = dict(policies)
        for key, (access, category) in self._rows.items():
            policy = self._policies.get(key)
            inherited = self._inherited is not None and policy is None
            old_access = access.blockSignals(True)
            old_category = category.blockSignals(True)
            try:
                value = "inherit" if inherited else (
                    policy.access.value if policy is not None else HostParameterAccess.NONE.value
                )
                access.setCurrentIndex(access.findData(value))
                category_value = (
                    policy.category.value if policy is not None else HostChangeCategory.NORMAL.value
                )
                category.setCurrentIndex(category.findData(category_value))
            finally:
                access.blockSignals(old_access)
                category.blockSignals(old_category)
            self._on_access_changed(key)

    def _on_access_changed(self, key):
        access, category = self._rows[key]
        inherited = access.currentData() == "inherit"
        category.setEnabled(not inherited)
        if inherited:
            policy = (self._inherited or {}).get(key, HostParameterPolicy())
            blocked = category.blockSignals(True)
            category.setCurrentIndex(category.findData(policy.category.value))
            category.blockSignals(blocked)
            access.setToolTip(
                f"Inherited: {policy.access.value}, {policy.category.value}"
            )
            category.setToolTip(access.toolTip())
        else:
            access.setToolTip("SLMCore enforces this permission for host API calls.")
            category.setToolTip("Controls configuration-save review, not editor permissions.")

    def policies(self):
        """Return explicit rows only; section 'inherit' produces no override."""
        result = {}
        for key, (access, category) in self._rows.items():
            access_value = access.currentData()
            if access_value == "inherit":
                continue
            policy = HostParameterPolicy(access_value, category.currentData())
            # Keep default deny implicit at SLM level.
            if self._inherited is None and policy == HostParameterPolicy():
                continue
            result[key] = policy
        return result
