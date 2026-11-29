"""Qt owner-thread facade for public SLMCore host-parameter operations.

All writes pass through the same section binding used by the retained editor:
commit outstanding UI drafts, run the authorized headless transaction, and
project its SectionUpdate back into the existing section view.
"""
from __future__ import annotations

from typing import Mapping,Any
from qtpy import QtCore,QtWidgets


class QtHostParameterFacade:
    def __init__(self,session):
        self._session = session

    def _require_owner_thread(self):
        session = self._session
        session._require_active()
        if QtCore.QThread.currentThread() != session.thread():
            raise RuntimeError(
                "SLM host parameters must be accessed on the SLMQtSession Qt thread"
            )

    @property
    def _service(self):
        return self._session._application_session.host_parameters

    def catalog(self,section_key,*,include_unavailable=False):
        self._require_owner_thread()
        return self._service.catalog(section_key,include_unavailable=include_unavailable)

    def capability(self,section_key,path):
        """Read one live capability without rebuilding the parameter catalog."""
        self._require_owner_thread()
        return self._service.capability(section_key,path)

    def get(self,section_key,path):
        self._require_owner_thread()
        return self._service.get(section_key,path)

    def get_config(self,section_key,path):
        self._require_owner_thread()
        return self._service.get_config(section_key,path)

    def overrides(self,section_key):
        self._require_owner_thread()
        return self._service.overrides(section_key)

    def apply(
        self,section_key,changes: Mapping,*,source: str,
        allow_unsaved_changes: bool=False,
    ):
        try:
            self._prepare_write(section_key)
            result = self._service.apply(
                section_key,changes,source=source,
                allow_unsaved_changes=allow_unsaved_changes,
            )
        except Exception as error:
            self._session.sigHostParameterOperationFailed.emit(section_key,error)
            raise
        self._commit_view(section_key,result.update)
        return result

    def restore(self,section_key,paths):
        try:
            self._prepare_write(section_key)
            update = self._service.restore(section_key,paths)
        except Exception as error:
            self._session.sigHostParameterOperationFailed.emit(section_key,error)
            raise
        self._commit_view(section_key,update)
        return update

    def restore_config(self,section_key,paths):
        """Apply the config-valued Setup Mode binding to the live SLM state."""
        try:
            self._prepare_write(section_key)
            update = self._service.restore_config(section_key,paths)
        except Exception as error:
            self._session.sigHostParameterOperationFailed.emit(section_key,error)
            raise
        self._commit_view(section_key,update)
        return update

    def restore_protected(self,section_key):
        try:
            self._prepare_write(section_key)
            update = self._service.restore_protected(section_key)
        except Exception as error:
            self._session.sigHostParameterOperationFailed.emit(section_key,error)
            raise
        self._commit_view(section_key,update)
        return update

    def _prepare_write(self,section_key):
        self._require_owner_thread()
        self._session._require_editor_mode()
        # Finish text currently being edited, then flush all debounced edits.
        # Numeric spinboxes use editingFinished, so a draft may not yet have
        # entered the binding's pending-patch bucket while the field has focus.
        focused = QtWidgets.QApplication.focusWidget()
        view = self._session.section_collection.section_view(section_key)
        if focused is not None and (focused is view or view.isAncestorOf(focused)):
            focused.clearFocus()
        # Includes CGH target locks and standard patches; no interleaving with
        # an external focal update or its saved-value conflict checks.
        self._session._binding.flush_section(section_key,propagate=True)

    def _commit_view(self,section_key,update):
        session = self._session
        try:
            if update is not None:
                session.section_collection.apply_section_update(section_key,update)
            session.synchronize_section(section_key)
        except Exception as error:
            # The application transaction has already committed. Never report
            # a presentation failure as though the runtime edit rolled back.
            try:
                session.section_collection.restore_section(
                    section_key,session.runtime.get_section_snapshot(section_key),
                )
                session.synchronize_section(section_key)
            except Exception as recovery_error:
                session.sigError.emit("SLM host parameter UI recovery failed",recovery_error)
            session.sigError.emit("SLM host parameter UI synchronization failed",error)
