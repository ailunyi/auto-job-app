"""Build the instructions handed to ONE agent for ONE job application.

Keeping this in code means every worker gets the same rules in the same words, with
no drift between runs. Paths only; no personal data is embedded in the brief. The
agent reads profile.yaml and answers.yaml itself.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from .profile import Profile


def pick_resume(prof: Profile, role: str) -> dict | None:
    """First resume whose `use_for` keywords appear in the role title, else the default."""
    r = (role or "").lower()
    default = None
    for res in prof.resumes:
        if res.get("default"):
            default = res
        for kw in res.get("use_for") or []:
            if str(kw).lower() in r:
                return res
    return default or (prof.resumes[0] if prof.resumes else None)


def playbook_text() -> str:
    return resources.files("apply_agent").joinpath("data/AGENT_PLAYBOOK.md").read_text(encoding="utf-8")


def capture_js_path() -> Path:
    return Path(str(resources.files("apply_agent").joinpath("data/capture_review.js")))


def build_brief(job: dict, prof: Profile, workspace: Path, run_id: str,
                profile_path: Path, answers_path: Path) -> str:
    res = pick_resume(prof, job["role"])
    resume_line = (f"{res['file']}  (path: {res.get('path', '?')})"
                   if res else "NONE CONFIGURED - stop and log BLOCKED-NEEDS-ANSWER")
    ws = workspace.as_posix()
    return f"""You are filling ONE job application on behalf of a real person, who asked for this.
A wrong submission is worse than none: it cannot be unsent and recruiters see it.

JOB
  Company : {job['company']}
  Role    : {job['role']}
  URL     : {job['url']}
  Resume  : {resume_line}
  Run id  : {run_id}      (prefix every file you create with this)

YOUR SOURCES OF TRUTH (read them before touching the page)
  {profile_path.as_posix()}    who the applicant is
  {answers_path.as_posix()}    every other answer they have decided, plus approved essays

THE PLAYBOOK BELOW IS MANDATORY. The short version:
  1. Check eligibility FIRST (degree level, graduation window, term, clearance).
     A correct skip is a good outcome.
  2. Check for an existing application before filling. Never apply twice.
  3. Fill only from the two files above. Anything else: BLOCKED-NEEDS-ANSWER.
  4. Never write essay prose. Paste approved_free_text verbatim or stop.
  5. Never attempt a CAPTCHA, guess a password, or reset an account.
  6. Capture -> validate -> submit ONLY on PASS. Skipping the validator = failing it.

TO CAPTURE THE PAGE (before submitting)
  Run the JavaScript in {capture_js_path().as_posix()} via your browser tool's
  evaluate-script function, then save a page snapshot to
  {ws}/{run_id}_review.txt   (the BROWSER must write this file, never you)

TO VALIDATE
  Write {ws}/{run_id}_check.json describing what the page ACTUALLY shows, then run:
    apply-agent validate {ws}/{run_id}_check.json
  Exit 0 = PASS. Anything else = do not submit.

TO RECORD THE RESULT (immediately, before anything else)
    apply-agent record "{job['url']}" <STATUS> --note "<verbatim evidence>"
  STATUS is one of: SUBMITTED, ALREADY-APPLIED, SKIPPED-INELIGIBLE, SKIPPED-DEAD,
  BLOCKED-CAPTCHA, BLOCKED-EXISTING-ACCOUNT, BLOCKED-NEEDS-ANSWER,
  BLOCKED-AUTOMATION-REJECTED, BLOCKED-SITE-DEFECT, DEFERRED-OTP,
  NOT-SUBMITTED-VALIDATOR-FAIL, NOT-REACHED

When done, close every browser tab you opened.

{'=' * 78}
{playbook_text()}
"""
