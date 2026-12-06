# Contributing

Keep changes focused. For bug reports, include your Omarchy, `omarchy-local-ai`, and
Strata versions, the commands you ran, and relevant output with API keys removed.
See [SECURITY.md](SECURITY.md) for reporting security issues.

Run these checks from the repository root:

    python3 -m unittest discover -s tests -v
    node --test tests/report.test.js
    git diff --check

See [Tests](README.md#tests) for optional engine and GPU requirements and the Omarchy
desktop checks. For compatibility or widget changes, record the versions, what you
tested, and which checks remain unverified.
