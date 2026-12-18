"""A crash-safe work queue and outcome log for one person's job applications.

    jobs.csv            you edit this: company,role,url[,tier,location]
    .apply/queue.json   managed here: one entry per job with its state
    .apply/outcomes.jsonl   one line per attempt, append-only. The source of truth.

Design rules, each learned from a real failure:

* Every write is atomic (temp file + rename) and done under a lock. Two writers once
  overlapped and left a stray ']' that made the queue unreadable for 60 hours.
* The outcome log is append-only. A worker that crashes after submitting must still
  leave a trace, or the next worker applies a second time.
* A role that keeps hitting the same human-only wall (CAPTCHA, an account you own, a
  question you have not answered) is PARKED after a few tries instead of retried
  forever. Re-running walls cost real money and produced nothing.
"""

from __future__ import annotations

import csv
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

TERMINAL = {"SUBMITTED", "ALREADY-APPLIED", "SKIPPED-INELIGIBLE", "SKIPPED-DEAD",
            "SKIPPED-EXCLUDED"}
HUMAN_ONLY = {"BLOCKED-CAPTCHA", "BLOCKED-EXISTING-ACCOUNT", "BLOCKED-NEEDS-ANSWER",
              "BLOCKED-AUTOMATION-REJECTED", "DEFERRED-OTP"}
RETRYABLE = {"NOT-REACHED", "NOT-SUBMITTED-VALIDATOR-FAIL", "BLOCKED-SITE-DEFECT"}
ALL_STATUSES = TERMINAL | HUMAN_ONLY | RETRYABLE
PARK_AFTER = 3

# ATS tenants that reject or wall automation outright. Never queued; listed for you.
WALLED_DEFAULT = r"ashbyhq\.com|apply\.careers\.microsoft\.com"


def norm_url(u: str) -> str:
    return re.sub(r"[?#].*$", "", (u or "").strip().lower()).rstrip("/")


def tenant(url: str) -> str:
    """Group roles by the system that hosts them, so one worker per tenant at a time."""
    u = (url or "").lower()
    m = re.search(r"https?://([^/]+)", u)
    host = m.group(1) if m else u
    for pat, pre in ((r"greenhouse\.io/(?:embed/job_app\?for=)?([a-z0-9-]+)", "gh:"),
                     (r"lever\.co/([a-z0-9-]+)", "lever:")):
        m = re.search(pat, u)
        if m:
            return pre + m.group(1)
    return host


class Workspace:
    def __init__(self, root: str | Path = "."):
        self.root = Path(root).resolve()
        self.state = self.root / ".apply"
        self.state.mkdir(exist_ok=True)
        self.queue_path = self.state / "queue.json"
        self.outcomes_path = self.state / "outcomes.jsonl"
        self.lock_path = self.state / "queue.lock"

    # ---------- locking and atomic IO ----------
    def _lock(self):
        ws = self

        class _L:
            def __enter__(self_):
                for _ in range(1200):                       # wait up to ~60 s
                    try:
                        self_.fd = os.open(str(ws.lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
                        return self_
                    except (FileExistsError, PermissionError):
                        # PermissionError: on Windows a lock file that another process is
                        # in the middle of deleting reports "access denied", not "exists".
                        # It means the same thing here - someone holds it - so wait.
                        try:
                            if time.time() - ws.lock_path.stat().st_mtime > 120:
                                ws.lock_path.unlink(missing_ok=True)   # genuinely stale
                        except (FileNotFoundError, PermissionError):
                            pass
                        time.sleep(0.05)
                raise RuntimeError("queue lock busy for 60s - refusing to write unlocked")

            def __exit__(self_, *a):
                os.close(self_.fd)
                for _ in range(40):
                    try:
                        ws.lock_path.unlink(missing_ok=True)
                        return
                    except PermissionError:
                        time.sleep(0.05)
        return _L()

    def _write_json(self, path: Path, data) -> None:
        tmp = path.with_suffix(f".tmp{os.getpid()}")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        for attempt in range(40):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                # Windows refuses to replace a file another process has open for reading.
                # Readers hold it for milliseconds, so retry briefly.
                time.sleep(0.05)
        os.replace(tmp, path)

    def read_queue(self) -> list[dict]:
        if not self.queue_path.exists():
            return []
        for attempt in range(40):
            try:
                return json.loads(self.queue_path.read_text(encoding="utf-8"))
            except PermissionError:
                time.sleep(0.05)
        return json.loads(self.queue_path.read_text(encoding="utf-8"))

    # ---------- outcomes ----------
    def outcomes(self) -> list[dict]:
        if not self.outcomes_path.exists():
            return []
        out = []
        for line in self.outcomes_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue                                 # a torn last line is ignored
        return out

    def record(self, url: str, status: str, note: str = "", **extra) -> dict:
        status = status.upper()
        if status not in ALL_STATUSES:
            raise ValueError(f"unknown status {status!r}; use one of {sorted(ALL_STATUSES)}")
        if status in ("SUBMITTED", "SKIPPED-INELIGIBLE", "BLOCKED-NEEDS-ANSWER",
                      "BLOCKED-SITE-DEFECT") and len(note.strip()) < 20:
            raise ValueError(f"{status} needs evidence in the note: quote the confirmation, "
                             f"the disqualifying requirement, the question, or the failing control")
        row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "url": url, "status": status, "note": note, **extra}
        with open(self.outcomes_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return row

    def best_status(self) -> dict[str, str]:
        rank = {"SUBMITTED": 5, "ALREADY-APPLIED": 4, "SKIPPED-INELIGIBLE": 3, "SKIPPED-DEAD": 3,
                "SKIPPED-EXCLUDED": 3}
        best: dict[str, str] = {}
        for o in self.outcomes():
            k, st = norm_url(o.get("url", "")), o.get("status", "")
            if k not in best or rank.get(st, 1) > rank.get(best[k], 1):
                best[k] = st
        return best

    def human_block_counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for o in self.outcomes():
            if o.get("status") in HUMAN_ONLY:
                k = norm_url(o.get("url", ""))
                c[k] = c.get(k, 0) + 1
        return c

    # ---------- build / claim / release ----------
    def build(self, jobs_csv: str | Path, exclude_company: str = "", exclude_role: str = "",
              walled: str = WALLED_DEFAULT) -> dict:
        rows = list(csv.DictReader(Path(jobs_csv).read_text(encoding="utf-8-sig").splitlines()))
        need = {"company", "role", "url"}
        if rows and not need <= set(k.strip().lower() for k in rows[0]):
            raise ValueError(f"jobs.csv needs columns {sorted(need)}; found {list(rows[0])}")
        best, blocks = self.best_status(), self.human_block_counts()
        ex_co = re.compile(exclude_company, re.I) if exclude_company else None
        ex_ro = re.compile(exclude_role, re.I) if exclude_role else None
        walled_re = re.compile(walled, re.I) if walled else None
        stats = {"todo": 0, "done": 0, "parked": 0, "walled": 0, "excluded": 0}
        with self._lock():
            live = {norm_url(q["url"]): q for q in self.read_queue() if q.get("state") == "claimed"}
            pool, seen = [], set()
            for r in rows:
                r = {k.strip().lower(): (v or "").strip() for k, v in r.items()}
                url = r.get("url", "")
                k = norm_url(url)
                if not url.startswith("http") or k in seen:
                    continue
                seen.add(k)
                e = {"company": r.get("company", ""), "role": r.get("role", ""), "url": url,
                     "tier": r.get("tier", ""), "location": r.get("location", ""),
                     "tenant": tenant(url), "worker": None, "last": best.get(k)}
                if (ex_co and ex_co.search(e["company"])) or (ex_ro and ex_ro.search(e["role"])):
                    e["state"] = "excluded"
                elif best.get(k) in TERMINAL:
                    e["state"] = "done"
                elif walled_re and walled_re.search(url):
                    e["state"] = "walled"
                elif blocks.get(k, 0) >= PARK_AFTER:
                    e["state"] = "parked"
                else:
                    e["state"] = "todo"
                if k in live and e["state"] == "todo":
                    e["state"], e["worker"] = "claimed", live[k].get("worker")
                stats[e["state"] if e["state"] in stats else "todo"] += 1
                pool.append(e)
            # top tier first, then in sheet order
            pool.sort(key=lambda e: (0 if e["tier"].lower().startswith("top") else 1))
            self._write_json(self.queue_path, pool)
        return stats

    def claim(self, worker: str) -> dict | None:
        """Hand out ONE role. One role per worker, and never two workers on one tenant."""
        with self._lock():
            pool = self.read_queue()
            busy = {q["tenant"] for q in pool if q["state"] == "claimed" and q["worker"] != worker}
            got = None
            for q in pool:
                if q["state"] == "todo" and q["tenant"] not in busy:
                    q["state"], q["worker"] = "claimed", worker
                    got = q
                    break
            self._write_json(self.queue_path, pool)
        return got

    def release(self, worker: str) -> int:
        best = self.best_status()          # read the log OUTSIDE the lock: it can be large
        with self._lock():
            pool = self.read_queue()
            n = 0
            for q in pool:
                if q.get("worker") == worker and q["state"] == "claimed":
                    if best.get(norm_url(q["url"])) in TERMINAL:
                        q["state"] = "done"
                    else:
                        q["state"], q["worker"] = "todo", None
                        n += 1
            self._write_json(self.queue_path, pool)
        return n

    def status(self) -> dict:
        pool = self.read_queue()
        counts: dict[str, int] = {}
        for q in pool:
            counts[q["state"]] = counts.get(q["state"], 0) + 1
        outcomes: dict[str, int] = {}
        for st in self.best_status().values():
            outcomes[st] = outcomes.get(st, 0) + 1
        return {"queue": counts, "outcomes": outcomes}

    def needs_you(self) -> list[dict]:
        """Roles only a human can unblock, grouped so one action unlocks many."""
        latest: dict[str, dict] = {}
        for o in self.outcomes():
            latest[norm_url(o["url"])] = o
        by_url = {norm_url(q["url"]): q for q in self.read_queue()}
        out = []
        for k, o in latest.items():
            if o["status"] in HUMAN_ONLY and k in by_url:
                q = by_url[k]
                out.append({"tenant": q["tenant"], "company": q["company"], "role": q["role"],
                            "status": o["status"], "note": o.get("note", "")[:200]})
        return sorted(out, key=lambda x: (x["status"], x["tenant"]))
