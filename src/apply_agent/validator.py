"""Pre-submit validator. An agent must get PASS from this before clicking Submit.

    apply-agent validate run1_acme_check.json            # review file found next to it

It takes two inputs and trusts neither alone:

1. ``<name>_check.json``: the agent's structured read-back of the filled form.
2. ``<name>_review.txt``: a MACHINE capture of the final page, produced by running
   ``capture_review.js`` in the browser and saving the page snapshot. The browser writes
   this file, not the agent, so the agent cannot talk a bad page into passing.

Every rule below exists because an agent did the opposite on a real application:
typed an invented hourly rate, listed a club as a job, rounded a 3.72 GPA up to 3.75,
submitted with essays React had silently emptied, or forged a review file.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .profile import Profile, parse_month_year

CANONICAL = ["first_name", "last_name", "email", "phone", "address", "city", "state", "zip",
             "school", "degree", "field_of_study", "gpa", "edu_from", "edu_to", "grad_date",
             "work_experience", "work_authorized", "needs_sponsorship", "resume_filename",
             "race", "gender", "veteran", "disability"]
NEVER_ABSENT = ["first_name", "last_name", "email", "resume_filename"]
META_KEYS = {"fields_not_on_form", "accepted_blanks", "free_text_used"}

# check-file key pattern -> answers.yaml key. First match wins, so order matters.
TOPIC_KEYS: list[tuple[str, str | None]] = [
    (r"dob|birth", "date_of_birth"),
    (r"ssn|social_?security|national_?id", "ssn_or_national_id"),
    (r"cover_?letter", "cover_letter"),
    (r"essay", "essay"),
    (r"travel_?percent|percent.*travel", "travel_percentage"),
    (r"travel", "willing_to_travel"),
    (r"relocat", "willing_to_relocate"),
    (r"hourly", "hourly_rate_expectation"),
    (r"salary|compensation|pay_?rate|wage|desired_?pay|expected_?pay", "salary_expectation"),
    (r"licen[cs]e", "drivers_license"),
    # citizenship must beat 'clearance': defense forms word it "Clearance eligibility: US citizen?"
    (r"citizen|us_?person", "us_citizen"),
    (r"clearance", "security_clearance"),
    (r"felony|criminal|convict", "felony_or_criminal_history"),
    (r"location_?pref|preferred_?location|office_?pref", "location_preference"),
    (r"how_?did_?you_?hear|hear_?about|source", "how_did_you_hear"),
    (r"reason_?for_?leaving", "reason_for_leaving"),
    (r"proficien|skill_?level|skill_?rating", "skill_ratings"),
    (r"related|relative", "related_to_employee"),
    (r"previous(ly)?_?employ|former_?employee", "previously_employed_here"),
    (r"(^|_)18", "age_18_or_over"),
    (r"start_?date|availab", "available_start_date"),
    (r"high_?school_?(name|write_?in)|hs_?name", "high_school_name"),
    (r"high_?school_?(region|country|state|location|city)", None),
    (r"high_?school|hs_?grad", "hs_graduation_year"),
    (r"background_?check", "consent_background_check"),
    (r"sms|text_?message", "consent_sms"),
    (r"^(?!.*date)(?!.*day).*(e_?sign|electronic(ally)?_?sign|signature)", "consent_electronic_signature"),
    (r"drug", "drug_test"),
    (r"non_?compete|non_?solicit", "non_compete"),
    (r"\bsat\b|\bact\b|test_?score", "test_scores"),
]
# Labels on the CAPTURED PAGE that mean the form asked one of these questions.
TOPIC_LABELS = [
    (r"date of birth|birth ?date|\bdob\b", "date_of_birth"),
    (r"social security|\bssn\b|national id", "ssn_or_national_id"),
    (r"salary|compensation|pay rate|desired pay|expected pay|wage", "salary_expectation"),
    (r"hourly rate|per hour|/hr\b", "hourly_rate_expectation"),
    (r"relocat", "willing_to_relocate"),
    (r"travel", "willing_to_travel"),
    (r"driver'?s? licen[cs]e|valid licen[cs]e", "drivers_license"),
    (r"security clearance", "security_clearance"),
    (r"felony|convicted|criminal", "felony_or_criminal_history"),
    (r"hear about|how did you (first )?hear|referral source", "how_did_you_hear"),
]
EMPTY_VALUES = {"", "no response", "select one", "select", "none selected", "0 items selected",
                "-", "\u2014", "n/a"}
PARSER_GARBAGE = ["unnamed job title", "0/yyyy", "invalid date", "\ufffd"]


def norm(s: object) -> str:
    return re.sub(r"\s+", " ", str(s)).strip().lower()


def squash(s: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.errors

    def render(self, label: str = "") -> str:
        out = [f"=== PRE-SUBMIT CHECK: {label} ==="] if label else []
        out += [f"  WARN  {w}" for w in self.warnings]
        if self.errors:
            out.append(f"\n*** FAIL - {len(self.errors)} error(s). DO NOT SUBMIT. ***")
            out += [f"  ERROR {e}" for e in self.errors]
        else:
            out.append(f"\n*** PASS - {len(self.warnings)} warning(s). Safe to submit. ***")
        return "\n".join(out)


def review_lines(text: str) -> list[str]:
    """Content lines from a chrome-devtools take_snapshot file (uid=.. Role "text") or plain text."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r'^uid=\S+\s+\S+\s+"(.*)"', line)
        if m:
            out.append(m.group(1))
        elif not line.startswith("uid="):
            out.append(line)
    return out


def label_value_pairs(lines: list[str]) -> list[tuple[str, str, bool]]:
    """(label, value, from_dump). Inside the capture block lines are 'LABEL: VALUE'."""
    pairs, in_dump = [], False
    for i, line in enumerate(lines):
        if line == "__REVIEW_DUMP_BEGIN__":
            in_dump = True
            continue
        if line == "__REVIEW_DUMP_END__":
            in_dump = False
            continue
        if in_dump:
            if ": " in line:
                lab, val = line.split(": ", 1)
                pairs.append((lab.strip(), val.strip(), True))
            elif line.endswith(":"):
                pairs.append((line[:-1].strip(), "", True))
        else:
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            pairs.append((line, nxt, False))
    dump_labels = {norm(lab).rstrip(" *") for lab, _, d in pairs if d}
    return [(lab, val, d) for lab, val, d in pairs
            if d or (norm(lab).rstrip(" *") not in dump_labels
                     and not val.rstrip().endswith(("?", ":", "*")))]


def _all_strings(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _all_strings(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _all_strings(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


def validate(payload: dict, review_text: str, prof: Profile) -> Result:
    r = Result()
    err, warn = r.errors.append, r.warnings.append
    f = payload.get("fields") or {}
    if not f:
        err("no 'fields' object in the check file - nothing to validate")
        return r
    not_on_form = set(payload.get("fields_not_on_form") or [])
    accepted_blanks = {norm(x).rstrip(" *") for x in (payload.get("accepted_blanks") or [])}

    def g(k):
        v = f.get(k)
        return None if v is None or str(v).strip() == "" else str(v)

    # 0. the review capture is mandatory and must be machine-made
    if not review_text or len(review_text.strip()) < 300:
        err("review capture missing or too short. Run capture_review.js, then take_snapshot("
            "filePath=...) and save it as <name>_review.txt next to the check file.")
        rlines, pairs, rnorm = [], [], ""
    else:
        rlines = review_lines(review_text)
        if "__REVIEW_DUMP_BEGIN__" not in rlines:
            err("review capture has no __REVIEW_DUMP_BEGIN__ marker, so it was not produced by "
                "capture_review.js. A hand-written review file is never acceptable.")
        pairs = label_value_pairs(rlines)
        rnorm = norm("\n".join(rlines))

    # 1. every canonical field filled or explicitly declared absent
    for k in CANONICAL:
        if k in f and f[k] is not None:
            continue
        if k in NEVER_ABSENT:
            err(f"{k} is missing - it is required on every application")
        elif k not in not_on_form:
            err(f"{k} is neither filled in nor listed in fields_not_on_form")
    for k in not_on_form:
        if k in f and f[k] not in (None, ""):
            err(f"{k} is listed in fields_not_on_form but also has a value - pick one")

    # 1b. a field declared absent must not appear on the captured page
    signals = {
        "gpa": r"\bgpa\b|grade point", "degree": r"\bdegree\b",
        "field_of_study": r"field of study|\bmajor\b(?! life)",
        "race": r"\brace\b|ethnicity", "gender": r"\bgender\b", "veteran": r"\bveteran\b",
        "disability": r"\bdisability\b", "phone": r"\bphone\b",
        "work_authorized": r"authori[sz]ed to work|legally", "needs_sponsorship": r"sponsor",
    }
    if rnorm:
        scan = rnorm
        for t in prof.approved_free_text.values():
            scan = scan.replace(norm(t), " ")
        keep = []
        for ln in scan.splitlines():
            # posting prose and EEO policy boilerplate name these words without asking them
            if re.search(r"equal opportunity employer|prohibits discrimination|on the basis of|"
                         r"without regard to|affirmative action|requirements?:|qualifications?:|"
                         r"we are looking for|preferred|responsibilities", ln):
                continue
            keep.append(ln)
        scan = "\n".join(keep)
        for k in not_on_form:
            pat = signals.get(k)
            if pat and re.search(pat, scan):
                err(f"{k} is declared not-on-form, but the captured page mentions it. Fill it in.")

    # 2. identity and education exact matches
    exact = {"first_name": prof.first_name, "last_name": prof.last_name, "email": prof.email,
             "work_authorized": prof.work_authorized, "needs_sponsorship": prof.needs_sponsorship,
             "edu_from": prof.edu_from, "edu_to": prof.edu_to}
    for k, want in exact.items():
        v = g(k)
        if v is None:
            continue
        nv = norm(v)
        if k in ("work_authorized", "needs_sponsorship"):
            if not re.match(rf"^{re.escape(want)}\b", nv):
                err(f"{k}: got {v!r}, expected {want!r}")
        elif nv != norm(want):
            err(f"{k}: got {v!r}, expected {want!r}")

    gpa_v = g("gpa")
    if gpa_v is not None and prof.gpa is not None:
        _check_gpa(gpa_v, prof.gpa, err, warn)

    if g("phone") and prof.phone_digits and \
            re.sub(r"\D", "", g("phone")).lstrip("1") != prof.phone_digits:
        err(f"phone {g('phone')!r} does not match your profile phone")
    if g("address"):
        lines_ok = [norm(a.get("line", "")) for a in prof.addresses]
        if not any(lo and (lo in norm(g("address")) or norm(g("address")) in lo) for lo in lines_ok):
            err(f"address {g('address')!r} is not one of your profile addresses")
    if g("city"):
        cities = [norm(a.get("city", "")) for a in prof.addresses]
        if not any(c and norm(g("city")).startswith(c) for c in cities):
            err(f"city {g('city')!r} is not one of your profile cities")

    school = g("school")
    if school:
        names = [norm(prof.school)] + prof.school_aliases
        if re.search(r"not listed|^other\b|not in (the )?list", norm(school)):
            warn(f"school is {school!r}: the dropdown did not offer your school, accepted as the "
                 f"truthful fallback")
        elif not any(n and (n in norm(school) or norm(school) in n) for n in names):
            err(f"school {school!r} is not {prof.school!r} - parser garbage or a wrong pick")
    fos = g("field_of_study")
    if fos:
        n = norm(fos)
        bad = [b for b in prof.field_of_study_forbidden if b in n]
        if bad:
            err(f"field_of_study {fos!r} contains {bad[0]!r}, which your profile forbids there")
        elif prof.field_of_study_must_contain and \
                not all(m in n for m in prof.field_of_study_must_contain):
            err(f"field_of_study {fos!r} is missing {prof.field_of_study_must_contain}")
        elif prof.field_of_study_should_contain and \
                not all(m in n for m in prof.field_of_study_should_contain):
            warn(f"field_of_study {fos!r} is a partial match. Acceptable only if the form had "
                 f"no fuller option.")
    deg = g("degree")
    levels = {"bachelor": r"master|phd|doctor|associate", "master": r"phd|doctor|associate",
              "phd": r"associate"}
    if deg and re.search(levels.get(prof.degree_level, r"$^"), norm(deg)):
        err(f"degree {deg!r} does not match your degree level ({prof.degree_level})")
    gd = g("grad_date")
    if gd and prof.edu_to not in gd:
        err(f"grad_date {gd!r} does not contain your graduation year {prof.edu_to}")

    # 3. encoding garbage, control characters, credentials
    for path, v in _all_strings(f):
        if "\ufffd" in v or "\u00c2" in v or "\u00e2\u20ac" in v:
            err(f"{path}: mojibake / encoding garbage -> {v!r}")
        if any(unicodedata.category(ch) == "Cc" and ch not in "\n\r\t" for ch in v):
            err(f"{path}: contains a control character")
        if re.search(r"password|passwd|secret", path, re.I):
            err(f"{path}: never record credentials in a check file")

    # 4. work history: exactly your real jobs, real titles, real dates
    we = f.get("work_experience")
    if isinstance(we, list):
        _check_jobs(we, prof, err)
    elif we is not None:
        err("work_experience must be a list")

    # 5. the uploaded resume must be one of yours
    rf = g("resume_filename")
    if rf and prof.resume_files:
        if not any(squash(Path(x).name) == squash(rf) or squash(Path(x).stem) in squash(rf)
                   for x in prof.resume_files):
            err(f"resume_filename {rf!r} is not one of the resumes in your profile")

    # 6. EEO / self-identification answers come from the profile
    _check_eeo(g, prof, err)

    # 7. every non-profile answer must come from answers.yaml
    for k, v in f.items():
        if k in CANONICAL or k in META_KEYS or v in (None, "") or isinstance(v, (dict, list)):
            continue
        for pat, key in TOPIC_KEYS:
            if re.search(pat, k, re.I):
                if key is not None:
                    _bank_check(key, str(v), f"fields.{k}", prof, err, warn)
                break

    seen = set()
    for lab, val, from_dump in pairs:
        if not from_dump and not re.search(r"\?|^(what|which|are you|do you|have you|please|your )",
                                           norm(lab)) and not norm(lab).endswith("*"):
            continue
        nl, nv = norm(lab), norm(val)
        if not nv or nv in EMPTY_VALUES:
            continue
        for pat, key in TOPIC_LABELS:
            if re.search(pat, nl) and key not in seen:
                declared = any(re.search(p, k, re.I) and b == key for k in f for p, b in TOPIC_KEYS)
                if key in ("date_of_birth", "ssn_or_national_id") and \
                        str(prof.answers.get(key, "NEVER")) in ("NEVER", "ASK"):
                    err(f"captured page has {lab!r} = {val!r} - you have not authorised this answer")
                elif not declared:
                    err(f"captured page shows {lab!r} = {val!r} but the check file records no "
                        f"matching answers.yaml key ({key})")
                seen.add(key)
                break
        if re.search(r"\$\s?\d|\b\d+(\.\d+)?\s*(per hour|/hr\b|/hour|per year|annually)", nv) \
                and not ({"salary_expectation", "hourly_rate_expectation"} & seen) \
                and not any(re.search(r"salary|hourly|compensation|pay", k, re.I) for k in f):
            err(f"captured page contains a money amount ({val!r} under {lab!r}) but the check "
                f"file records no salary/hourly answer")
            seen.add("salary_expectation")

    # 8. a date older than anything in your real history is a fabrication
    floor = prof.earliest_real_year
    for path, v in _all_strings(f):
        if path in ("url", "posting_url"):
            continue
        for y in re.findall(r"\b(19\d\d|20\d\d)\b", v):
            if int(y) < floor:
                err(f"{path}: contains {y}, earlier than anything in your profile. Fabricated?")

    # 9. long free text must be pre-approved, word for word
    approved_norm = {norm(v) for v in prof.approved_free_text.values()}
    approved_norm |= {norm(j.description) for j in prof.jobs if j.description}
    for slug in payload.get("free_text_used") or []:
        if slug not in prof.approved_free_text:
            err(f"free_text_used slug {slug!r} does not exist in answers.yaml approved_free_text")

    def approved(text: str) -> bool:
        n = norm(text)
        return any(n == a or n in a or a in n for a in approved_norm if a)

    def bare_url(text: str) -> bool:
        stripped = re.sub(r"https?://\S+", " ", text)
        return "http" in text.lower() and len(re.sub(r"\W+", " ", stripped).strip()) < 40

    for path, v in _all_strings(f):
        # Standard fields (addresses, EEO option text) can run long legitimately. Any other
        # answer over 120 chars reads as prose: a 184-char "why us" paragraph got past a
        # flat 200-char threshold in testing whenever its key did not say "essay".
        top = path.split(".")[0].split("[")[0]
        limit = 200 if top in CANONICAL else 120
        if len(v) >= limit and not approved(v) and not bare_url(v):
            err(f"{path}: {len(v)}-char free-text answer is not in approved_free_text. "
                f"Agents may not write essays or cover letters.")
    for lab, val, from_dump in pairs:
        if not from_dump or len(val) < 200 or approved(val) or bare_url(val):
            continue
        if val.count("+") > 5 and re.search(r"\+\d{1,4}", val):
            continue                                # phone country-code widget, not prose
        if re.search(r"fingerprint|captcha|csrf|token", norm(lab)) or \
                (val.count(" ") * 40 < len(val) and re.search(r"[A-Za-z0-9+/=]{60,}", val)):
            continue                                # anti-bot blob, not prose
        err(f"captured page has a {len(val)}-char free-text answer under {lab!r} that is not "
            f"pre-approved: {val[:80]!r}...")

    # 10. cross-check the captured page against the check file
    if rnorm:
        if not re.search(r"\b" + re.escape(norm(prof.last_name)) + r"\b", rnorm):
            err(f"captured page never shows your last name {prof.last_name!r}")
        if norm(prof.email) not in rnorm:
            err(f"captured page never shows {prof.email}")
        if isinstance(we, list) and we:
            for job in prof.jobs:
                if not re.search(job.match, rnorm):
                    err(f"check file lists {job.company} but the captured page never mentions it")
        if rf and squash(rf) not in squash(rnorm):
            if re.search(r'rootwebarea\s+"pdf\.js viewer"|_pdfviewer', rnorm):
                warn("resume filename not printed, but the page embeds a live PDF preview of "
                     "the upload - accepted as proof of attachment")
            else:
                err(f"resume_filename {rf!r} is not visible on the captured page")

        entered = " ".join(norm(v) for _, v in _all_strings(f))
        entered += " " + " ".join(norm(v) for lab, v, d in pairs
                                  if d and not re.search(r"\b(checkbox|radio|option)\b", norm(lab)))
        for t in prof.approved_free_text.values():
            entered = entered.replace(norm(t), " ")
        for b in PARSER_GARBAGE:
            if b in entered:
                err(f"captured page contains {b!r} - resume-parser garbage. Fix the form.")
        for lab, val, from_dump in pairs:
            nv = norm(val)
            if from_dump and "[file]" in lab and nv == "":
                continue
            if nv in ("no response", "select one") or (from_dump and nv == "" and lab.endswith("*")):
                if norm(lab).rstrip(" *") in accepted_blanks:
                    warn(f"'{lab}' is blank on the captured page (accepted_blanks)")
                else:
                    err(f"'{lab}' is blank on the captured page. Fill it, or list it in "
                        f"accepted_blanks with a reason")
            if from_dump and "[aria-invalid]" in val:
                err(f"'{lab}' is aria-invalid on the page: the site's internal state is empty "
                    f"even though text is showing. Do not submit. Re-enter it with real "
                    f"keystrokes, or log BLOCKED-SITE-DEFECT.")
    return r


def _check_gpa(v: str, true_gpa: float, err, warn) -> None:
    """Never round UP. A bucket or a lower dropdown step understates, which is honest."""
    if re.fullmatch(r"\s*\d(\.\d+)?\s*", v):
        got = float(v)
        if abs(got - true_gpa) < 1e-9:
            return
        if true_gpa - 0.10 <= got < true_gpa:
            warn(f"gpa {v} is a dropdown step below your {true_gpa} (understates, accepted)")
            return
        err(f"gpa {v!r} is not your GPA {true_gpa}" + (" - never round up" if got > true_gpa else ""))
        return
    m = re.match(r"^\s*(\d(?:\.\d+)?)\s*(?:-|\u2013|to)\s*(\d(?:\.\d+)?)\s*$", v, re.I)
    if m:
        lo, hi = sorted((float(m.group(1)), float(m.group(2))))
        if lo <= true_gpa <= hi and hi - lo <= 1.0:
            warn(f"gpa is the bucket {v!r}, which contains your {true_gpa}")
            return
    m = re.match(r"^\s*(\d(?:\.\d+)?)\s*(?:\+|and above|or above|or higher|and higher)\s*$", v, re.I)
    if m and float(m.group(1)) <= true_gpa:
        warn(f"gpa is the open bucket {v!r} (floor at or below your {true_gpa})")
        return
    err(f"gpa {v!r} does not match your GPA {true_gpa}")


def _check_jobs(we: list, prof: Profile, err) -> None:
    found: dict[int, bool] = {i: False for i in range(len(prof.jobs))}
    for i, job in enumerate(we):
        if not isinstance(job, dict):
            err(f"work_experience[{i}] is not an object")
            continue
        comp, title = norm(job.get("company", "")), norm(job.get("title", ""))
        for b in prof.not_employment:
            if b and (b in comp or b in title):
                err(f"work_experience[{i}] ({job.get('company')!r}) is a project/activity, "
                    f"NOT employment. Delete it.")
        if not title:
            err(f"work_experience[{i}] has an EMPTY job title (a known resume-parser defect)")
        matched = False
        for ji, pj in enumerate(prof.jobs):
            if not re.search(pj.match, comp):
                continue
            matched = found[ji] = True
            if title and pj.titles and not any(t in title for t in pj.titles):
                err(f"work_experience[{i}] title {job.get('title')!r} does not match your title "
                    f"for {pj.company} ({pj.titles})")
            for key, want in (("start", pj.start), ("end", pj.end)):
                raw = job.get(key)
                if want is None:
                    if raw and not re.search(r"present|current|now", norm(raw)):
                        err(f"work_experience[{i}] ({pj.company}) is a CURRENT role but has end "
                            f"date {raw!r}. Use 'Present' or leave it blank.")
                    continue
                if not raw:
                    err(f"work_experience[{i}] ({pj.company}) is missing its {key} date")
                    continue
                got = parse_month_year(raw)
                if got is None:
                    err(f"work_experience[{i}] {key} {raw!r} is not a month/year")
                elif got != want:
                    err(f"work_experience[{i}] ({pj.company}) {key} {raw!r} != profile "
                        f"{want[0]:02d}/{want[1]}")
            break
        if comp and not matched:
            err(f"work_experience[{i}] company {job.get('company')!r} is not one of your jobs")
    for ji, ok in found.items():
        if not ok:
            err(f"work history is missing {prof.jobs[ji].company}. If the site keeps dropping "
                f"entries, do NOT submit: log BLOCKED-SITE-DEFECT.")


def _check_eeo(g, prof: Profile, err) -> None:
    eeo = prof.eeo
    for k in ("race", "gender"):
        v, want = g(k), eeo.get(k)
        if v and want and str(want).lower() != "decline":
            words = [w.strip().lower() for w in str(want).split("|")]
            if not any(re.search(r"\b" + re.escape(w) + r"\b", norm(v)) for w in words):
                err(f"{k}: got {v!r}, expected it to match {want!r}")
    vet = g("veteran")
    if vet and str(eeo.get("veteran", "")).lower() in ("no", "not_veteran", "false"):
        v = norm(vet)
        # decoy options: "I am a veteran but not a protected veteran" still asserts service
        asserts = re.search(r"\bi (am|identify as)\b[^.]*\bveteran\b", v) and \
            not re.search(r"\bi am not\b|\bi'm not\b", v)
        denies = any(s in v for s in ("not a veteran", "not a protected veteran", "no military",
                                      "never served", "not served", "non-veteran"))
        if asserts or not denies:
            err(f"veteran {vet!r} - your profile says you are not a veteran")
    dis = g("disability")
    if dis and str(eeo.get("disability", "")).lower() in ("no", "false") \
            and not norm(dis).startswith("no"):
        err(f"disability {dis!r} - your profile says No")


def _bank_check(key: str, value: str, where: str, prof: Profile, err, warn) -> None:
    if key not in prof.answers:
        err(f"{where}: answers.yaml has no entry for {key!r}. Add your answer there; the agent "
            f"must not guess.")
        return
    want = str(prof.answers[key])
    if want == "NEVER":
        err(f"{where}: {key!r} must never be answered by an agent (saw {value!r})")
    elif want == "ASK":
        err(f"{where}: you have not decided {key!r} yet (saw {value!r}). Decide it in answers.yaml.")
    elif want == "ANY":
        pass
    elif key == "available_start_date" and re.search(r"month|week|after offer|flexible|term", value, re.I):
        warn(f"{where}: {value!r} is a relative-timing option, accepted")
    elif squash(value) != squash(want) and squash(want) not in squash(value) \
            and squash(value) not in squash(want):
        err(f"{where}: {key!r} = {value!r} does not match your answer {want!r}")


def validate_file(check_path: str | Path, prof: Profile,
                  review_path: str | Path | None = None) -> Result:
    check_path = Path(check_path)
    payload = json.loads(check_path.read_text(encoding="utf-8"))
    if review_path is None:
        review_path = payload.get("review_file") or \
            str(check_path).replace("_check.json", "_review.txt")
    rp = Path(review_path)
    text = rp.read_text(encoding="utf-8", errors="replace") if rp.exists() else ""
    return validate(payload, text, prof)
