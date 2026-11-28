from sweeparr import scheduler as sched
from sweeparr.api.system import SCAN_KEY
from sweeparr.db import get_session
from sweeparr.settings_store import SettingsStore

API = "/api/v1"


def test_job_registered_at_default_time(client, app):
    job = app.state.scheduler.get_job("scan")
    assert job is not None
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert (fields["hour"], fields["minute"]) == ("3", "30")
    assert job.coalesce is True and job.max_instances == 1 and job.misfire_grace_time == 3600
    nxt = job.next_run_time
    assert (nxt.hour, nxt.minute) == (3, 30)
    assert app.state.next_scan_run() == nxt.isoformat()


def test_reschedule_changes_next_run(authed, app):
    before = app.state.next_scan_run()
    body = authed.get(f"{API}/settings/general").json()
    body["scanTime"] = "04:45"
    assert authed.put(f"{API}/settings/general", json=body).status_code == 200
    after = app.state.scheduler.get_job("scan").next_run_time
    assert (after.hour, after.minute) == (4, 45)
    assert app.state.next_scan_run() != before
    tasks = authed.get(f"{API}/system/tasks").json()
    assert tasks[0]["nextRun"] == after.isoformat()


def test_invalid_scan_time_rejected_and_job_unchanged(authed, app):
    body = authed.get(f"{API}/settings/general").json()
    body["scanTime"] = "24:00"
    assert authed.put(f"{API}/settings/general", json=body).status_code == 422
    assert app.state.scheduler.get_job("scan").next_run_time.hour == 3


def test_tz_env_is_used(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Jerusalem")
    assert str(sched.get_timezone()) == "Asia/Jerusalem"
    monkeypatch.setenv("TZ", "Not/AZone")
    assert sched.get_timezone() is not None


async def test_job_records_skipped_when_jellyfin_missing(client, app):
    await sched.run_scheduled_scan(app)
    with get_session() as s:
        saved = SettingsStore(s).get(SCAN_KEY)
    assert saved["lastRun"] and "Jellyfin not configured" in saved["result"]["error"]
    assert app.state.scan_task is None


def test_scheduler_stopped_after_shutdown(app, client):
    scheduler = app.state.scheduler
    assert scheduler.running
    client.__exit__(None, None, None)
    assert not scheduler.running
    client.__enter__()  # fixture teardown exits again
