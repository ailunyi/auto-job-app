# Apply Agent: let your AI agent fill job applications, safely

`apply-agent` is the guardrail layer for having an AI agent (Claude Code, Codex, or any
agent with a browser tool) fill and submit job applications for you. **The agent drives
the browser. This framework decides whether what it filled is safe to send.**

It came out of a real campaign: several hundred internship applications filled by agents
over a few months. Everything here exists because an agent once did the opposite:

| What an agent actually did | What stops it now |
|---|---|
| Typed "$27.00 per hour" and "driver's license: Yes" on forms the applicant never answered | Every non-profile answer must come from `answers.yaml`, or the agent stops and asks you |
| Rounded a 3.72 GPA up to 3.75 | The validator never allows a GPA above yours |
| Let a resume parser add a student club as a job | Only jobs listed in your profile may appear in work history |
| Wrote its own "why us" paragraph | Long text must match an essay you approved, word for word |
| Submitted while the site showed an essay as filled but stored it as empty | `aria-invalid` fields block submission |
| Skipped validation and clicked Submit "as a test" | No machine page capture means FAIL. Submit only on PASS |
| Retried a CAPTCHA wall 40 times | Roles that hit the same human-only wall 3 times are parked and listed for you |
| Corrupted the job queue when two workers wrote at once | Atomic writes under a lock, tested with nine concurrent writers |

## How it works

```
jobs.csv ──► apply-agent build ──► queue ──► apply-agent next ──► brief ──► YOUR AGENT
                                                                              │ fills the form
                                                                              ▼
                     apply-agent record ◄── Submit ◄── PASS ◄── apply-agent validate
                                                                (profile.yaml + answers.yaml
                                                                 + machine capture of the page)
```

1. **You** write `profile.yaml` (who you are) and `answers.yaml` (every other answer
   you've decided, plus essays you wrote). These are the only things an agent may type.
2. **You** list jobs in `jobs.csv`.
3. `apply-agent next` hands one job to one agent, with a brief containing the
   [playbook](src/apply_agent/data/AGENT_PLAYBOOK.md): eligibility first, never invent,
   never write prose, never touch CAPTCHAs or passwords.
4. The agent fills the form, runs [`capture_review.js`](src/apply_agent/data/capture_review.js)
   in the page, saves a snapshot, writes a check file, and runs `apply-agent validate`.
5. **Only on PASS** does it click Submit, then it records the confirmation text.
6. Anything only you can do (a CAPTCHA, a question you haven't answered, an account you
   own) shows up in `apply-agent needs-you`, grouped so one action unlocks many roles.

## Quick start

Requires Python 3.11+.

```bash
git clone https://github.com/ailunyi/auto-job-app.git
cd auto-job-app
pip install -e .

# Make a PRIVATE folder for your job search, outside the repo.
mkdir ~/job-search && cd ~/job-search
apply-agent init            # writes profile.yaml, answers.yaml, jobs.csv, .gitignore
```

Fill in `profile.yaml` and `answers.yaml` (the templates explain every field), put your
resume PDFs where `profile.yaml` points, add jobs to `jobs.csv`, then:

```bash
apply-agent doctor          # catches profile mistakes before an agent repeats them 50 times
apply-agent build           # jobs.csv -> queue (add --exclude-role "data scien" etc.)
```

### Run one application by hand with your agent

```bash
apply-agent next --worker w1 --out brief.txt
claude -p < brief.txt       # or paste brief.txt into any agent that has a browser tool
```

### Run it unattended

You need a browser your agent can drive. The tested setup is
[chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) attached to
a dedicated Chrome per worker:

```bash
./scripts/start_chrome.sh 9401                     # a separate Chrome profile for worker 1
cp scripts/mcp_w1.example.json mcp_w1.json         # points the MCP at port 9401
./scripts/run_worker.sh w1 9401                    # loops: claim -> agent -> release
AGENT=codex ./scripts/run_worker.sh w2 9402        # or another agent
```

Each job gets a **fresh** agent process, so one broken form can't poison the next job,
and a crash loses one job instead of a batch. Create `.apply/PAUSED` to stop every
worker before its next job.

**Sign in to job sites inside the worker's Chrome window**, not your everyday browser.
When `needs-you` reports a CAPTCHA or an existing account, solve it there once and the
worker reuses the session.

## Commands

| Command | What it does |
|---|---|
| `apply-agent init` | Create the template files and gitignore them |
| `apply-agent doctor` | Check your profile/answers for mistakes |
| `apply-agent build [--exclude-company RE] [--exclude-role RE]` | Build the queue from `jobs.csv` |
| `apply-agent next --worker W [--out FILE]` | Claim one job, print its agent brief |
| `apply-agent validate CHECK.json` | PASS/FAIL gate. Exit 0 = safe to submit |
| `apply-agent record URL STATUS --note "..."` | Log an outcome (evidence required) |
| `apply-agent release --worker W` | Hand back an unfinished job |
| `apply-agent status` | Queue and outcome counts |
| `apply-agent needs-you` | What only you can unblock, grouped by site |
| `apply-agent playbook` | Print the rules the agent follows |

## Your data stays yours

- `profile.yaml`, `answers.yaml`, `jobs.csv`, `.apply/`, and every capture/check file
  are added to `.gitignore` by `init`. Keep your job-search folder **outside** this repo.
- Nothing is sent anywhere by this package. It reads local files and runs locally. Your
  agent's provider sees whatever your agent sends it, as it would anyway.
- Never put passwords in these files. If an agent needs to create a site account, give
  it a password through your agent's own secret handling, and use a unique one.

## Be honest about what this is

- **You are responsible for every application it sends.** Read the outcome log. Spot
  check submissions. Some employers ask applicants not to use automation. Respect that.
- **It won't beat anti-bot systems, and it is not supposed to.** CAPTCHAs, OAuth-only
  sign-ins, and "you look automated" walls come back to you as `needs-you` items.
  Expect a real fraction of roles to need a few seconds of your time.
- **Quality over volume.** One wrong application at a company you care about costs more
  than ten skipped ones. The validator is strict on purpose. When it blocks something
  you think is fine, fix the profile or the answer, don't weaken the check.
- **Agents cost money.** A clean application is roughly a few dollars of model usage;
  a fight with a broken form can cost more. Workers hard-stop around 45 turns per role.

## Also in this repo: evidence-grounded resume tailoring

The [`resume-agent`](README.md#resume-tailoring) MCP server tailors a LaTeX resume per
posting without letting the model invent anything. It pairs naturally with this: tailor
first, then apply.
