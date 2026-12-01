import httpx
import pytest

from sweeparr.http import UpstreamError
from sweeparr.tools.base import (
    ToolClient,
    diff_changes,
    guard,
    needs_confirm,
    normalize_changes,
    shape_diff,
    shape_of,
    invalid_changes,
)


class Adapter:
    tool_id = "fake"
    name = "Fake"
    supported_major = 2
    settings_shape = {"general": {"dryRun": "bool", "interval": "int", "note": "str"}}
    destructive_fields = {"general.dryRun=false": "Dry run off: Fake will really delete files"}


LIVE = {"general": {"dryRun": True, "interval": 5, "note": None}}


def test_shape_of_recursive():
    assert shape_of({"a": [1], "b": [], "c": {"d": 1.5, "e": None, "f": True}}) == {
        "a": ["int"],
        "b": "list",
        "c": {"d": "float", "e": "null", "f": "bool"},
    }


def test_shape_diff_detects_added_removed_retyped():
    recorded = {"general": {"dryRun": "bool", "interval": "int", "note": "str"}, "gone": "str"}
    live = shape_of({"general": {"dryRun": "yes", "interval": 5, "note": None, "extra": 1}})
    assert sorted(shape_diff(recorded, live)) == [
        "general.dryRun",  # retyped bool -> str
        "general.extra",  # added
        "gone",  # removed
    ]
    assert shape_diff(Adapter.settings_shape, shape_of(LIVE)) == []  # null matches any scalar


def test_guard_ok():
    assert guard(Adapter(), "2.4.1", LIVE) == (True, None)


def test_guard_major_mismatch_read_only():
    ok, reason = guard(Adapter(), "3.0.0", LIVE)
    assert ok is False
    assert reason == "Fake 3.x is not supported by this Sweeparr — edit in Fake"


def test_guard_shape_mismatch_read_only():
    live = {"general": {**LIVE["general"], "x": 1}}
    ok, reason = guard(Adapter(), "2.0", live)
    assert ok is False
    assert reason == "Fake settings changed shape (field 'general.x' added) — edit in Fake"


def test_guard_unknown_version_read_only():
    for version in (None, "", "abc"):
        ok, reason = guard(Adapter(), version, LIVE)
        assert ok is False and reason


def test_diff_changes_nested_only_changed():
    before = {"general": {"dryRun": True, "interval": 5}, "jobs": {"a": {"on": True}}, "x": [1]}
    after = {"general": {"dryRun": False, "interval": 5}, "jobs": {"a": {"on": True}}, "x": [1, 2]}
    assert diff_changes(before, after) == {"general": {"dryRun": False}, "x": [1, 2]}
    assert diff_changes(before, before) == {}
    assert diff_changes(before, {"general": {"interval": 6}}) == {"general": {"interval": 6}}


def test_needs_confirm_only_on_destructive_value():
    text = "Dry run off: Fake will really delete files"
    assert needs_confirm(Adapter(), {"general": {"dryRun": False}}) == [text]
    assert needs_confirm(Adapter(), {"general": {"dryRun": True}}) == []
    assert needs_confirm(Adapter(), {"general": {"interval": 1}}) == []


async def test_tool_client_html_is_upstream_error():
    def handler(request):
        return httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ToolClient(http, "http://t", service="fake")
        with pytest.raises(UpstreamError):
            await client.json("GET", "/api/x")


async def test_tool_client_json_ok():
    def handler(request):
        assert request.headers["X-Api-Key"] == "k"
        return httpx.Response(200, json={"a": 1})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ToolClient(http, "http://t/", api_key="k", service="fake")
        assert await client.json("GET", "/api/x") == {"a": 1}


def test_shape_int_and_float_match():
    assert shape_diff({"a": "float", "b": "int"}, shape_of({"a": 5, "b": 2.5})) == []
    assert guard(Adapter(), "2.0", {"general": {"dryRun": True, "interval": 5.0, "note": "x"}})[0]


def test_invalid_changes_against_recorded_shape():
    a = Adapter()
    assert invalid_changes(a, {"general": {"dryRun": False}}) == []
    assert invalid_changes(a, {"general": {"interval": 7.5}}) == []
    assert invalid_changes(a, {"general": None}) == ["general"]  # dict -> scalar
    assert invalid_changes(a, {"general": "x"}) == ["general"]
    assert invalid_changes(a, {"general": {"dryRun": "no"}}) == ["general.dryRun"]  # retyped
    assert invalid_changes(a, {"general": {"bogus": 1}}) == ["general.bogus"]  # added
    assert invalid_changes(a, {"other": 1}) == ["other"]
    assert invalid_changes(a, {"general": {"dryRun": True, "interval": 1}}) == []  # partial section ok


def test_normalize_changes_whole_floats_to_int_for_int_fields():
    a = Adapter()
    out = normalize_changes(a, {"general": {"interval": 0.0, "note": "1.0", "dryRun": False}})
    assert out == {"general": {"interval": 0, "note": "1.0", "dryRun": False}}
    assert type(out["general"]["interval"]) is int
    assert normalize_changes(a, {"general": {"interval": 7.5}}) == {"general": {"interval": 7.5}}
    assert normalize_changes(a, {"other": 2.0}) == {"other": 2.0}  # unknown paths untouched
