"""Shared framework for external cleanup tools: adapter protocol, config storage, version/shape guard."""

from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar, Literal, Protocol

import httpx

from sweeparr.clients._base import ApiClient
from sweeparr.http import UpstreamError
from sweeparr.settings_store import SettingsStore

SCALARS = ("str", "int", "float", "bool", "null")


@dataclass
class ToolConfig:
    url: str | None = None
    api_key: str | None = None
    username: str | None = None
    password: str | None = None
    enabled: bool = False


def _config_key(tool_id: str) -> str:
    return f"tool.{tool_id}"


def load_tool_config(store: SettingsStore, tool_id: str) -> ToolConfig:
    value = store.get(_config_key(tool_id))
    if not isinstance(value, dict):
        return ToolConfig()
    return ToolConfig(
        url=value.get("url"),
        api_key=value.get("api_key"),
        username=value.get("username"),
        password=value.get("password"),
        enabled=bool(value.get("enabled", False)),
    )


def save_tool_config(store: SettingsStore, tool_id: str, cfg: ToolConfig) -> None:
    store.put(_config_key(tool_id), asdict(cfg))


@dataclass
class ToolJob:
    id: str
    name: str
    enabled: bool | None
    can_toggle: bool
    can_run: bool


@dataclass
class ToolStatus:
    reachable: bool
    version: str | None
    supported: bool
    writable: bool
    dry_run: bool | None
    running: bool | None
    last_run: str | None
    next_run: str | None
    last_result: str | None
    jobs: list[ToolJob] = field(default_factory=list)
    error: str | None = None


@dataclass
class ToolStat:
    label: str
    value: float | int | str
    format: Literal["number", "bytes", "text"]


@dataclass
class ToolSummary:
    stats: list[ToolStat]


@dataclass
class SettingsResult:
    values: dict
    writable: bool
    reason: str | None


@dataclass
class SaveResult:
    values: dict
    mismatches: list[str]  # dotted paths the tool stored differently from what was sent


class ToolAdapter(Protocol):
    """A controlled tool. An adapter may refine settings_shape / destructive_fields per instance in
    get_settings (e.g. for user-named groups); the settings PUT route always calls checked_settings first."""

    tool_id: ClassVar[str]
    name: ClassVar[str]
    supported_major: ClassVar[int]
    settings_shape: ClassVar[dict]  # recorded shape_of() of the supported settings payload
    destructive_fields: ClassVar[dict[str, str]]  # "dotted.path=value" -> confirm text
    needs_login: ClassVar[bool] = False  # True if the tool authenticates with username/password
    # True only if run/toggle are known to work on every version (the version guard is skipped for them)
    safe_across_versions: ClassVar[bool] = False

    def __init__(self, http: httpx.AsyncClient, cfg: ToolConfig) -> None: ...

    async def test(self) -> str: ...

    async def status(self) -> ToolStatus: ...

    async def summary(self, hours: int) -> ToolSummary: ...

    async def run(self, job_id: str | None) -> str: ...

    async def set_job_enabled(self, job_id: str, on: bool) -> None: ...

    async def confirm_for_job(self, job_id: str | None, enabled: bool | None) -> list[str]:
        """Confirm texts for a job toggle (enabled True/False) or a run (enabled None, job_id None =
        all enabled jobs) that would really remove downloads or files; [] when nothing to confirm."""
        ...

    async def get_settings(self) -> SettingsResult: ...

    async def put_settings(self, changes: dict) -> SaveResult: ...


class ToolClient(ApiClient):
    """ApiClient for tools: optional API key, and any non-JSON answer (e.g. a login page) is an UpstreamError."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        url: str,
        *,
        api_key: str | None = None,
        service: str = "tool",
        headers: dict[str, str] | None = None,
    ):
        super().__init__(http, url, api_key or "")
        self.service = service
        self._headers = {"X-Api-Key": api_key} if api_key else {}
        if headers:
            self._headers.update(headers)

    async def json(self, method: str, path: str, *, json=None, params=None) -> Any:
        """Call and decode JSON; empty bodies (e.g. 204) return None."""
        resp = await self._call(method, path, json=json, params=params)
        if not resp.content:
            return None
        content_type = resp.headers.get("content-type", "")
        if "json" not in content_type.lower():
            raise UpstreamError(
                self.service, resp.status_code, f"expected JSON, got '{content_type or 'unknown'}'"
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise UpstreamError(self.service, resp.status_code, f"invalid JSON: {exc}") from exc


# --- shape guard -----------------------------------------------------------------------------


def shape_of(value: Any) -> dict | list | str:
    """Structural type of a JSON value: dict -> {key: shape}, list -> [shape of first] or "list"."""
    if isinstance(value, dict):
        return {k: shape_of(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape_of(value[0])] if value else "list"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "str"


def _is_list_shape(shape: Any) -> bool:
    return shape == "list" or isinstance(shape, list)


def _shape_matches(recorded: Any, live: Any) -> bool:
    if recorded == live:
        return True
    if recorded in SCALARS and live in SCALARS:
        # null matches any scalar; .NET serializes whole-number floats as ints, so int ~ float
        return "null" in (recorded, live) or {recorded, live} == {"int", "float"}
    return False


def _shape_changes(recorded: Any, live: Any, path: str = "") -> list[tuple[str, str]]:
    """(dotted path, 'added' | 'removed' | 'retyped') for each structural difference."""
    if isinstance(recorded, dict) and isinstance(live, dict):
        out: list[tuple[str, str]] = []
        for key in recorded:
            sub = f"{path}.{key}" if path else key
            if key not in live:
                out.append((sub, "removed"))
            else:
                out.extend(_shape_changes(recorded[key], live[key], sub))
        for key in live:
            if key not in recorded:
                out.append((f"{path}.{key}" if path else key, "added"))
        return out
    if _is_list_shape(recorded) and _is_list_shape(live):
        if isinstance(recorded, list) and isinstance(live, list):
            return _shape_changes(recorded[0], live[0], f"{path}[]")
        return []  # an empty list matches any list
    return [] if _shape_matches(recorded, live) else [(path, "retyped")]


def shape_diff(recorded: Any, live: Any) -> list[str]:
    """Dotted paths added, removed or retyped between a recorded and a live shape."""
    return [path for path, _ in _shape_changes(recorded, live)]


def _major(version: str | None) -> int | None:
    if not version:
        return None
    try:
        return int(version.strip().lstrip("vV").split(".")[0])
    except ValueError:
        return None


def guard(adapter: ToolAdapter, version: str | None, live_settings: dict) -> tuple[bool, str | None]:
    """Writable only for the supported major version and the recorded settings shape."""
    name = adapter.name
    major = _major(version)
    if major is None:
        return False, f"{name} version is unknown — edit in {name}"
    if major != adapter.supported_major:
        return False, f"{name} {major}.x is not supported by this Sweeparr — edit in {name}"
    changes = _shape_changes(adapter.settings_shape, shape_of(live_settings))
    if changes:
        path, kind = changes[0]
        return False, f"{name} settings changed shape (field '{path}' {kind}) — edit in {name}"
    return True, None


def _change_problems(recorded: Any, changes: dict, path: str = "") -> list[str]:
    out: list[str] = []
    for key, new in changes.items():
        sub = f"{path}.{key}" if path else key
        if not isinstance(recorded, dict) or key not in recorded:
            out.append(sub)  # added field
        elif new is None and recorded[key] != "null":
            out.append(sub)  # null would slip past the destructive confirm ("path=value" never matches)
        elif isinstance(new, dict) and isinstance(recorded[key], dict):
            out.extend(_change_problems(recorded[key], new, sub))  # partial section is fine
        elif _shape_changes(recorded[key], shape_of(new), sub):
            out.append(sub)  # retyped, or a section replaced by a scalar
    return out


def _whole_floats_to_int(recorded: Any, changes: Any) -> Any:
    if isinstance(changes, dict):
        return {
            k: _whole_floats_to_int(recorded.get(k) if isinstance(recorded, dict) else None, v)
            for k, v in changes.items()
        }
    if recorded == "int" and isinstance(changes, float) and changes.is_integer():
        return int(changes)
    return changes


def normalize_changes(adapter: ToolAdapter, changes: dict) -> dict:
    """Whole-number floats sent for int-shaped fields become ints (JSON clients may send 0.0 for 0),
    so confirm checks compare "0" and the tool receives the int it validates."""
    return _whole_floats_to_int(adapter.settings_shape, changes)


def invalid_changes(adapter: ToolAdapter, changes: dict) -> list[str]:
    """Changed paths that don't fit the recorded settings shape (added, retyped, section wiped)."""
    return _change_problems(adapter.settings_shape, changes)


async def checked_settings(adapter: ToolAdapter) -> SettingsResult:
    """The adapter's settings with the version/shape guard applied on top."""
    result = await adapter.get_settings()
    status = await adapter.status()
    ok, reason = guard(adapter, status.version, result.values)
    return SettingsResult(
        values=result.values,
        writable=result.writable and ok,
        reason=result.reason or reason,
    )


# --- changes ---------------------------------------------------------------------------------


def diff_changes(before: dict, after: dict) -> dict:
    """Fields of `after` that differ from `before`, nested; dicts recurse, other values compare whole."""
    out: dict = {}
    for key, new in after.items():
        old = before.get(key) if isinstance(before, dict) else None
        if isinstance(new, dict) and isinstance(old, dict):
            sub = diff_changes(old, new)
            if sub:
                out[key] = sub
        elif key not in before or old != new:
            out[key] = new
    return out


def flatten(changes: dict, prefix: str = "") -> dict[str, Any]:
    """{"a": {"b": 1}} -> {"a.b": 1}."""
    out: dict[str, Any] = {}
    for key, value in changes.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict) and value:
            out.update(flatten(value, path))
        else:
            out[path] = value
    return out


def get_path(values: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(values, dict):
            return None
        values = values.get(part)
    return values


def format_value(value: Any) -> str:
    """JSON-ish text for a scalar: true/false/null, else str()."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return str(value)


def needs_confirm(adapter: ToolAdapter, changes: dict) -> list[str]:
    """Confirm texts for changed fields set to their destructive value ("path=value" keys)."""
    flat = flatten(changes)
    out: list[str] = []
    for key, text in adapter.destructive_fields.items():
        path, _, value = key.rpartition("=")
        if path in flat and format_value(flat[path]) == value and text not in out:
            out.append(text)
    return out
