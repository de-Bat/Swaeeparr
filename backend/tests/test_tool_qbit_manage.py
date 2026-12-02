import copy
import json
from pathlib import Path

import httpx
import pytest

from sweeparr import tools
from sweeparr.http import UpstreamError
from sweeparr.tools.base import ToolConfig, ToolStat, checked_settings, guard, invalid_changes, needs_confirm
from sweeparr.tools import qbit_manage as qbm
from sweeparr.tools.qbit_manage import COMMANDS, QbitManageTool

FIX = Path(__file__).parent / "fixtures" / "qbit_manage"
URL = "http://qbit-manage.local:8181"
RENDERED = ("commands", "settings", "share_limits", "recyclebin", "orphaned")


def load(name):
    data = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    assert data["source"] == "v5.0.0 source, hand-written"
    return data["body"]


class FakeQbitManage:
    """Serves the hand-written fixtures and stores config PUTs like qbit_manage does (whole file)."""

    def __init__(self):
        self.config = load("config")
        self.version = load("version")
        self.calls: list[tuple[str, str]] = []
        self.bodies: list[dict] = []
        self.headers: list[httpx.Headers] = []
        self.html = False
        self.timeout_run = False
        self.not_stored: list[tuple[str, str, str]] = []  # (section, group-or-key, key) the fake drops on PUT

    def handler(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append((method, path))
        self.headers.append(request.headers)
        body = json.loads(request.content) if request.content else None
        self.bodies.append(body)
        if self.html:
            return httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"})
        if request.headers.get("X-API-Key") != "KEY":
            return httpx.Response(401, text="Authentication required")
        if (method, path) == ("GET", "/api/version"):
            return httpx.Response(200, json=self.version)
        if (method, path) == ("GET", "/api/scheduler"):
            return httpx.Response(200, json=load("scheduler"))
        if (method, path) == ("GET", "/api/health_details"):
            return httpx.Response(200, json=load("health_details"))
        if (method, path) == ("GET", "/api/configs"):
            return httpx.Response(200, json=load("configs"))
        if path == "/api/configs/config.yml":
            if method == "GET":
                return httpx.Response(200, json=self.config)
            if method == "PUT":
                data = body["data"]
                for section, group, key in self.not_stored:
                    data[section][group][key] = self.config["data"][section][group][key]
                self.config["data"] = data
                return httpx.Response(200, json={"status": "success", "message": "updated", "backup_file": "b.yml"})
        if (method, path) == ("POST", "/api/run-command"):
            if self.timeout_run:
                raise httpx.ReadTimeout("timed out", request=request)
            return httpx.Response(200, json=load("run_command"))
        return httpx.Response(404, json={"detail": "Not found"})

    def puts(self) -> list[dict]:
        return [b for (m, p), b in zip(self.calls, self.bodies) if m == "PUT"]

    def runs(self) -> list[dict]:
        return [b for (m, p), b in zip(self.calls, self.bodies) if p == "/api/run-command"]


@pytest.fixture
def fake():
    return FakeQbitManage()


@pytest.fixture
async def tool(fake):
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        yield QbitManageTool(http, ToolConfig(url=URL + "/", api_key="KEY", enabled=True))


def test_registered():
    assert tools.TOOLS["qbit_manage"] is QbitManageTool
    assert (QbitManageTool.tool_id, QbitManageTool.name) == ("qbit_manage", "qbit_manage")
    assert QbitManageTool.supported_major == 5
    assert QbitManageTool.needs_login is False


async def test_api_key_header_sent(tool, fake):
    assert await tool.test() == "qbit_manage 5.0.0"
    assert fake.headers[-1]["X-API-Key"] == "KEY"


async def test_status_version_and_schedule(tool):
    st = await tool.status()
    assert st.reachable and st.supported and st.writable
    assert st.version == "5.0.0"
    assert st.dry_run is True
    assert st.running is False
    assert st.last_run == "2026-12-01T10:00:12"
    assert st.last_result == "success"
    assert st.next_run == "2026-12-01T10:30:00"
    assert [j.id for j in st.jobs] == list(COMMANDS)
    jobs = {j.id: j for j in st.jobs}
    assert jobs["rem_orphaned"].name == "Remove orphaned files"
    assert jobs["rem_orphaned"].enabled is True  # in the config's commands section
    assert jobs["recheck"].enabled is False


async def test_status_other_major_is_not_supported(tool, fake):
    fake.version["version"] = "6.0.0"
    st = await tool.status()
    assert (st.supported, st.writable) == (False, False)


async def test_summary_shows_last_run_result(tool):
    summary = await tool.summary(24)
    assert summary.stats == [ToolStat("Last scheduled run", "success", "text")]


async def test_run_command_sends_flags(tool, fake):
    message = await tool.run("rem_orphaned")
    assert fake.runs() == [{
        "config_file": "config.yml", "commands": ["rem_orphaned"], "dry_run": True,
        "skip_cleanup": False, "skip_qb_version_check": False,
    }]
    assert "executed" in message


async def test_run_dry_run_follows_config(tool, fake):
    fake.config["data"]["commands"]["dry_run"] = False
    await tool.run("tag_update")
    assert fake.runs()[-1]["dry_run"] is False


async def test_run_skip_flags_follow_config(tool, fake):
    # a web-API run ignores the config's commands section, so the adapter must send these too
    fake.config["data"]["commands"]["skip_cleanup"] = True
    fake.config["data"]["commands"]["skip_qb_version_check"] = True
    await tool.run("tag_update")
    assert fake.runs()[-1]["skip_cleanup"] is True
    assert fake.runs()[-1]["skip_qb_version_check"] is True


async def test_run_without_commands_section_is_dry_run_and_skips_cleanup(tool, fake):
    del fake.config["data"]["commands"]
    await tool.run("tag_update")
    body = fake.runs()[-1]
    assert body["dry_run"] is True and body["skip_cleanup"] is True  # unknown = keep
    assert body["skip_qb_version_check"] is False


async def test_run_missing_skip_cleanup_key_skips_cleanup(tool, fake):
    del fake.config["data"]["commands"]["skip_cleanup"]
    await tool.run("tag_update")
    assert fake.runs()[-1]["skip_cleanup"] is True


async def test_run_all_runs_commands_enabled_in_config(tool, fake):
    await tool.run(None)
    assert fake.runs() == [{
        "config_file": "config.yml",
        "commands": ["cat_update", "tag_update", "rem_orphaned", "share_limits"],
        "dry_run": True,
        "skip_cleanup": False,
        "skip_qb_version_check": False,
    }]


@pytest.mark.parametrize("job_id", ["dry_run", "skip_cleanup", "rem_orphaned\", \"x", "../configs", ""])
async def test_run_unknown_command_is_rejected_without_a_request(tool, fake, job_id):
    with pytest.raises(UpstreamError) as exc:
        await tool.run(job_id)
    assert exc.value.status == 400
    assert fake.runs() == []


async def test_run_is_sent_once_and_timeout_means_still_running(tool, fake):
    fake.timeout_run = True
    message = await tool.run("share_limits")
    assert len(fake.runs()) == 1  # a retried POST would queue a second run
    assert "still running" in message


async def test_jobs_are_commands_not_toggleable(tool, fake):
    st = await tool.status()
    assert all(not j.can_toggle and j.can_run for j in st.jobs)
    with pytest.raises(UpstreamError):
        await tool.set_job_enabled("rem_orphaned", False)
    assert fake.puts() == []


async def test_get_settings_from_config(tool):
    result = await tool.get_settings()
    values = result.values
    assert tuple(values) == RENDERED
    assert "qbt" not in values and "tracker" not in values  # credentials and free-form maps are not rendered
    assert values["commands"]["dry_run"] is True
    assert values["settings"]["rem_unregistered_grace_minutes"] == 10
    assert list(values["share_limits"]) == ["noHL", "default"]
    assert values["share_limits"]["noHL"]["share_limit_action"] == "Default"
    default = values["share_limits"]["default"]
    assert default["cleanup"] is False and default["max_ratio"] == -1
    assert default["share_limit_action"] is None and default["include_all_tags"] == []  # missing keys filled
    assert values["recyclebin"] == {
        "enabled": True, "empty_after_x_days": 60, "save_torrents": True, "split_by_category": False,
    }
    assert result.writable and result.reason is None
    assert guard(tool, "5.0.0", values) == (True, None)


async def test_checked_settings_unknown_key_is_read_only(tool, fake):
    fake.config["data"]["recyclebin"]["new_option"] = True
    result = await checked_settings(tool)
    assert result.writable is False
    assert "recyclebin.new_option" in result.reason


async def test_group_name_with_dot_is_read_only(tool, fake):
    fake.config["data"]["share_limits"]["tv.4k"] = {"priority": 5, "cleanup": False}
    result = await tool.get_settings()
    assert result.writable is False
    assert "tv.4k" in result.reason


async def test_changes_validated_against_live_groups(tool):
    await tool.get_settings()
    assert invalid_changes(tool, {"share_limits": {"noHL": {"max_ratio": 3}}}) == []
    assert invalid_changes(tool, {"share_limits": {"newgroup": {"cleanup": True}}}) == ["share_limits.newgroup"]
    assert invalid_changes(tool, {"qbt": {"host": "evil:8080"}}) == ["qbt"]


async def test_put_settings_preserves_unrendered_sections(tool, fake):
    before = copy.deepcopy(fake.config["data"])
    saved = await tool.put_settings(
        {"share_limits": {"noHL": {"max_ratio": 3.0}}, "orphaned": {"min_file_age_minutes": 60}}
    )
    assert len(fake.puts()) == 1
    sent = fake.puts()[0]["data"]
    for section in before:
        if section not in ("share_limits", "orphaned"):
            assert sent[section] == before[section], section  # incl. "<redacted>" and "!ENV" values
    assert sent["share_limits"]["noHL"]["max_ratio"] == 3.0
    assert sent["share_limits"]["default"] == before["share_limits"]["default"]  # no filled-in nulls written
    assert sent["orphaned"] == {**before["orphaned"], "min_file_age_minutes": 60}
    assert saved.values["share_limits"]["noHL"]["max_ratio"] == 3.0
    assert saved.mismatches == []


async def test_put_settings_adds_missing_key_to_group(tool, fake):
    await tool.put_settings({"share_limits": {"default": {"share_limit_action": "Stop"}}})
    assert fake.puts()[0]["data"]["share_limits"]["default"]["share_limit_action"] == "Stop"


async def test_put_settings_reports_mismatch_after_reread(tool, fake):
    fake.not_stored = [("share_limits", "noHL", "min_num_seeds")]
    saved = await tool.put_settings({"share_limits": {"noHL": {"min_num_seeds": 3, "limit_upload_speed": 500}}})
    assert saved.mismatches == ["share_limits.noHL.min_num_seeds"]
    assert saved.values["share_limits"]["noHL"]["limit_upload_speed"] == 500


async def test_put_settings_unknown_section_rejected(tool, fake):
    with pytest.raises(UpstreamError):
        await tool.put_settings({"qbt": {"host": "elsewhere:8080"}})
    with pytest.raises(UpstreamError):
        await tool.put_settings({"share_limits": {"newgroup": {"cleanup": False}}})
    assert fake.puts() == []


async def test_put_settings_refuses_cleanup_with_remove_action(tool, fake):
    with pytest.raises(UpstreamError) as exc:
        await tool.put_settings(
            {"share_limits": {"noHL": {"cleanup": True, "share_limit_action": "RemoveWithContent"}}}
        )
    assert "mutually exclusive" in exc.value.message
    assert fake.puts() == []


async def test_put_settings_refuses_creating_commands_section(tool, fake):
    del fake.config["data"]["commands"]
    with pytest.raises(UpstreamError):
        await tool.put_settings({"commands": {"recheck": True}})
    assert fake.puts() == []


async def test_destructive_share_limit_requires_confirm(tool):
    await tool.get_settings()  # destructive share-limit paths follow the live groups
    texts = needs_confirm(tool, {"share_limits": {"noHL": {"cleanup": True}}})
    assert len(texts) == 1 and "noHL" in texts[0] and "delete" in texts[0]
    texts = needs_confirm(tool, {"share_limits": {"default": {"share_limit_action": "RemoveWithContent"}}})
    assert len(texts) == 1 and "recycle bin" in texts[0]
    assert len(needs_confirm(tool, {"share_limits": {"default": {"share_limit_action": "Remove"}}})) == 1
    assert needs_confirm(tool, {"share_limits": {"noHL": {"cleanup": False, "share_limit_action": "Stop"}}}) == []


def test_destructive_fields_cover_dry_run_recyclebin_orphaned():
    changes = {
        "commands": {"dry_run": False, "rem_unregistered": True, "rem_orphaned": True, "share_limits": True},
        "settings": {"rem_unregistered_max_torrents": 0},
        "recyclebin": {"enabled": False, "empty_after_x_days": 0},
        "orphaned": {"empty_after_x_days": 0, "max_orphaned_files_to_delete": -1},
    }
    assert len(needs_confirm(QbitManageTool, changes)) == 9
    assert any("share limits" in t for t in needs_confirm(QbitManageTool, {"commands": {"share_limits": True}}))
    assert len(needs_confirm(QbitManageTool, {"settings": {"rem_unregistered_max_torrents": 0}})) == 1
    safe = {
        "commands": {"dry_run": True, "share_limits": False},
        "settings": {"rem_unregistered_max_torrents": 5},
        "recyclebin": {"enabled": True, "empty_after_x_days": 30},
    }
    assert needs_confirm(QbitManageTool, safe) == []


async def test_html_login_page_is_an_error(tool, fake):
    fake.html = True
    with pytest.raises(UpstreamError):
        await tool.status()
    with pytest.raises(UpstreamError):
        await tool.test()


async def test_rejected_api_key_is_upstream_error(fake):
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        bad = QbitManageTool(http, ToolConfig(url=URL, api_key="WRONG", enabled=True))
        with pytest.raises(UpstreamError) as exc:
            await bad.test()
    assert exc.value.status == 401


# ---- confirm for runs (I5) ----------------------------------------------------------------


async def test_run_confirm_empty_while_dry_run_on_or_unknown(tool, fake):
    assert await tool.confirm_for_job("rem_unregistered", None) == []
    del fake.config["data"]["commands"]["dry_run"]
    assert await tool.confirm_for_job("rem_unregistered", None) == []  # run sends dry_run=true
    del fake.config["data"]["commands"]
    assert await tool.confirm_for_job(None, None) == []


async def test_run_confirm_names_deleting_commands_when_dry_run_off(tool, fake):
    commands = fake.config["data"]["commands"]
    commands["dry_run"], commands["skip_cleanup"] = False, True
    (text,) = await tool.confirm_for_job("rem_unregistered", None)
    assert "Remove unregistered torrents" in text and "really remove unregistered torrents" in text
    assert await tool.confirm_for_job("tag_update", None) == []
    assert await tool.confirm_for_job("tag_nohardlinks", None) == []  # v5: tagging only
    texts = await tool.confirm_for_job(None, None)  # enabled: cat/tag update, rem_orphaned, share_limits
    assert len(texts) == 2 and "orphaned" in texts[0] and "share limits" in texts[1]
    assert await tool.confirm_for_job("rem_orphaned", True) == []  # toggles are refused anyway


async def test_run_confirm_mentions_cleanup_when_not_skipped(tool, fake):
    fake.config["data"]["commands"]["dry_run"] = False  # fixture: skip_cleanup false
    texts = await tool.confirm_for_job("tag_update", None)
    assert texts == [qbm.CLEANUP_TEXT]
