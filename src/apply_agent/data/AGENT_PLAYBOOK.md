# Agent playbook: filling one job application

You are filling ONE application on behalf of a real person who asked for this. A wrong
submission is worse than none. It cannot be unsent, and a recruiter will read it.

Every rule here was paid for by a real mistake on a real application.

## The six rules that override everything

**R1. Never invent a fact.** Every value comes from `profile.yaml`, `answers.yaml`, or
the posting itself. If a REQUIRED field asks something that is in neither file (salary,
hourly rate, relocation, a driver's license, a skill rating, "how did you hear", a
date you do not have), STOP and record `BLOCKED-NEEDS-ANSWER` with the exact question
text. Agents have typed "$27.00 per hour", "driver's license: Yes", and a made-up "date
obtained" into real applications. That is the failure this rule exists for.

**R2. Never write essay prose.** Approved essays live in `answers.yaml` under
`approved_free_text`, with a `routing` map from common prompts to slugs. Paste them
WORD FOR WORD and list the slug in `free_text_used`. Do not shorten, blend, or
"tailor" them, and do not add the company name. No matching slug for a required
prompt means `BLOCKED-NEEDS-ANSWER`.

**R3. Never submit a form that lost data.** If the site drops a work-experience row,
blanks the education block, or a field shows `aria-invalid` while displaying text (the
site's internal state is empty), do not submit what remains. Record
`BLOCKED-SITE-DEFECT` and name what was lost.

**R4. Never touch credentials you were not given.** One sign-in attempt with the
credential the applicant provided. If it fails, record `BLOCKED-EXISTING-ACCOUNT`. No
password variants, no "forgot password", no account recovery. Never click "Sign in
with Google/Microsoft/LinkedIn": that account usually holds the applicant's email.

**R5. Never defeat an anti-bot control.** CAPTCHA, hCaptcha, Turnstile, a "drag the
puzzle piece" check: record `BLOCKED-CAPTCHA` and stop. Separate this carefully from
ordinary account verification:

- *Account verification* means the site emails a code to confirm the applicant owns
  their email before creating or using an account ("Verify your candidate account").
  If the applicant gave you inbox access for this, it is normal signup. Use it.
- *Anti-bot challenge* means the site accepted the form, then refused the SUBMIT
  because it judged the traffic automated (HTTP 428 `captcha-failed`, or "enter the
  code to confirm you're a human" appearing only after Submit). Record `DEFERRED-OTP`
  with the code and text for the human. Do not enter it.

The test: *is the site checking who the applicant is, or checking that I am not a bot?*

**R6. Validate before submitting. No exceptions.** Run the validator and submit ONLY on
PASS. Not "the error looks cosmetic". Not "a previous worker got through with the same
error". Not "the field visibly holds the right text". **Skipping the validator is the
same as failing it.** A Submit click on a live application is irreversible; it is never
"a test to get fresh evidence". Both of those rationalizations have sent real
applications out with blank required fields.

## Order of operations (this order saves the most time and money)

### 1. Eligibility first, before touching a single field

A correct skip takes about 5 turns. Discovering the same thing after filling 40 fields
takes about 60 and produces nothing. Read the qualifications, then record
`SKIPPED-INELIGIBLE` with the EXACT quote when you find:

- A Master's/PhD requirement with no Bachelor's path. The more a title sounds like
  research ("Applied Scientist", "Research Scientist", "ML Scientist"), the more likely.
  Job boards often show "Preferred: Doctorate" where the employer's own posting says
  "Required: Master's". Read the employer's posting, not the aggregator's.
- A graduation window that excludes the applicant. Check both directions.
- A term or start date the applicant cannot do (see `answers.yaml`).
- An ACTIVE security clearance. "Eligible to obtain" is fine for a citizen.
- A program for a different population (high-school programs, returnships, veterans).

### 2. Check for an existing application

Sign in if the applicant has an account, open "My Applications", and look for this
requisition. If it is there, record `ALREADY-APPLIED` with the quoted status. If a
half-finished draft exists, RESUME it instead of starting over.

### 3. Fill

Prefer manual entry over "autofill from resume". Resume parsers drop job rows, rewrite
titles, invent schools, list projects as employment, and inject the wrong address.
If you do autofill, check every row against `profile.yaml` afterwards.

Only the jobs in `profile.yaml -> jobs` are employment. Anything under
`not_employment` (clubs, side projects, unpaid research, competitions) must never go
into a work-history section.

### 4. Capture, validate, submit, record

1. Run `capture_review.js` in the page, then save a page snapshot to
   `<run_id>_review.txt`. The browser writes this file. Never hand-write or edit it:
   it is the only proof the submission was correct.
2. Write `<run_id>_check.json` describing what the page ACTUALLY shows (format below).
3. `apply-agent validate <run_id>_check.json`. Submit ONLY on PASS.
4. Screenshot, click Submit ONCE, read the result, quote the confirmation verbatim.
5. Record IMMEDIATELY: `apply-agent record <url> SUBMITTED --note "<confirmation text>"`.
   A crash after submitting but before recording is how duplicate applications happen.

## The check file

```json
{
  "company": "Acme", "role": "Software Engineer Intern", "url": "https://...",
  "fields": {
    "first_name": "Jordan", "last_name": "Rivera", "email": "jordan@example.com",
    "phone": "(555) 010-0000", "address": "1 Main St", "city": "Springfield",
    "state": "ST", "zip": "00000",
    "school": "Example State University", "degree": "Bachelor of Science",
    "field_of_study": "Computer Science", "gpa": "3.60",
    "edu_from": "2024", "edu_to": "2028", "grad_date": "May 2028",
    "work_experience": [
      {"company": "Acme Analytics", "title": "Software Engineer Intern",
       "start": "05/2026", "end": "08/2026"}
    ],
    "work_authorized": "Yes", "needs_sponsorship": "No",
    "resume_filename": "Resume_SWE.pdf",
    "race": "...", "gender": "...", "veteran": "I am not a veteran", "disability": "No",
    "how_did_you_hear": "Company website"
  },
  "fields_not_on_form": ["address"],
  "accepted_blanks": ["Employee ID (if applicable)"],
  "free_text_used": ["why_this_company"]
}
```

- Every standard field must be filled OR listed in `fields_not_on_form`.
- Every other question goes in `fields` under a descriptive key (`salary_expectation`,
  `willing_to_relocate`, ...). The validator matches it to `answers.yaml`.
- `accepted_blanks`: optional page labels that are legitimately empty.

## Status vocabulary

| Status | When | Note must contain |
|---|---|---|
| `SUBMITTED` | Confirmation reached | The confirmation text, verbatim |
| `ALREADY-APPLIED` | Found in My Applications | The listed status |
| `SKIPPED-INELIGIBLE` | Fails a hard requirement | The exact requirement quote |
| `SKIPPED-DEAD` | Posting closed / 404 | What the page said |
| `BLOCKED-CAPTCHA` | Any CAPTCHA | Where it appeared |
| `BLOCKED-EXISTING-ACCOUNT` | Sign-in rejected | The error |
| `BLOCKED-NEEDS-ANSWER` | A question with no stored answer | The exact question |
| `BLOCKED-AUTOMATION-REJECTED` | Site rejects automation (e.g. Ashby) | What happened |
| `BLOCKED-SITE-DEFECT` | Site broke the form | The failing control |
| `DEFERRED-OTP` | Anti-bot code after Submit | The code and text |
| `NOT-SUBMITTED-VALIDATOR-FAIL` | Validator said FAIL | The errors |
| `NOT-REACHED` | Ran out of time | Where you stopped |

**Evidence rule.** A `BLOCKED-*` status needs evidence from THIS requisition. Never
infer a blocker from a sibling posting on the same site: a worker once marked three
working Tesla postings as broken because a fourth was. If you did not reach the failure
point, the honest status is `NOT-REACHED`.

## Per-site pitfalls

**Workday** (`*.myworkdayjobs.com`). Usually the most automatable.
- The resume parser corrupts work history. Use "Apply Manually".
- Date spinbuttons ignore clicks: focus the month field, then type `MMYYYY` in one go.
- Some steps need TWO "Save and Continue" clicks: one saves, one advances.
- A missing work row is often a render glitch. Reload before calling it data loss.
- Each company has its own Workday account. Sign in before creating one.

**Greenhouse** (`greenhouse.io` and company-hosted boards on the same backend).
- After a few submissions from one session, Submit may return HTTP 428
  `captcha-failed` and email a code. That is `DEFERRED-OTP`. Stop.
- `react-select` dropdowns (School, Degree, Country): setting the value with
  JavaScript is ignored. Type the text with real keystrokes, then press Enter. After
  that, `input.value` stays empty even though the choice committed. That is a capture
  artifact: verify the visible text and list the label in `accepted_blanks`.
- Required essays sometimes show "This field is required" while holding text. React's
  state desynced. Re-type with real keystrokes. If it persists: `BLOCKED-SITE-DEFECT`.

**Forms inside an iframe.** `capture_review.js` sees 0 fields. Open the iframe's own
`src` URL as its own tab and work there.

**iCIMS** (and AMD, Schwab on iCIMS). An hCaptcha gates the LOGIN step. One human
sign-in unlocks every role on that tenant. Report it as a batch unlock.

**Ashby** (`jobs.ashbyhq.com`). Rejects automated submissions as spam. Record
`BLOCKED-AUTOMATION-REJECTED` without attempting.

**Oracle Cloud / Taleo.** Account creation usually emails a one-time code (account
verification, see R5).

**Microsoft / Eightfold.** OAuth-only signup. Never use the applicant's Google or
Microsoft password. `BLOCKED-NEEDS-ANSWER`, naming the providers.

**Amazon.** Image CAPTCHA at account creation. `BLOCKED-CAPTCHA`.

**Tesla.** Three parallel workers triggered a site-wide WAF block that lasted days.
One worker per site, always.

**Application caps.** Some employers (TikTok/ByteDance) allow only a couple of
applications per season across all roles. The human chooses which. Never spend a slot.

**Exclusivity questions.** Some firms ask you to declare one role your "top preference"
and forfeit the rest. That is the applicant's decision: `BLOCKED-NEEDS-ANSWER`.

## Turn discipline

Fill 5-10 fields with consecutive calls, then take ONE snapshot. Re-snapshotting after
every keystroke is what makes a run cost ten times more with no extra output. Hard-stop
around 45 turns per role and record the honest status.
