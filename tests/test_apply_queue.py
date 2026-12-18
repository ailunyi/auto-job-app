"""Queue guarantees: never corrupt, never apply twice, never re-grind a human-only wall."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from apply_agent.queue import PARK_AFTER, Workspace

CSV = """company,role,url,tier
Acme,SWE Intern,https://acme.example.com/jobs/1,top
Acme,ML Intern,https://acme.example.com/jobs/2,good
Globex,Backend Intern,https://boards.greenhouse.io/globex/jobs/9,top
Hooli,Data Scientist Intern,https://hooli.example.com/jobs/3,good
Initech,Intern,https://jobs.ashbyhq.com/initech/abc,good
"""


@pytest.fixture()
def ws(tmp_path):
    (tmp_path / "jobs.csv").write_text(CSV, encoding="utf-8")
    w = Workspace(tmp_path)
    w.build(tmp_path / "jobs.csv")
    return w


def test_build_queues_and_walls(ws):
    states = {q["url"]: q["state"] for q in ws.read_queue()}
    assert states["https://jobs.ashbyhq.com/initech/abc"] == "walled"
    assert sum(1 for s in states.values() if s == "todo") == 4


def test_top_tier_first(ws):
    first_two = [q["tier"] for q in ws.read_queue()[:2]]
    assert first_two == ["top", "top"]


def test_exclusions(tmp_path):
    (tmp_path / "jobs.csv").write_text(CSV, encoding="utf-8")
    w = Workspace(tmp_path)
    stats = w.build(tmp_path / "jobs.csv", exclude_company="globex", exclude_role="data scien")
    assert stats["excluded"] == 2


def test_one_worker_per_tenant(ws):
    a = ws.claim("w1")
    b = ws.claim("w2")
    assert a and b and a["tenant"] != b["tenant"]


def test_submitted_is_never_handed_out_again(ws, tmp_path):
    job = ws.claim("w1")
    ws.record(job["url"], "SUBMITTED", note="Thank you for applying. We received your application.")
    ws.release("w1")
    ws.build(tmp_path / "jobs.csv")
    again = [q for q in ws.read_queue() if q["url"] == job["url"]][0]
    assert again["state"] == "done"


def test_unfinished_job_goes_back_to_todo(ws):
    job = ws.claim("w1")
    assert ws.release("w1") == 1
    assert [q for q in ws.read_queue() if q["url"] == job["url"]][0]["state"] == "todo"


def test_human_only_wall_is_parked_after_retries(ws, tmp_path):
    url = "https://acme.example.com/jobs/1"
    for _ in range(PARK_AFTER):
        ws.record(url, "BLOCKED-CAPTCHA", note="hCaptcha on the login page")
    ws.build(tmp_path / "jobs.csv")
    assert [q for q in ws.read_queue() if q["url"] == url][0]["state"] == "parked"
    assert any(r["status"] == "BLOCKED-CAPTCHA" for r in ws.needs_you())


def test_claims_without_evidence_are_refused(ws):
    with pytest.raises(ValueError):
        ws.record("https://acme.example.com/jobs/1", "SUBMITTED", note="done")
    with pytest.raises(ValueError):
        ws.record("https://acme.example.com/jobs/1", "WHATEVER", note="x" * 40)


def test_concurrent_writers_never_corrupt_the_queue(tmp_path):
    """Nine processes building, claiming and releasing at once - the exact collision
    that once left a stray ']' and stalled a real campaign for 60 hours."""
    (tmp_path / "jobs.csv").write_text(CSV, encoding="utf-8")
    Workspace(tmp_path).build(tmp_path / "jobs.csv")
    code = (
        "import sys;from apply_agent.queue import Workspace;"
        "w=Workspace(sys.argv[1]);op=sys.argv[2];"
        "w.build(sys.argv[1]+'/jobs.csv') if op=='build' else (w.claim(op), w.release(op))"
    )
    src = str(Path(__file__).resolve().parents[1] / "src")
    env = {**__import__("os").environ, "PYTHONPATH": src}
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), op], env=env)
             for op in ["build", "build", "build", "s1", "s2", "s3", "s4", "s5", "s6"]]
    for p in procs:
        assert p.wait(timeout=120) == 0
    pool = json.loads((tmp_path / ".apply" / "queue.json").read_text(encoding="utf-8"))
    assert len(pool) == 5
    assert not any(q["state"] == "claimed" for q in pool)
    assert not list((tmp_path / ".apply").glob("queue.tmp*"))
