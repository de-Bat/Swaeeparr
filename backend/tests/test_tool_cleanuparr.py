import copy
import json
from pathlib import Path

import httpx
import pytest

from sweeparr import tools
from sweeparr.http import UpstreamError
from sweeparr.tools.base import ToolConfig, ToolStat, guard, needs_confirm, shape_of
from sweeparr.tools.cleanuparr import CleanuparrTool

FIX = Path(__file__).parent / "fixtures" / "cleanuparr"
URL = "http://cleanuparr.local:11011"
SECTIONS = ("general", "queue_cleaner", "malware_blocker", "download_cleaner", "blacklist_sync")
# what each section's PUT actually stores (from the v2.11.3 controllers); everything else is ignored
STORED = {"download_cleaner": ("enabled", "cronExpression", "useAdvancedScheduling", "ignoredDownloads"),
          "blacklist_sync": ("enabled", "blacklistPath")}


def load(name):
    data = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    assert data["source"] == "v2.11.3 source, hand-written"
    return data["body"]


class FakeCleanuparr:
    """Serves the hand-written fixtures and stores section PUTs like Cleanuparr does."""

    def __init__(self):
        self.config = {s: load(s) for s in SECTIONS}
        self.calls: list[tuple[str, str]] = []
        self.puts: dict[str, dict] = {}
        self.headers: list[httpx.Headers] = []
        self.html = False
        self.status = load("status")

    def handler(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append((method, path))
        self.headers.append(request.headers)
        if self.html:
            return httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"})
        if request.headers.get("X-Api-Key") != "KEY":
            return httpx.Response(401)
        if (method, path) == ("GET", "/api/status"):
            return httpx.Response(200, json=self.status)
        if (method, path) == ("GET", "/api/jobs"):
            return httpx.Response(200, json=load("jobs"))
        if (method, path) == ("GET", "/api/v2/stats"):
            return httpx.Response(200, json=load("stats"))
        if method == "POST" and path.startswith("/api/jobs/") and path.endswith("/trigger"):
            job = path.split("/")[3]
            return httpx.Response(200, json={"message": f"Job '{job}' triggered successfully for one-time execution"})
        if path.startswith("/api/configuration/"):
            section = path.rsplit("/", 1)[1]
            if method == "GET":
                return httpx.Response(200, json=self.config[section])
            if method == "PUT":
                body = json.loads(request.content)
                self.puts[section] = body
                for key in STORED.get(section, body.keys()):
                    self.config[section][key] = body[key]
                return httpx.Response(200, json={"message": f"{section} configuration updated successfully"})
        return httpx.Response(404, json={"title": "not found"})


@pytest.fixture
def fake():
    return FakeCleanuparr()


@pytest.fixture
async def tool(fake):
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        yield CleanuparrTool(http, ToolConfig(url=URL + "/", api_key="KEY", enabled=True))


def test_registered():
    assert tools.TOOLS["cleanuparr"] is CleanuparrTool
    assert (CleanuparrTool.tool_id, CleanuparrTool.name) == ("cleanuparr", "Cleanuparr")
    assert CleanuparrTool.supported_major == 2
    assert CleanuparrTool.needs_login is False


def test_settings_shape_matches_fixtures():
    merged = {s: load(s) for s in SECTIONS}
    merged["download_cleaner"] = {k: merged["download_cleaner"][k] for k in STORED["download_cleaner"]}
    del merged["general"]["auth"]
    assert CleanuparrTool.settings_shape == shape_of(merged)


async def test_api_key_header_sent(tool, fake):
    assert await tool.test() == "Cleanuparr 2.11.3.0"
    assert fake.headers[-1]["X-Api-Key"] == "KEY"


async def test_status_parses_version_dry_run_jobs(tool):
    st = await tool.status()
    assert st.reachable and st.supported and st.writable
    assert st.version == "2.11.3.0"
    assert st.dry_run is True
    assert st.running is False
    assert st.last_run == "2026-12-01T09:55:00+00:00"
    assert st.next_run == "2026-12-01T10:00:00+00:00"
    jobs = {j.id: j for j in st.jobs}
    assert list(jobs) == [
        "QueueCleaner", "MalwareBlocker", "DownloadCleaner", "BlacklistSynchronizer", "SeekerJob",
        "CustomFormatScoreSyncer",
    ]
    assert jobs["QueueCleaner"].name == "Queue cleaner"
    assert (jobs["QueueCleaner"].enabled, jobs["QueueCleaner"].can_toggle, jobs["QueueCleaner"].can_run) == (
        True, True, True)
    assert jobs["MalwareBlocker"].enabled is False
    assert (jobs["SeekerJob"].enabled, jobs["SeekerJob"].can_toggle, jobs["SeekerJob"].can_run) == (
        None, False, False)
    assert (jobs["CustomFormatScoreSyncer"].can_toggle, jobs["CustomFormatScoreSyncer"].can_run) == (False, True)


async def test_status_other_major_is_not_supported(tool, fake):
    fake.status["application"]["version"] = "3.0.0.0"
    st = await tool.status()
    assert (st.supported, st.writable) == (False, False)


async def test_summary_from_stats(tool, fake):
    summary = await tool.summary(24)
    assert summary.stats == [
        ToolStat("Removed downloads", 12, "number"),
        ToolStat("Strikes", 31, "number"),
        ToolStat("Cleaned downloads", 5, "number"),
    ]
    assert ("GET", "/api/v2/stats") in fake.calls


async def test_summary_sends_hours_and_excludes_dry_run(fake):
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return fake.handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await CleanuparrTool(http, ToolConfig(url=URL, api_key="KEY", enabled=True)).summary(48)
    assert seen == {"hours": "48", "includeDryRun": "false"}


async def test_run_job_calls_trigger_route(tool, fake):
    message = await tool.run("QueueCleaner")
    assert ("POST", "/api/jobs/QueueCleaner/trigger") in fake.calls
    assert "triggered" in message


async def test_run_all_triggers_only_enabled_jobs(tool, fake):
    await tool.run(None)
    triggered = [p for m, p in fake.calls if m == "POST"]
    assert triggered == ["/api/jobs/QueueCleaner/trigger", "/api/jobs/DownloadCleaner/trigger"]


async def test_toggle_job(tool, fake):
    await tool.set_job_enabled("MalwareBlocker", True)
    assert list(fake.puts) == ["malware_blocker"]
    sent = fake.puts["malware_blocker"]
    expected = load("malware_blocker")
    expected["enabled"] = True
    assert sent == expected  # whole section, only `enabled` changed
    assert fake.config["malware_blocker"]["enabled"] is True


async def test_toggle_unknown_job_is_rejected(tool, fake):
    with pytest.raises(UpstreamError):
        await tool.set_job_enabled("SeekerJob", True)
    assert fake.puts == {}


async def test_get_settings_merges_sections(tool):
    result = await tool.get_settings()
    assert set(result.values) == set(SECTIONS)
    assert result.values["general"]["dryRun"] is True
    assert result.values["queue_cleaner"]["failedImport"]["maxStrikes"] == 3
    assert "clients" not in result.values["download_cleaner"]
    assert result.writable and result.reason is None
    assert guard(CleanuparrTool, "2.11.3.0", result.values) == (True, None)


async def test_put_settings_sends_only_changed_section(tool, fake):
    saved = await tool.put_settings({"queue_cleaner": {"failedImport": {"maxStrikes": 5}}})
    assert list(fake.puts) == ["queue_cleaner"]
    expected = load("queue_cleaner")
    expected["failedImport"]["maxStrikes"] = 5
    assert fake.puts["queue_cleaner"] == expected
    assert saved.values["queue_cleaner"]["failedImport"]["maxStrikes"] == 5
    general = load("general")
    del general["auth"]
    assert saved.values["general"] == general
    assert saved.mismatches == []


async def test_put_settings_download_cleaner_sends_global_fields_only(tool, fake):
    await tool.put_settings({"download_cleaner": {"enabled": False}})
    assert fake.puts["download_cleaner"] == {
        "enabled": False, "cronExpression": "0 0 * * * ?", "useAdvancedScheduling": False, "ignoredDownloads": ["keep-me"],
    }


async def test_put_settings_reports_mismatch_after_reread(tool, fake):
    # blacklist_sync's PUT does not store cronExpression, so the re-read differs from what was sent
    saved = await tool.put_settings(
        {"blacklist_sync": {"cronExpression": "0 0 0 * * ?", "blacklistPath": "https://example.com/b.txt"}}
    )
    assert saved.mismatches == ["blacklist_sync.cronExpression"]
    assert saved.values["blacklist_sync"]["blacklistPath"] == "https://example.com/b.txt"


async def test_put_settings_unknown_section_rejected(tool, fake):
    with pytest.raises(UpstreamError):
        await tool.put_settings({"seeker": {"enabled": True}})
    assert fake.puts == {}


def test_destructive_fields_need_confirm():
    changes = copy.deepcopy({
        "general": {"dryRun": False},
        "queue_cleaner": {"failedImport": {"deletePrivate": True}, "errored": {"deletePrivate": True}},
        "malware_blocker": {"deletePrivate": True, "deleteIfAnyFileBlocked": True},
    })
    texts = needs_confirm(CleanuparrTool, changes)
    assert len(texts) == 5
    assert any("Dry run off" in t for t in texts)
    assert needs_confirm(CleanuparrTool, {"general": {"dryRun": True}}) == []


async def test_html_login_page_is_unreachable_error(tool, fake):
    fake.html = True
    with pytest.raises(UpstreamError):
        await tool.status()
    with pytest.raises(UpstreamError):
        await tool.test()


async def test_rejected_api_key_is_upstream_error(fake):
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        bad = CleanuparrTool(http, ToolConfig(url=URL, api_key="WRONG", enabled=True))
        with pytest.raises(UpstreamError) as exc:
            await bad.test()
    assert exc.value.status == 401


@pytest.mark.parametrize("job_id", ["../configuration/strikes/purge?x=", "SeekerJob", "Nope", "QueueCleaner/../x"])
async def test_run_rejects_unknown_or_untriggerable_job(tool, fake, job_id):
    with pytest.raises(UpstreamError):
        await tool.run(job_id)
    assert [c for c in fake.calls if c[0] == "POST"] == []


async def test_auth_block_hidden_from_settings(tool):
    result = await tool.get_settings()
    assert "auth" not in result.values["general"]
    assert "auth" not in CleanuparrTool.settings_shape["general"]


async def test_auth_change_rejected(tool, fake):
    from sweeparr.tools.base import invalid_changes

    change = {"general": {"auth": {"disableAuthForLocalAddresses": True}}}
    assert invalid_changes(CleanuparrTool, change) == ["general.auth"]
    with pytest.raises(UpstreamError):
        await tool.put_settings(change)
    assert fake.puts == {}


async def test_general_save_sends_live_auth_unchanged(tool, fake):
    fake.config["general"]["auth"]["trustedNetworks"] = ["10.0.0.0/8"]
    live_auth = copy.deepcopy(fake.config["general"]["auth"])
    await tool.put_settings({"general": {"httpTimeout": 50}})
    assert fake.puts["general"]["auth"] == live_auth
    assert fake.puts["general"]["httpTimeout"] == 50


def test_dry_run_confirm_mentions_history_purge():
    text = CleanuparrTool.destructive_fields["general.dryRun=false"]
    assert "dry-run history" in text


# ---- confirm for job toggles / runs (I5) --------------------------------------------------


async def test_job_confirm_empty_while_dry_run_on(tool, fake):
    assert fake.config["general"]["dryRun"] is True
    assert await tool.confirm_for_job("QueueCleaner", True) == []
    assert await tool.confirm_for_job(None, None) == []


async def test_job_confirm_when_dry_run_off(tool, fake):
    fake.config["general"]["dryRun"] = False
    (text,) = await tool.confirm_for_job("MalwareBlocker", True)
    assert text.startswith("Turning on Malware blocker: dry run is off")
    assert await tool.confirm_for_job("MalwareBlocker", False) == []  # pausing never deletes
    (text,) = await tool.confirm_for_job("QueueCleaner", None)
    assert text.startswith("Running Queue cleaner: dry run is off")
    # run all = the enabled cleaning jobs (queue + download cleaner in the fixtures)
    texts = await tool.confirm_for_job(None, None)
    assert [t.split(":")[0] for t in texts] == ["Running Queue cleaner", "Running Download cleaner"]
    # jobs that never remove downloads need no confirm
    assert await tool.confirm_for_job("BlacklistSynchronizer", True) == []
    assert await tool.confirm_for_job("CustomFormatScoreSyncer", None) == []


async def test_job_confirm_unknown_dry_run_confirms(tool, fake):
    del fake.config["general"]["dryRun"]
    assert len(await tool.confirm_for_job("DownloadCleaner", True)) == 1


async def test_enabling_cleaning_job_in_settings_needs_confirm_when_dry_run_off(tool, fake):
    await tool.get_settings()
    assert needs_confirm(tool, {"queue_cleaner": {"enabled": True}}) == []  # dry run on
    fake.config["general"]["dryRun"] = False
    await tool.get_settings()
    texts = needs_confirm(
        tool, {s: {"enabled": True} for s in ("queue_cleaner", "malware_blocker", "download_cleaner", "blacklist_sync")}
    )
    assert [t.split(" on while")[0] for t in texts] == ["Queue cleaner", "Malware blocker", "Download cleaner"]
    assert needs_confirm(tool, {"queue_cleaner": {"enabled": False}}) == []
