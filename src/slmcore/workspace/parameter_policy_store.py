"""Workspace-wide, sparse parameter policies with atomic JSON persistence."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Callable

from ..setup.host_control import HostControlPreferences,HostParameterPolicy

_VERSION = 1
_FILENAME = "parameter_policies.json"


class ParameterPolicyStore:
    """One shared policy for all SLMs in a workspace.

    ``directory=None`` provides the same behavior in memory for standalone
    application sessions and factories that have no configured workspace.
    Listeners are notified only after a successful commit.
    """

    def __init__(self,directory: str | Path | None=None) -> None:
        self.path = None if directory is None else Path(directory)/_FILENAME
        self._value = HostControlPreferences()
        self._listeners: list[Callable[[],None]] = []
        if self.path is not None:
            self.path.parent.mkdir(parents=True,exist_ok=True)
        self.reload()

    @property
    def preferences(self) -> HostControlPreferences:
        return self._value

    def reload(self) -> HostControlPreferences:
        if self.path is None or not self.path.is_file():
            loaded = HostControlPreferences()
        else:
            with self.path.open("r",encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data,dict) or data.get("version") != _VERSION:
                raise ValueError("Unsupported parameter policy file version")
            if set(data) != {"version","policies"}:
                raise ValueError("Invalid parameter policy file fields")
            loaded = HostControlPreferences.from_value({"policies":data["policies"]})
        self._publish(loaded)
        return self._value

    def set(self,value,*,catalog=None) -> None:
        """Persist validated policies, then notify all live sessions.

        Unknown saved plugin keys can be preserved unchanged; newly adding or
        changing an unknown key through the settings editor is rejected.
        """
        new = HostControlPreferences.from_value(value)
        if catalog is not None:
            known = catalog.policy_groups()
            for key,policy in new.policies.items():
                if key not in known and self._value.policies.get(key) != policy:
                    raise KeyError(f"Unknown parameter policy key {key!r}")
        if new == self._value:
            return
        if self.path is not None:
            payload = {"version":_VERSION,"policies":new.to_dict()["policies"]}
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",encoding="utf-8",dir=self.path.parent,
                    prefix=".parameter_policies-",suffix=".tmp",delete=False,
                ) as fh:
                    temporary = Path(fh.name)
                    json.dump(payload,fh,indent=2,sort_keys=True)
                    fh.write("\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(temporary,self.path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        self._publish(new)

    def set_policy(self,key: str,value,*,catalog) -> None:
        if key not in catalog.policy_groups():
            raise KeyError(f"Unknown parameter policy key {key!r}")
        policies = dict(self._value.policies)
        if value is None:
            policies.pop(key,None)
        else:
            policies[key] = HostParameterPolicy.from_value(value)
        self.set(HostControlPreferences(policies=policies),catalog=catalog)

    def subscribe(self,callback: Callable[[],None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self,callback: Callable[[],None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _publish(self,value: HostControlPreferences) -> None:
        if value == self._value:
            return
        self._value = value
        for listener in tuple(self._listeners):
            listener()
