"""apply_agent: guardrails for letting an AI agent fill and submit job applications.

The agent drives the browser. This package decides whether what it filled is safe to
submit. Everything personal lives in two files the user writes for themselves:

    profile.yaml   who you are (identity, education, jobs, EEO answers, resumes)
    answers.yaml   every non-profile answer you have decided, plus approved essays

Nothing in this package knows anything about any particular applicant.
"""

__version__ = "0.1.0"
