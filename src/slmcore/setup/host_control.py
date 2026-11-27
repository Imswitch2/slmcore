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
    """SLM-wide policy defaults and per-section policy-record overrides.

    One policy key identifies either a single parameter or a complete linked
    group; group members cannot be assigned diverging permissions.
    """
    defaults: Mapping[str,HostParameterPolicy] = field(default_factory=dict)
    sections: Mapping[str,Mapping[str,HostParameterPolicy]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        defaults = _policies(self.defaults,"host_control.defaults")
        if not isinstance(self.sections,Mapping):
            raise TypeError("host_control.sections must be a mapping")
        sections = {}
        for name,policies in self.sections.items():
            if not isinstance(name,str) or not name.strip():
                raise ValueError("host_control.sections keys must be non-empty strings")
            key = name.strip()
            if key in sections:
                raise ValueError(f"Duplicate host_control section {key!r}")
            section_policies = _policies(policies,f"host_control.sections.{key}")
            if section_policies:
                sections[key] = section_policies
        object.__setattr__(self,"defaults",defaults)
        object.__setattr__(self,"sections",MappingProxyType(sections))

    def policy(self,section_key: str,policy_key: str) -> HostParameterPolicy:
        return self.sections.get(section_key,{}).get(
            policy_key,self.defaults.get(policy_key,HostParameterPolicy()),
        )

    def to_dict(self) -> dict[str,Any]:
        return {
            "defaults":{key:value.to_dict() for key,value in self.defaults.items()},
            "sections":{
                section:{key:policy.to_dict() for key,policy in values.items()}
                for section,values in self.sections.items()
            },
        }

    @classmethod
    def from_value(cls,value: Any) -> "HostControlPreferences":
        if isinstance(value,cls):
            return value
        if value is None:
            return cls()
        if not isinstance(value,Mapping):
            raise TypeError("startup_preferences.host_control must be a mapping")
        unknown = set(value) - {"defaults","sections"}
        if unknown:
            raise ValueError(f"Unknown host_control field(s): {sorted(unknown)}")
        return cls(
            defaults=value.get("defaults",{}),
            sections=value.get("sections",{}),
        )
