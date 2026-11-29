"""One workspace-wide, registry-driven parameter-policy editor.

A policy row may cover multiple parameters (e.g. Zernike coefficients), but
that does not imply that those parameters are coupled for host restoration.
"""
from __future__ import annotations

from qtpy import QtCore, QtWidgets

from ...setup.host_control import (
    HostChangeCategory, HostParameterAccess, HostParameterPolicy,
)
from ...core.engine.parameters.spec import make_display_name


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
    """Edit one global policy mapping, shared by all sections and SLMs."""

    sigPoliciesChanged = QtCore.Signal()

    def __init__(self, *, catalog, policies, host_name=None, parent=None):
        super().__init__(parent)
        self._catalog = catalog
        self._host_name = (host_name or "").strip() or None
        self._policies = dict(policies)
        self._rows = {}
        self._developer_eligible = {}

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        actor = self._host_name or "an external application"
        note = QtWidgets.QLabel(
            "Choose which SLM parameters " + actor + " can read or change "
            "directly through its controls and workflows. Classify changes "
            "as Alignment, Normal or Protected. These policies apply to "
            "every SLM and section in this workspace."
        )
        note.setTextFormat(QtCore.Qt.PlainText)
        note.setWordWrap(True)
        self.description_label = note
        layout.addWidget(note)

        tree = QtWidgets.QTreeWidget(self)
        self.tree = tree
        tree.setUpdatesEnabled(False)
        tree.setColumnCount(3)
        access_label = f"{self._host_name} access" if self._host_name else "Host access"
        tree.setHeaderLabels(["Parameter / group", access_label, "Change category"])
        tree.setRootIsDecorated(True)
        tree.setAlternatingRowColors(True)
        tree.setIndentation(14)
        header = tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        # Avoid repeated ResizeToContents measurement of embedded comboboxes.
        for col, width in ((1, 145), (2, 130)):
            header.setSectionResizeMode(col, QtWidgets.QHeaderView.Fixed)
            header.resizeSection(col, width)
        layout.addWidget(tree, 1)

        parents = {}
        for policy_key, members in catalog.policy_groups().items():
            sample = members[0]
            path = sample.path
            domain = {
                "patterns": "Patterns", "aberrations": "Aberrations",
                "cgh": "CGH targets / algorithms",
            }.get(path[0], make_display_name(path[0]))
            domain_parent = parents.get((domain,))
            if domain_parent is None:
                domain_parent = QtWidgets.QTreeWidgetItem(tree, [domain])
                parents[(domain,)] = domain_parent
            if len(path) <= 2:
                item_parent = domain_parent
            else:
                item_name = make_display_name(path[1])
                parent_key = (domain, item_name)
                item_parent = parents.get(parent_key)
                if item_parent is None:
                    item_parent = QtWidgets.QTreeWidgetItem(domain_parent, [item_name])
                    parents[parent_key] = item_parent
            label = (
                sample.spec.host_group.replace("_", " ").title()
                if sample.spec.host_group else sample.label
            )
            item = QtWidgets.QTreeWidgetItem(item_parent, [label])
            if len(members) > 1:
                item.setToolTip(
                    0, "Shared permission and change category for:\n"
                    + "\n".join(entry.label for entry in members)
                    + "\nThese values are not necessarily coupled for restoration."
                )

            access = QtWidgets.QComboBox(tree)
            category = QtWidgets.QComboBox(tree)
            eligible = all(member.spec.host_exposable for member in members)
            self._developer_eligible[policy_key] = eligible
            if eligible:
                for choice_label, value in ACCESS_CHOICES:
                    access.addItem(choice_label, value)
                    if value == HostParameterAccess.WRITE.value and any(
                        member.spec.host_restore_group for member in members
                    ):
                        # Lattice intent/locks cannot be safely restored yet.
                        model_item = access.model().item(access.count() - 1)
                        if model_item is not None:
                            model_item.setEnabled(False)
                        access.setToolTip(
                            "Read access is available. Writes require atomic "
                            "restoration of lattice geometry and lock intent."
                        )
            else:
                access.addItem("Not available", HostParameterAccess.NONE.value)
                access.setEnabled(False)
                access.setToolTip(
                    "This parameter is not supported by the public application API. "
                    "Its change category can still be configured."
                )
            for choice_label, value in CATEGORY_CHOICES:
                category.addItem(choice_label, value)
            self._rows[policy_key] = (access, category)
            tree.setItemWidget(item, 1, access)
            tree.setItemWidget(item, 2, category)
            access.currentIndexChanged.connect(
                lambda _=None, key=policy_key: self.sigPoliciesChanged.emit()
            )
            category.currentIndexChanged.connect(
                lambda _=None, key=policy_key: self.sigPoliciesChanged.emit()
            )

        # The family headings stay visible, without overwhelming the opening
        # view with every registered pattern parameter.
        tree.expandToDepth(0)
        self.load_policies(self._policies)
        tree.setUpdatesEnabled(True)

    def load_policies(self, policies) -> None:
        self._policies = dict(policies)
        for key, (access, category) in self._rows.items():
            policy = self._policies.get(key, HostParameterPolicy())
            if not self._developer_eligible[key]:
                policy = HostParameterPolicy(HostParameterAccess.NONE, policy.category)
            was_access_blocked = access.blockSignals(True)
            was_category_blocked = category.blockSignals(True)
            try:
                access.setCurrentIndex(access.findData(policy.access.value))
                category.setCurrentIndex(category.findData(policy.category.value))
            finally:
                access.blockSignals(was_access_blocked)
                category.blockSignals(was_category_blocked)

    def policies(self):
        """Return only non-default policies; unknown keys are preserved by caller."""
        result = {}
        for key, (access, category) in self._rows.items():
            policy = HostParameterPolicy(
                access.currentData() if self._developer_eligible[key]
                else HostParameterAccess.NONE,
                category.currentData(),
            )
            if policy != HostParameterPolicy():
                result[key] = policy
        return result
