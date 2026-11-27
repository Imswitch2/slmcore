import pytest

from slmcore import DEFAULT_REGISTRIES,SLMGeometry,SLMIdentity,SLMRuntime
from slmcore.core.engine.section import split_slm_geometry


def _app():
    pytest.importorskip("qtpy")
    pytest.importorskip("pyqtgraph")
    try:
        from qtpy import QtWidgets
    except Exception as error:
        pytest.skip(f"Qt bindings are unavailable: {error}")

    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _runtime(n_sections=2) -> SLMRuntime:
    geometry = SLMGeometry(width=12,height=6,pixel_size_um=1.0)
    return SLMRuntime(
        identity=SLMIdentity("slm","SER123"),
        geometry=geometry,
        section_geometries=split_slm_geometry(geometry,n_sections),
        registries=DEFAULT_REGISTRIES,
    )


def test_sections_view_host_switches_modes_without_recreating_views():
    app =_app()
    from slmcore.qt import SectionsDisplayMode
    from slmcore.qt.sections.collection import SectionsCollectionView
    from slmcore.qt.sections.view_host import SectionsViewHost

    runtime = _runtime()
    collection = SectionsCollectionView(
        section_snapshots=runtime.get_section_snapshots(),
    )
    host = SectionsViewHost(collection,show_settings=True)
    try:
        host.resize(900,500)
        host.show()
        view = collection.section_view("sec_0")

        assert host.display_mode == SectionsDisplayMode.TABS
        assert view.parent() is not None

        host.set_display_mode(SectionsDisplayMode.HORIZONTAL)
        app.processEvents()

        assert host.display_mode == SectionsDisplayMode.HORIZONTAL
        assert collection.section_view("sec_0") is view
        assert view.parent() is not None
        assert not view.isHidden()
        assert view.isVisible()

        host.set_display_mode(SectionsDisplayMode.TABS)
        app.processEvents()

        assert collection.section_view("sec_0") is view
        assert view.parent() is not None
    finally:
        host.deleteLater()


def test_sections_view_host_replacement_detaches_previous_views():
    _app()
    from slmcore.qt.sections.collection import SectionsCollectionView
    from slmcore.qt.sections.view_host import SectionsViewHost

    old_runtime = _runtime()
    old_collection = SectionsCollectionView(
        section_snapshots=old_runtime.get_section_snapshots(),
    )
    host = SectionsViewHost(old_collection,show_settings=False)
    old_view = old_collection.section_view("sec_0")

    new_runtime = _runtime()
    new_collection = SectionsCollectionView(
        section_snapshots=new_runtime.get_section_snapshots(),
    )

    try:
        host.set_section_title("sec_0","Left")
        host.set_collection(new_collection)

        assert old_view.parent() is None
        assert new_collection.section_view("sec_0").parent() is not None
        assert host.section_title("sec_0") == "Left"
    finally:
        old_view.deleteLater()
        old_collection.deleteLater()
        host.deleteLater()


def test_slm_sections_settings_dialog_reports_display_mode_change():
    _app()
    from slmcore.qt import SectionsDisplayMode
    from slmcore.qt.sections.settings import SLMSectionsSettingsDialog

    runtime = _runtime()
    dialog = SLMSectionsSettingsDialog(
        section_snapshots=runtime.get_section_snapshots(),
        display_mode=SectionsDisplayMode.TABS,
    )
    try:
        combo = dialog._display_mode_combo
        assert combo is not None
        combo.setCurrentIndex(
            combo.findData(SectionsDisplayMode.HORIZONTAL.value)
        )

        changes = dialog.changes()

        assert changes
        assert changes.display_mode == SectionsDisplayMode.HORIZONTAL
        assert changes.layout is None
    finally:
        dialog.deleteLater()


def test_slm_sections_settings_dialog_opens_requested_section_with_fixed_navigation():
    _app()
    from qtpy import QtWidgets
    from slmcore.qt.sections.settings import SLMSectionsSettingsDialog

    runtime = _runtime()
    dialog = SLMSectionsSettingsDialog(
        section_snapshots=runtime.get_section_snapshots(),
        initial_section_key="sec_1",
    )
    try:
        assert dialog.section_tabs.currentIndex() == 1
        assert dialog.height() >= 620
        assert [dialog.settings_tabs.tabText(i) for i in range(3)] == [
            "Widget Settings", "SLM Settings", "Section Settings",
        ]
        assert dialog.settings_tabs.currentIndex() == 2
        assert dialog._slm_scroll.widgetResizable()
        assert dialog.section_tabs.parent() is not dialog._slm_scroll

        page = dialog.section_tabs.widget(1)
        assert page.isAncestorOf(dialog._editors["sec_1"])
        assert page.isAncestorOf(dialog._focused_editors["sec_1"])
        direct_scrolls = [
            page.layout().itemAt(index).widget()
            for index in range(page.layout().count())
            if isinstance(page.layout().itemAt(index).widget(),QtWidgets.QScrollArea)
        ]
        assert direct_scrolls == []
    finally:
        dialog.deleteLater()


def test_sections_view_host_exposes_current_tab_bar_and_title_notifications():
    _app()
    from slmcore.qt import SectionsDisplayMode
    from slmcore.qt.sections.collection import SectionsCollectionView
    from slmcore.qt.sections.view_host import SectionsViewHost

    runtime = _runtime()
    collection = SectionsCollectionView(
        section_snapshots=runtime.get_section_snapshots(),
    )
    host = SectionsViewHost(collection,show_settings=False)
    title_changes = []
    host.sigSectionTitlesChanged.connect(lambda:title_changes.append(True))
    try:
        assert host.tab_bar() is not None
        host.set_section_title("sec_1","Right")
        assert host.tab_bar().tabText(1) == "Right"
        assert title_changes == [True]

        host.set_display_mode(SectionsDisplayMode.HORIZONTAL)
        assert host.tab_bar() is None
    finally:
        host.deleteLater()
        collection.deleteLater()


def test_sections_view_host_exposes_geometry_and_change_signals():
    _app()
    from slmcore.qt import SectionsDisplayMode
    from slmcore.qt.sections.collection import SectionsCollectionView
    from slmcore.qt.sections.view_host import SectionsViewHost

    runtime = _runtime()
    collection = SectionsCollectionView(
        section_snapshots=runtime.get_section_snapshots(),
    )
    host = SectionsViewHost(collection,show_settings=False)
    mode_changes = []
    section_changes = []
    host.sigDisplayModeChanged.connect(mode_changes.append)
    host.sigSectionsChanged.connect(lambda:section_changes.append(True))

    replacement_runtime = _runtime()
    replacement = SectionsCollectionView(
        section_snapshots=replacement_runtime.get_section_snapshots(),
    )
    try:
        geometries = host.section_geometries()
        assert tuple(geometries) == collection.section_keys
        assert geometries["sec_0"] == runtime.get_section_snapshot("sec_0").geometry

        host.set_display_mode(SectionsDisplayMode.HORIZONTAL)
        assert mode_changes == [SectionsDisplayMode.HORIZONTAL]

        host.set_collection(replacement)
        assert section_changes == [True]
        assert host.section_geometries()["sec_1"] == (
            replacement_runtime.get_section_snapshot("sec_1").geometry
        )
    finally:
        host.deleteLater()
        collection.deleteLater()


def test_sections_view_host_uses_native_focused_view_text_toggle():
    _app()
    from qtpy import QtCore,QtWidgets
    from slmcore.qt.sections.collection import SectionsCollectionView
    from slmcore.qt.sections.view_host import SectionsViewHost

    runtime = _runtime()
    collection = SectionsCollectionView(
        section_snapshots=runtime.get_section_snapshots(),
    )
    host = SectionsViewHost(collection,show_settings=False)
    try:
        button = host._tab_focused_button
        assert button is not None
        assert button.text() == "Focused View"
        assert button.isCheckable()
        assert button.parentWidget() is host.tab_bar()
        assert host._tabs.cornerWidget(QtCore.Qt.TopRightCorner) is None
        assert isinstance(button,QtWidgets.QPushButton)
        assert button.styleSheet() == ""

        host.resize(640,400)
        host.show()
        _app().processEvents()
        host._position_tab_controls()
        tab_bar = host.tab_bar()
        assert tab_bar is not None
        assert button.geometry().top() >= 2
        assert tab_bar.height() - button.geometry().bottom() - 1 >= 2

        host.set_focused_editing_available("sec_0",True)
        host.set_focused_editing_state("sec_0",True)
        assert button.isEnabled()
        assert button.isChecked()
    finally:
        host.deleteLater()
        collection.deleteLater()


def test_host_control_uses_optional_host_name_to_explain_permissions():
    _app()
    from qtpy import QtWidgets
    from slmcore.qt.sections.settings import SLMSectionsSettingsDialog
    from slmcore.application.host_parameters import build_host_parameter_catalog

    dialog = SLMSectionsSettingsDialog(
        section_snapshots=_runtime().get_section_snapshots(),
        host_catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES),
        host_name="ImSwitch",
    )
    try:
        slm_editor = dialog._host_default_editor
        section_editor = dialog._host_section_editors["sec_0"]
        assert "ImSwitch can read or change" in slm_editor.description_label.text()
        assert "ImSwitch access" not in section_editor.description_label.text() and "ImSwitch" in section_editor.description_label.text()
        assert slm_editor.tree.headerItem().text(1) == "ImSwitch access"
        assert any(
            box.title() == "Parameter Policies — SLM-wide settings"
            for box in dialog.findChildren(QtWidgets.QGroupBox)
        )
        section_tab = dialog.section_tabs.widget(0).findChild(QtWidgets.QTabWidget)
        assert section_tab.tabText(2) == "Parameter Policies"
    finally:
        dialog.deleteLater()

    generic = SLMSectionsSettingsDialog(
        section_snapshots=_runtime().get_section_snapshots(),
        host_catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES),
    )
    try:
        assert generic._host_default_editor.tree.headerItem().text(1) == "Host access"
        assert "an external application" in generic._host_default_editor.description_label.text()
    finally:
        generic.deleteLater()


def test_host_control_settings_use_slm_settings_and_customize_per_section():
    _app()
    from slmcore.qt.sections.settings import SLMSectionsSettingsDialog
    from slmcore.application.host_parameters import build_host_parameter_catalog
    from slmcore.setup import HostControlPreferences, HostParameterPolicy

    runtime = _runtime()
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(("patterns","lens_phase","params","focal_mm"))
    group = catalog.get(("cgh","multi_foci","params","period_x_px"))
    prefs = HostControlPreferences(defaults={
        focal.policy_key:HostParameterPolicy("read","protected"),
    })
    dialog = SLMSectionsSettingsDialog(
        section_snapshots=runtime.get_section_snapshots(),
        host_catalog=catalog,host_control=prefs,initial_section_key="sec_1",
    )
    try:
        assert dialog.settings_tabs.currentIndex() == 2
        assert dialog.section_tabs.currentIndex() == 1
        assert dialog._host_default_editor is not None
        assert dialog.settings_tabs.widget(1).isAncestorOf(dialog._host_default_editor)
        assert len(dialog.findChildren(type(dialog._host_default_editor))) == 3

        editor = dialog._host_section_editors["sec_1"]
        assert len(editor._rows) > 30  # complete ParamSpec catalog, with one row per linked group
        assert group.policy_key in editor._rows
        access, category = editor._rows[focal.policy_key]
        scope_button = editor._scope_buttons[focal.policy_key]
        assert access.currentData() == "read"  # effective SLM setting shown
        assert category.currentData() == "protected"
        assert not access.isEnabled() and not category.isEnabled()
        assert scope_button.text() == "Customize"

        # Changing the SLM-wide policy updates both sections immediately.
        defaults_access, defaults_category = dialog._host_default_editor._rows[focal.policy_key]
        defaults_access.setCurrentIndex(defaults_access.findData("write"))
        assert access.currentData() == "write"
        assert dialog._host_section_editors["sec_0"]._rows[focal.policy_key][0].currentData() == "write"

        # Section-specific customization is explicit and independent.
        scope_button.click()
        assert scope_button.text() == "Use SLM settings"
        assert access.isEnabled() and category.isEnabled()
        access.setCurrentIndex(access.findData("read"))
        category.setCurrentIndex(category.findData("alignment"))
        defaults_category.setCurrentIndex(defaults_category.findData("normal"))
        assert access.currentData() == "read"
        assert category.currentData() == "alignment"
        changes = dialog.changes()
        assert changes.host_control.policy("sec_1",focal.policy_key) == HostParameterPolicy("read","alignment")
        assert changes.host_control.policy("sec_0",focal.policy_key) == HostParameterPolicy("write","normal")

        # A linked lattice policy is still one row, without unsafe writes.
        group_access, _ = editor._rows[group.policy_key]
        assert not group_access.model().item(group_access.findData("write")).isEnabled()

        # Revert customization without touching other section policies.
        scope_button.click()
        assert not access.isEnabled()
        assert scope_button.text() == "Customize"
        assert access.currentData() == "write"
        assert category.currentData() == "normal"
        changes = dialog.changes()
        assert changes.host_control.sections.get("sec_1",{}).get(focal.policy_key) is None
    finally:
        dialog.deleteLater()


def test_host_control_existing_section_customization_and_unknown_policy_survive_round_trip():
    _app()
    from slmcore.qt.sections.settings import SLMSectionsSettingsDialog
    from slmcore.application.host_parameters import build_host_parameter_catalog
    from slmcore.setup import HostControlPreferences, HostParameterPolicy

    runtime = _runtime()
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(("patterns","lens_phase","params","focal_mm"))
    prefs = HostControlPreferences(
        defaults={focal.policy_key:HostParameterPolicy("read","protected"),
                  "plugin:unknown":HostParameterPolicy("none","normal")},
        sections={"sec_1":{focal.policy_key:HostParameterPolicy("write","alignment"),
                           "plugin:unknown":HostParameterPolicy("read","normal")}},
    )
    dialog = SLMSectionsSettingsDialog(
        section_snapshots=runtime.get_section_snapshots(),
        host_catalog=catalog,host_control=prefs,
    )
    try:
        editor = dialog._host_section_editors["sec_1"]
        access, category = editor._rows[focal.policy_key]
        assert access.isEnabled() and category.isEnabled()
        assert access.currentData() == "write"
        assert category.currentData() == "alignment"
        assert editor._scope_buttons[focal.policy_key].text() == "Use SLM settings"
        assert dialog.changed_host_control() is None
        # Explicitly returning to SLM-wide settings removes only known override.
        editor._scope_buttons[focal.policy_key].click()
        updated = dialog.changed_host_control()
        assert updated.sections["sec_1"]["plugin:unknown"] == HostParameterPolicy("read","normal")
        assert focal.policy_key not in updated.sections["sec_1"]
        assert updated.defaults["plugin:unknown"] == HostParameterPolicy("none","normal")
    finally:
        dialog.deleteLater()
