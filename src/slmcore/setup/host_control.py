"""Persistent, per-SLM host-control permissions with sparse section overrides.

This is setup preference data, not part of an SLM CGH configuration.
Unknown catalog policy keys are deliberately preserved on disk; the runtime
resolver never authorizes them unless a developer-supported entry exists.
"""
from __future__ import annotations

from dataclasses import dataclass,field
from enum import Enum
from types import MappingProxyType
from typing import Any,Mapping


class HostParameterAccess(str,Enum):
    NONE = "none"
    READ = "read"
    WRITE = "write"  # write also implies read


class HostChangeCategory(str,Enum):
    ALIGNMENT = "alignment"
    NORMAL = "normal"
    PROTECTED = "protected"


@dataclass(frozen=True)
class HostParameterPolicy:
    access: HostParameterAccess = HostParameterAccess.NONE
    category: HostChangeCategory = HostChangeCategory.NORMAL

    def __post_init__(self) -> None:
        object.__setattr__(self,"access",HostParameterAccess(self.access))
        object.__setattr__(self,"category",HostChangeCategory(self.category))

    def to_dict(self) -> dict[str,str]:
        return {"access":self.access.value,"category":self.category.value}

    @classmethod
    def from_value(cls,value: Any) -> "HostParameterPolicy":
        if isinstance(value,cls):
            return value
        if not isinstance(value,Mapping):
            raise TypeError("Host parameter policy must be a mapping")
        unknown = set(value) - {"access","category"}
        if unknown:
            raise ValueError(f"Unknown host parameter policy field(s): {sorted(unknown)}")
        return cls(
            access=value.get("access",HostParameterAccess.NONE),
            category=value.get("category",HostChangeCategory.NORMAL),
        )


def _policies(value: Mapping[str,Any],label: str) -> Mapping[str,HostParameterPolicy]:
    if not isinstance(value,Mapping):
        raise TypeError(f"{label} must be a mapping")
    converted = {}
    for name,policy in value.items():
        if not isinstance(name,str) or not name.strip():
            raise ValueError(f"{label} policy keys must be non-empty strings")
        key = name.strip()
        if key in converted:
            raise ValueError(f"{label} has duplicate policy key {key!r}")
        converted[key] = HostParameterPolicy.from_value(policy)
    return MappingProxyType(converted)


@dataclass(frozen=True)
class HostControlPreferences:
    """One workspace-wide policy record, shared by every SLM and section.

    Sparse storage: absent keys mean ``none`` host access and ``normal``
    change classification. Groups are identified by their canonical registry
    key, never by a section or physical SLM identifier.
    """

    policies: Mapping[str,HostParameterPolicy] = field(default_factory=dict)

    def __post_init__(self) -> None:
        values = _policies(self.policies,"parameter_policies")
        object.__setattr__(self,"policies",MappingProxyType({
            key:value for key,value in values.items()
            if value != HostParameterPolicy()
        }))

    def policy(self,section_key: str,policy_key: str) -> HostParameterPolicy:
        """Look up a global policy; section_key is deliberately not consulted.

        The unchanged call shape keeps existing runtime/review query code small.
        """
        return self.policies.get(policy_key,HostParameterPolicy())

    def to_dict(self) -> dict[str,Any]:
        return {"policies":{
            key:policy.to_dict() for key,policy in sorted(self.policies.items())
        }}

    @classmethod
    def from_value(cls,value: Any) -> "HostControlPreferences":
        if isinstance(value,cls):
            return value
        if value is None:
            return cls()
        if not isinstance(value,Mapping):
            raise TypeError("parameter policies must be a mapping")
        unknown = set(value) - {"policies"}
        if unknown:
            raise ValueError(f"Unknown parameter policy field(s): {sorted(unknown)}")
        return cls(policies=value.get("policies",{}))
