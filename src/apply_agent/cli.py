"""apply-agent: the command line your agent (and you) use.

    apply-agent init                     create profile.yaml, answers.yaml, jobs.csv
    apply-agent doctor                   check your files before running anything
    apply-agent build                    jobs.csv -> work queue
    apply-agent next --worker w1         claim one job and print its agent brief
    apply-agent validate run_check.json  PASS/FAIL gate before Submit
    apply-agent record URL STATUS --note "..."
    apply-agent release --worker w1      hand back an unfinished job
    apply-agent status                   counts
    apply-agent needs-you                what only you can unblock
    apply-agent playbook                 print the agent rules
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from importlib import resources
from pathlib import Path

from . import __version__
from .brief import build_brief, capture_js_path, playbook_text
from .profile import ProfileError, check_profile, load_profile
from .queue import ALL_STATUSES, Workspace
from .validator import validate_file

TEMPLATES = ("profile.example.yaml", "answers.example.yaml", "jobs.example.csv")


def _paths(a) -> tuple[Path, Path, Path]:
    root = Path(a.dir).resolve()
    return root, root / a.profile, root / a.answers


def _load(a):
    root, pp, ap = _paths(a)
    if not pp.exists():
        sys.exit(f"no {pp.name} in {root}. Run `apply-agent init` first.")
    try:
        return root, pp, ap, load_profile(pp, ap if ap.exists() else None)
    except ProfileError as e:
        sys.exit(f"{pp.name}: {e}")


def cmd_init(a) -> int:
    root = Path(a.dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    data = resources.files("apply_agent").joinpath("data")
    for name in TEMPLATES:
        dest = root / name.replace(".example", "")
        if dest.exists():
            print(f"  keep  {dest.name} (already exists)")
            continue
        dest.write_text(data.joinpath(name).read_text(encoding="utf-8"), encoding="utf-8")
        print(f"  wrote {dest.name}")
    gi = root / ".gitignore"
    rules = "\n# apply-agent: personal data, never commit\nprofile.yaml\nanswers.yaml\njobs.csv\n.apply/\n*_review.txt\n*_check.json\n"
    if not gi.exists() or "apply-agent: personal data" not in gi.read_text(encoding="utf-8"):
        with open(gi, "a", encoding="utf-8") as fh:
            fh.write(rules)
        print("  wrote .gitignore rules (your personal files are never committed)")
    print("\nNext: fill in profile.yaml and answers.yaml, add jobs to jobs.csv, then run\n"
          "  apply-agent doctor")
    return 0


def cmd_doctor(a) -> int:
    root, pp, ap, prof = _load(a)
    problems = check_profile(prof)
    if not ap.exists():
        problems.append(f"{ap.name} not found. Every non-profile question will be blocked.")
    jobs = root / a.jobs
    if not jobs.exists():
        problems.append(f"{jobs.name} not found")
    asks = [k for k, v in prof.answers.items() if v == "ASK"]
    print(f"profile : {prof.first_name} {prof.last_name} <{prof.email}>")
    print(f"jobs    : {len(prof.jobs)} paid position(s): {', '.join(j.company for j in prof.jobs) or '-'}")
    print(f"resumes : {len(prof.resumes)}")
    print(f"answers : {len(prof.answers)} decided/flagged, {len(prof.approved_free_text)} approved essays")
    if asks:
        print(f"undecided (agents will stop on these): {', '.join(asks)}")
    if problems:
        print("\nPROBLEMS:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\nOK - ready to build the queue.")
    return 0


def cmd_build(a) -> int:
    ws = Workspace(a.dir)
    stats = ws.build(Path(a.dir) / a.jobs, exclude_company=a.exclude_company,
                     exclude_role=a.exclude_role)
    print("queue built:", ", ".join(f"{k}={v}" for k, v in stats.items()))
    return 0


def cmd_next(a) -> int:
    root, pp, ap, prof = _load(a)
    ws = Workspace(root)
    job = ws.claim(a.worker)
    if not job:
        print("nothing to claim", file=sys.stderr)
        return 3
    run_id = f"{a.worker}_{datetime.now().strftime('%y%m%d%H%M%S')}"
    brief = build_brief(job, prof, root, run_id, pp, ap)
    if a.out:
        Path(a.out).write_text(brief, encoding="utf-8")
        print(json.dumps({"run_id": run_id, "brief": a.out, **job}))
    else:
        print(brief)
    return 0


def cmd_validate(a) -> int:
    _, _, _, prof = _load(a)
    payload = json.loads(Path(a.check).read_text(encoding="utf-8"))
    res = validate_file(a.check, prof, a.review)
    print(res.render(f"{payload.get('company', '?')} / {payload.get('role', '?')}"))
    return 0 if res.passed else 1


def cmd_record(a) -> int:
    try:
        row = Workspace(a.dir).record(a.url, a.status, a.note or "")
    except ValueError as e:
        sys.exit(str(e))
    print(json.dumps(row))
    return 0


def cmd_release(a) -> int:
    n = Workspace(a.dir).release(a.worker)
    print(f"released {n} unfinished job(s) from {a.worker}")
    return 0


def cmd_status(a) -> int:
    print(json.dumps(Workspace(a.dir).status(), indent=1))
    return 0


def cmd_needs_you(a) -> int:
    rows = Workspace(a.dir).needs_you()
    if not rows:
        print("nothing is waiting on you")
        return 0
    cur = None
    for r in rows:
        if r["status"] != cur:
            cur = r["status"]
            print(f"\n{cur}")
        print(f"  {r['company'][:28]:28s} {r['role'][:44]:44s} [{r['tenant']}]")
        if r["note"]:
            print(f"      {r['note'][:150]}")
    return 0


def cmd_playbook(a) -> int:
    print(playbook_text())
    print(f"\ncapture script: {capture_js_path()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="apply-agent", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--dir", default=".", help="your job-search folder (default: current)")
    p.add_argument("--profile", default="profile.yaml")
    p.add_argument("--answers", default="answers.yaml")
    p.add_argument("--jobs", default="jobs.csv")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init").set_defaults(fn=cmd_init)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    b = sub.add_parser("build")
    b.add_argument("--exclude-company", default="", help="regex of companies to skip")
    b.add_argument("--exclude-role", default="", help="regex of role titles to skip")
    b.set_defaults(fn=cmd_build)
    n = sub.add_parser("next")
    n.add_argument("--worker", default="w1")
    n.add_argument("--out", help="write the brief to this file and print job JSON")
    n.set_defaults(fn=cmd_next)
    v = sub.add_parser("validate")
    v.add_argument("check")
    v.add_argument("--review")
    v.set_defaults(fn=cmd_validate)
    r = sub.add_parser("record")
    r.add_argument("url")
    r.add_argument("status", choices=sorted(ALL_STATUSES), type=str.upper)
    r.add_argument("--note", default="")
    r.set_defaults(fn=cmd_record)
    rl = sub.add_parser("release")
    rl.add_argument("--worker", default="w1")
    rl.set_defaults(fn=cmd_release)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("needs-you").set_defaults(fn=cmd_needs_you)
    sub.add_parser("playbook").set_defaults(fn=cmd_playbook)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
