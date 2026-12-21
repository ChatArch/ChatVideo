"""Model catalog and channels.

A channel is one upstream model reached through one provider. Each spec
declares the capabilities it serves, the parameters the page may offer, the
inputs it needs and how its price is estimated. ``integrated=False`` marks a
reserved model: listed so it can be switched on later, never routed to.

Routing order per capability: API channels first, local GPU workers next, the
free demo channel last (same rule as ChatVoice's model channels).
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

CAPABILITIES: tuple[tuple[str, str], ...] = (
    ("t2v", "文生视频"),
    ("i2v", "图生视频"),
    ("flf2v", "首尾帧"),
    ("ref2v", "参考图生视频"),
)
CAP_LABEL = dict(CAPABILITIES)
VIDEO_CAPS = {"t2v", "i2v", "flf2v", "ref2v"}

# Inputs each capability needs (role -> minimum count).
REQUIRED_INPUTS: dict[str, dict[str, int]] = {
    "t2v": {},
    "i2v": {"first_frame": 1},
    "flf2v": {"first_frame": 1, "last_frame": 1},
    "ref2v": {"reference": 1},
}
LONG_FAILURES = {"entitlement", "auth", "quota"}


@dataclass
class Param:
    name: str
    label: str
    kind: str = "select"  # select | int | float | bool | text
    options: list[Any] = field(default_factory=list)
    default: Any = None
    caps: tuple[str, ...] = ()  # empty: all capabilities of the spec

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "kind": self.kind, "options": self.options, "default": self.default, "caps": list(self.caps)}

    def clean(self, value: Any) -> Any:
        if value is None or value == "":
            return self.default
        if self.kind == "select":
            for option in self.options:
                if str(option) == str(value):
                    return option
            numeric = [option for option in self.options if isinstance(option, (int, float)) and not isinstance(option, bool)]
            if numeric and len(numeric) == len(self.options):
                try:
                    wanted = float(value)
                except (TypeError, ValueError):
                    return self.default
                return min(numeric, key=lambda option: (abs(option - wanted), option))
            return self.default
        if self.kind == "int":
            return int(value)
        if self.kind == "float":
            return float(value)
        if self.kind == "bool":
            return value in (True, 1, "1", "true", "on", "yes")
        return str(value)[:2000]


@dataclass
class ModelSpec:
    provider: str
    model: str
    label: str
    capabilities: tuple[str, ...]
    params: list[Param] = field(default_factory=list)
    integrated: bool = True
    kind: str = "api"  # api | local | demo
    price: Callable[[str, dict[str, Any]], float] | None = None
    price_note: str = ""
    note: str = ""
    family: str = ""
    max_refs: int = 1
    manual_only: bool = False  # Explicitly select opt-in billing routes.

    @property
    def channel_id(self) -> str:
        return f"{self.provider}:{self.model}"

    def clean_params(self, params: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in ("prompt", "negative_prompt"):
            if params.get(key):
                out[key] = str(params[key])[:4000]
        for param in self.params:
            out[param.name] = param.clean(params.get(param.name))
        for key, value in params.items():  # private bookkeeping keys travel along
            if key.startswith("_"):
                out[key] = value
        return out

    def validation_error(self, capability: str, params: dict[str, Any]) -> str:
        """Check combinations of cleaned parameters before reserving a budget."""
        return ""

    def missing_inputs(self, capability: str, inputs: list[dict[str, str]]) -> str:
        need = REQUIRED_INPUTS.get(capability, {})
        lacking = [role for role, count in need.items() if sum(1 for item in inputs if item.get("role") == role) < count]
        return "、".join({"first_frame": "首帧", "last_frame": "尾帧", "reference": "参考图"}.get(role, role) for role in lacking)

    def estimate(self, capability: str, params: dict[str, Any]) -> float:
        if self.price is None:
            return 0.0
        try:
            return round(float(self.price(capability, params)), 3)
        except Exception:
            return 0.0

    def actual_cost(self, capability: str, params: dict[str, Any], usage: dict[str, Any], estimate: float) -> float:
        return estimate

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.channel_id, "provider": self.provider, "model": self.model, "label": self.label,
            "family": self.family, "kind": self.kind, "capabilities": list(self.capabilities),
            "params": [param.to_dict() for param in self.params], "integrated": self.integrated,
            "price_note": self.price_note, "note": self.note, "max_refs": self.max_refs, "manual_only": self.manual_only,
        }


class HealthBook:
    """Results of real calls per channel; fresh successes only count as available."""

    def __init__(self, clock: Callable[[], float] = time.time, ok_ttl: float = 1800, fail_ttl: float = 120, long_fail_ttl: float = 1800) -> None:
        self.clock, self.ok_ttl, self.fail_ttl, self.long_fail_ttl = clock, ok_ttl, fail_ttl, long_fail_ttl
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}

    def record_ok(self, channel_id: str) -> None:
        now = self.clock()
        with self._lock:
            self._records.setdefault(channel_id, {}).update(state="available", reason=None, checked_at=now, expires_at=now + self.ok_ttl, last_ok_at=now)

    def record_failure(self, channel_id: str, reason: str = "upstream") -> None:
        now = self.clock()
        ttl = self.long_fail_ttl if reason in LONG_FAILURES else self.fail_ttl
        with self._lock:
            self._records.setdefault(channel_id, {}).update(state="failed", reason=str(reason)[:40], checked_at=now, expires_at=now + ttl)

    def view(self, channel_id: str) -> dict[str, Any]:
        with self._lock:
            record = dict(self._records.get(channel_id) or {})
        state = record.get("state") or "unverified"
        if record.get("expires_at") is not None and self.clock() >= record["expires_at"]:
            state = "unverified"
        return {"state": state, "reason": record.get("reason") if state == "failed" else None, "checked_at": record.get("checked_at"), "last_ok_at": record.get("last_ok_at")}


class Catalog:
    def __init__(self, settings, specs: list[ModelSpec], providers: dict[str, Any]) -> None:
        self.settings = settings
        self.specs = specs
        self.providers = providers
        self.health = HealthBook()
        self._by_id = {spec.channel_id: spec for spec in specs}

    def get(self, channel_id: str) -> ModelSpec | None:
        return self._by_id.get(channel_id)

    def provider(self, spec: ModelSpec):
        return self.providers[spec.provider]

    def configured(self, spec: ModelSpec) -> bool:
        provider = self.providers.get(spec.provider)
        if not (provider and provider.configured()):
            return False
        serves = getattr(provider, "serves", None)
        return serves(spec.model) if serves else True

    def usable(self, capability: str) -> list[ModelSpec]:
        rank = {"api": 0, "local": 1, "demo": 2}
        found = [spec for spec in self.specs if capability in spec.capabilities and spec.integrated and not spec.manual_only and self.configured(spec)]
        healthy = sorted(found, key=lambda spec: (self.health.view(spec.channel_id)["state"] == "failed", rank.get(spec.kind, 3)))
        return healthy

    def pick(self, capability: str, channel: str | None) -> ModelSpec | None:
        if channel and channel != "auto":
            return self.get(channel)
        usable = self.usable(capability)
        return usable[0] if usable else None

    def view(self) -> dict[str, Any]:
        channels = []
        for spec in self.specs:
            item = spec.to_dict()
            item["configured"] = self.configured(spec)
            item["paid"] = bool(getattr(self.providers.get(spec.provider), "paid", True))
            if not spec.integrated:
                item["health"] = {"state": "unintegrated"}
            elif not item["configured"]:
                item["health"] = {"state": "unconfigured"}
            else:
                item["health"] = self.health.view(spec.channel_id)
            channels.append(item)
        providers = [{"id": key, "label": getattr(value, "label", key), "configured": value.configured(), "paid": getattr(value, "paid", True)} for key, value in self.providers.items()]
        return {"capabilities": [{"id": key, "label": label} for key, label in CAPABILITIES], "channels": channels, "providers": providers}


def build_catalog(settings) -> Catalog:
    from chatvideo.models import all_specs
    from chatvideo.providers import load_providers

    providers = load_providers(settings)
    specs = all_specs(settings)
    return Catalog(settings, [spec for spec in specs if spec.provider in providers], providers)


def parse_workers(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return [item for item in data if isinstance(item, dict) and item.get("id") and item.get("url")]
