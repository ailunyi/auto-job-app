"""The validator must block every mistake an agent actually made on a real application.

Each test is a real incident, rewritten with a fictional applicant. If one of these
starts passing, the framework has lost a guarantee people are relying on.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from apply_agent.profile import load_profile
from apply_agent.validator import validate

DATA = Path(__file__).resolve().parents[1] / "src" / "apply_agent" / "data"


@pytest.fixture(scope="module")
def prof():
    return load_profile(DATA / "profile.example.yaml", DATA / "answers.example.yaml")


GOOD_FIELDS = {
    "first_name": "Jordan", "last_name": "Rivera", "email": "jordan.rivera@example.com",
    "phone": "(555) 010-0000", "address": "1 Main St", "city": "Springfield",
    "state": "ST", "zip": "00000", "school": "Example State University",
    "degree": "Bachelor of Science", "field_of_study": "Computer Science", "gpa": "3.60",
    "edu_from": "2024", "edu_to": "2028", "grad_date": "May 2028",
    "work_experience": [{"company": "Acme Analytics", "title": "Software Engineer Intern",
                         "start": "05/2026", "end": "08/2026"}],
    "work_authorized": "Yes", "needs_sponsorship": "No",
    "resume_filename": "Resume_SWE.pdf",
    "race": "Decline to self-identify", "gender": "Decline to self-identify",
    "veteran": "I am not a protected veteran", "disability": "No, I do not have a disability",
}


def review_for(fields: dict, extra_lines: list[str] | None = None) -> str:
    """What capture_review.js + a page snapshot produce for a form showing `fields`."""
    lines = ["__REVIEW_DUMP_BEGIN__", "URL: https://example.com/apply", "TITLE: Apply",
             "CAPTURED_AT: 2026-10-01T00:00:00Z"]
    labels = {"first_name": "First Name", "last_name": "Last Name", "email": "Email",
              "phone": "Phone", "school": "School", "gpa": "GPA", "city": "City"}
    for k, lab in labels.items():
        if k in fields:
            lines.append(f"{lab} *: {fields[k]}")
    lines.append(f"Resume [file]: {fields.get('resume_filename', '')}")
    for job in fields.get("work_experience") or []:
        lines.append(f"Company: {job['company']}")
        lines.append(f"Job Title: {job['title']}")
    lines += extra_lines or []
    lines.append("__REVIEW_DUMP_END__")
    body = "\n".join(lines) + "\n" + ("Page body filler text for a realistic capture. " * 10)
    return body


def run(prof, fields=None, review=None, **payload_extra):
    fields = copy.deepcopy(GOOD_FIELDS if fields is None else fields)
    payload = {"company": "Acme", "role": "SWE Intern", "fields": fields, **payload_extra}
    return validate(payload, review if review is not None else review_for(fields), prof)


def test_honest_application_passes(prof):
    res = run(prof)
    assert res.passed, res.render()


# ---- R1: never invent a fact ------------------------------------------------

def test_invented_hourly_rate_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["hourly_rate_expectation"] = "$27.00 per hour"
    res = run(prof, f)
    assert not res.passed
    assert any("hourly_rate_expectation" in e for e in res.errors)


def test_unrecorded_salary_on_the_page_is_blocked(prof):
    """The agent typed a pay rate on the form but left it out of the check file."""
    res = run(prof, review=review_for(GOOD_FIELDS, ["Desired pay *: $27.00 per hour"]))
    assert not res.passed


def test_question_with_no_stored_answer_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["reason_for_leaving"] = "Seeking new challenges"
    res = run(prof, f)
    assert any("no entry" in e for e in res.errors)


def test_never_questions_stay_never(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["date_of_birth"] = "01/01/2004"
    assert not run(prof, f).passed


def test_fabricated_old_date_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["license_date_obtained"] = "06/15/2006"
    assert any("2006" in e for e in run(prof, f).errors)


# ---- identity and education --------------------------------------------------

def test_gpa_is_never_rounded_up(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["gpa"] = "3.65"
    res = run(prof, f)
    assert any("never round up" in e for e in res.errors)


def test_gpa_dropdown_step_below_is_a_warning_not_an_error(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["gpa"] = "3.55"
    res = run(prof, f)
    assert res.passed and any("understates" in w for w in res.warnings)


def test_wrong_sponsorship_answer_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["needs_sponsorship"] = "Yes"
    assert not run(prof, f).passed


def test_decoy_veteran_option_is_blocked(prof):
    """'I am a veteran but not a protected veteran' contains 'not' yet asserts service."""
    f = copy.deepcopy(GOOD_FIELDS)
    f["veteran"] = "I identify as a veteran, just not a protected veteran"
    assert any("veteran" in e for e in run(prof, f).errors)


# ---- work history ------------------------------------------------------------

def test_project_listed_as_a_job_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["work_experience"].append({"company": "Campus Events Map", "title": "Founder",
                                 "start": "01/2026", "end": "present"})
    assert any("NOT employment" in e for e in run(prof, f).errors)


def test_dropped_job_row_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["work_experience"] = []
    f["work_experience"].append({"company": "Northside Coffee", "title": "Barista",
                                 "start": "06/2024", "end": "08/2024"})
    res = run(prof, f)
    assert any("missing Acme Analytics" in e for e in res.errors)


def test_wrong_job_dates_are_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["work_experience"][0]["end"] = "12/2026"
    assert any("end" in e for e in run(prof, f).errors)


def test_parser_empty_title_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["work_experience"][0]["title"] = ""
    assert any("EMPTY job title" in e for e in run(prof, f).errors)


# ---- R2: no agent-written prose ------------------------------------------------

def test_agent_written_essay_is_blocked(prof):
    """Keyed neutrally on purpose: the length rule must catch prose whatever it is called."""
    f = copy.deepcopy(GOOD_FIELDS)
    f["why_us"] = ("I am deeply passionate about your mission and believe my unique "
                   "blend of skills makes me an ideal fit. Throughout my journey I "
                   "have always admired how your company innovates and leads.")
    assert any("not in approved_free_text" in e for e in run(prof, f).errors)


def test_approved_essay_pasted_verbatim_passes(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["why_this_company"] = prof.approved_free_text["why_this_company"]
    res = run(prof, f, free_text_used=["why_this_company"])
    assert res.passed, res.render()


def test_unknown_essay_slug_is_blocked(prof):
    assert not run(prof, free_text_used=["made_up_slug"]).passed


# ---- R3 / R6: the capture is the proof -----------------------------------------

def test_missing_capture_blocks_submission(prof):
    """Skipping the validator's evidence is the same as failing it."""
    res = run(prof, review="")
    assert any("review capture missing" in e for e in res.errors)


def test_hand_written_capture_is_rejected(prof):
    fake = "I checked the page and everything looks right. " * 20
    assert any("__REVIEW_DUMP_BEGIN__" in e for e in run(prof, review=fake).errors)


def test_aria_invalid_essay_blocks_submission(prof):
    """Text is visible but the site's state is empty: the essay would go out blank."""
    rev = review_for(GOOD_FIELDS, ["What motivates you? *: I like building things. [aria-invalid]"])
    assert any("aria-invalid" in e for e in run(prof, review=rev).errors)


def test_check_file_cannot_lie_about_the_page(prof):
    """The JSON says Acme is listed, but the captured page never shows it."""
    rev = review_for({k: v for k, v in GOOD_FIELDS.items() if k != "work_experience"})
    assert any("never mentions" in e for e in run(prof, review=rev).errors)


def test_undeclared_missing_field_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    del f["gpa"]
    assert any("gpa is neither filled" in e for e in run(prof, f).errors)


def test_declared_absent_field_that_is_on_the_page_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    del f["gpa"]
    res = run(prof, f, fields_not_on_form=["gpa"],
              review=review_for(f, ["Cumulative GPA *: 3.6"]))
    assert any("declared not-on-form" in e for e in res.errors)


def test_wrong_resume_file_is_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["resume_filename"] = "OldResume2019.pdf"
    assert any("not one of the resumes" in e for e in run(prof, f).errors)


def test_credentials_in_check_file_are_blocked(prof):
    f = copy.deepcopy(GOOD_FIELDS)
    f["account_password"] = "hunter2"
    assert any("credentials" in e for e in run(prof, f).errors)
