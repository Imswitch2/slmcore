"""Qt save-review presentation and independent combo dirty marker."""
import pytest


def _app():
    pytest.importorskip("qtpy")
    pytest.importorskip("pyqtgraph")
    from qtpy import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_config_dirty_marker_does_not_change_selector_item_text():
    _app()
    from slmcore.qt.configuration.controls import ConfigControls
    widget = ConfigControls()
    try:
        widget.set_available_configs((("sample.h5","/tmp/sample.h5","Sample"),))
        widget.set_current_config({"path":"/tmp/sample.h5"})
        widget.set_dirty(True)
        assert widget.combo.itemText(0) == "sample.h5"
        assert widget.existing_stems() == ("sample",)
        assert widget.combo.property("config_dirty") is True
        widget.set_dirty(False)
        assert widget.combo.itemText(0) == "sample.h5"
    finally:
        widget.deleteLater()


def test_semantic_review_no_cgh_restoration_controls():
    _app()
    from qtpy import QtWidgets
    from slmcore.qt.configuration.dialogs import _add_change_review
    from slmcore.application.configuration_review import (
        ConfigurationChange, ConfigurationChangeReport,
    )
    widget = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(widget)
    try:
        report = ConfigurationChangeReport((
            ConfigurationChange("sec_0","CGH target","multi_foci / period_x_px","6","7",category="protected",path=("cgh","multi_foci","params","period_x_px")),
            ConfigurationChange("sec_0","CGH feedback","Position correction changed","previous","updated"),
            ConfigurationChange("sec_0","Parameters","Focal length","225","180",category="protected",path=("patterns","lens_phase","params","focal_mm"),can_restore=True),
        ))
        choices = _add_change_review(layout,report,widget)
        assert len(choices) == 1
        assert "Focal length" in choices[0][0].text()
        tree = widget.findChild(QtWidgets.QTreeWidget)
        assert tree is not None and tree.topLevelItemCount() == 1
    finally:
        widget.deleteLater()


def test_protected_warning_uses_friendly_section_name_and_rebalanced_columns():
    app = _app()
    from qtpy import QtWidgets, QtCore
    from slmcore.qt.configuration.dialogs import _add_change_review
    from slmcore.application.configuration_review import ConfigurationChange, ConfigurationChangeReport
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    try:
        report = ConfigurationChangeReport((
            ConfigurationChange("sec_0","Parameters","Focal (mm)","225","180",
                                category="protected",path=("patterns","lens_phase","params","focal_mm"),
                                can_restore=True,section_title="405 multifoci"),
            ConfigurationChange("sec_0","CGH target","Multi Foci — Period X (px)","6","7",
                                category="protected",path=("cgh","multi_foci","params","period_x_px"),
                                section_title="405 multifoci"),
        ))
        selected = _add_change_review(layout,report,dialog)
        assert len(selected) == 1
        assert "405 multifoci" in selected[0][0].text()
        warning = dialog.findChild(QtWidgets.QLabel,"protectedChangesWarning")
        assert warning is not None and "Protected parameters" in warning.text()
        tree = dialog.findChild(QtWidgets.QTreeWidget)
        assert tree.topLevelItem(0).text(0) == "405 multifoci"
        assert tree.topLevelItem(0).childCount() > 0
        dialog.show()
        app.processEvents()
        widths = [tree.columnWidth(i) for i in range(4)]
        assert widths[1] > widths[0] and widths[0] == widths[2]
    finally:
        dialog.close()
        dialog.deleteLater()
