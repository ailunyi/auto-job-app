"""Load and sanity-check the two user-owned files: profile.yaml and answers.yaml.

These are the ONLY source of truth an agent may type into an application. The
validator compares every filled form against them, so a mistake here becomes a
mistake on every application. `apply-agent doctor` runs `check_profile` for you.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ProfileError(ValueError):
    """The profile or answers file is missing something the validator needs."""


def parse_month_year(s: Any) -> tuple[int, int] | None:
    """'05/2026', '2026-05', 'May 2026', '05/01/2026' -> (5, 2026). None if unparseable."""
    s = str(s or "").strip()
    m = re.match(r"^(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{4})$", s)
    if m:
        return int(m.group(1)), int(m.group(3))
    m = re.match(r"^(\d{1,2})[/\-. ](\d{4})$", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.match(r"^(\d{4})[/\-. ](\d{1,2})$", s)
    if m:
        return int(m.group(2)), int(m.group(1))
    m = re.match(r"^([A-Za-z]{3,9})\.?,?\s+(\d{4})$", s)
    if m:
        months = ["jan", "feb", "mar", "apr", "may", "jun",
                  "jul", "aug", "sep", "oct", "nov", "dec"]
        try:
            return months.index(m.group(1).lower()[:3]) + 1, int(m.group(2))
        except ValueError:
            return None
    return None


@dataclass
class Job:
    """One PAID position. Projects, clubs and research you were not paid for are not jobs."""
    company: str
    match: str                      # regex matched against the company name the form shows
    titles: list[str]               # acceptable title fragments, lowercase
    start: tuple[int, int]
    end: tuple[int, int] | None     # None = current role
    description: str = ""


@dataclass
class Profile:
    first_name: str
    last_name: str
    email: str
    phone_digits: str
    addresses: list[dict]
    school: str
    school_aliases: list[str]
    degree_level: str
    field_of_study_must_contain: list[str]
    field_of_study_should_contain: list[str]
    field_of_study_forbidden: list[str]
    gpa: float | None
    edu_from: str
    edu_to: str
    work_authorized: str
    needs_sponsorship: str
    eeo: dict
    jobs: list[Job]
    not_employment: list[str]
    resumes: list[dict]
    earliest_real_year: int
    # from answers.yaml
    answers: dict = field(default_factory=dict)          # key -> value | ASK | NEVER | ANY
    approved_free_text: dict = field(default_factory=dict)
    routing: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    @property
    def resume_files(self) -> list[str]:
        return [r["file"] for r in self.resumes]


def _req(d: dict, path: str) -> Any:
    cur: Any = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur or cur[part] in (None, ""):
            raise ProfileError(f"profile is missing required field: {path}")
        cur = cur[part]
    return cur


def _yesno(v: Any) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v).strip().lower()


def load_profile(profile_path: str | Path, answers_path: str | Path | None = None) -> Profile:
    p = yaml.safe_load(Path(profile_path).read_text(encoding="utf-8")) or {}
    ident = _req(p, "identity")
    edu = _req(p, "education")

    addresses = ident.get("addresses") or []
    if not addresses:
        raise ProfileError("identity.addresses needs at least one address")

    jobs = []
    for j in p.get("jobs") or []:
        start = parse_month_year(j.get("start"))
        if start is None:
            raise ProfileError(f"job {j.get('company')!r}: start {j.get('start')!r} is not MM/YYYY")
        end_raw = j.get("end")
        end = None
        if end_raw not in (None, "", "present", "Present", "current"):
            end = parse_month_year(end_raw)
            if end is None:
                raise ProfileError(f"job {j.get('company')!r}: end {end_raw!r} is not MM/YYYY or 'present'")
        jobs.append(Job(
            company=str(j["company"]),
            match=str(j.get("match") or re.escape(str(j["company"]).lower())),
            titles=[t.lower() for t in (j.get("titles") or [j.get("title", "")]) if t],
            start=start, end=end, description=str(j.get("description") or ""),
        ))

    gpa = edu.get("gpa")
    prof = Profile(
        first_name=str(_req(ident, "first_name")),
        last_name=str(_req(ident, "last_name")),
        email=str(_req(ident, "email")),
        phone_digits=re.sub(r"\D", "", str(ident.get("phone") or "")).lstrip("1"),
        addresses=addresses,
        school=str(_req(edu, "school")),
        school_aliases=[s.lower() for s in (edu.get("school_aliases") or [])],
        degree_level=str(edu.get("degree_level") or "bachelor").lower(),
        field_of_study_must_contain=[s.lower() for s in (edu.get("field_of_study_must_contain") or [])],
        field_of_study_should_contain=[s.lower() for s in (edu.get("field_of_study_should_contain") or [])],
        field_of_study_forbidden=[s.lower() for s in (edu.get("field_of_study_forbidden") or [])],
        gpa=float(gpa) if gpa not in (None, "") else None,
        edu_from=str(_req(edu, "start_year")),
        edu_to=str(_req(edu, "end_year")),
        work_authorized=_yesno(_req(p, "work_authorization.authorized")),
        needs_sponsorship=_yesno(_req(p, "work_authorization.needs_sponsorship")),
        eeo=p.get("eeo") or {},
        jobs=jobs,
        not_employment=[s.lower() for s in (p.get("not_employment") or [])],
        resumes=p.get("resumes") or [],
        earliest_real_year=int(p.get("earliest_real_year") or 2000),
        raw=p,
    )
    # Resume paths are relative to the profile's folder, not to wherever the command runs.
    base = Path(profile_path).resolve().parent
    for r in prof.resumes:
        if r.get("path") and not Path(str(r["path"])).is_absolute():
            r["path"] = str((base / str(r["path"])).resolve())

    if answers_path:
        a = yaml.safe_load(Path(answers_path).read_text(encoding="utf-8")) or {}
        merged: dict = {}
        for sec in ("decided", "ask", "never", "any"):
            for k, v in (a.get(sec) or {}).items():
                if sec == "ask":
                    v = "ASK"
                elif sec == "never":
                    v = "NEVER"
                elif sec == "any":
                    v = "ANY"
                merged[k] = v
        prof.answers = merged
        aft = a.get("approved_free_text") or {}
        prof.approved_free_text = {k: str(v).strip() for k, v in aft.items() if not k.startswith("_")}
        prof.routing = a.get("routing") or {}
    return prof


def check_profile(prof: Profile) -> list[str]:
    """Human-readable problems that will make the validator misbehave."""
    problems = []
    if "@" not in prof.email:
        problems.append(f"email {prof.email!r} does not look like an email address")
    if prof.phone_digits and len(prof.phone_digits) < 10:
        problems.append("phone has fewer than 10 digits")
    if not prof.jobs:
        problems.append("no jobs listed. That is fine if you have none, but then every "
                        "work-experience section must be declared absent")
    if not prof.resumes:
        problems.append("no resumes listed. The validator cannot check which file was uploaded")
    for r in prof.resumes:
        f = Path(str(r.get("path") or ""))
        if r.get("path") and not f.exists():
            problems.append(f"resume path does not exist: {f}")
    for slug, route in prof.routing.items():
        if route not in prof.approved_free_text:
            problems.append(f"routing {slug!r} points at unknown approved_free_text slug {route!r}")
    for j in prof.jobs:
        for bad in prof.not_employment:
            if bad and bad in j.company.lower():
                problems.append(f"job {j.company!r} is also listed under not_employment")
    return problems
