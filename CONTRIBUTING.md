# Contributing

変更は目的に必要な範囲に絞ってください。報告先とバグ報告に必要な情報は[サポートガイド](docs/support.md)を参照してください。[バグ報告・機能提案のフォーム](https://github.com/yu1sh/omarchy-strata-bridge/issues/new/choose) · [セキュリティ報告](SECURITY.md)

変更を提案するときは [PR テンプレート](.github/pull_request_template.md) に沿って記入し、利用者に関わる変更は [CHANGELOG.md](CHANGELOG.md) に追記してください。

Run these checks from the repository root:

    python3 -m unittest discover -s tests -v
    node --test tests/report.test.js
    git diff --check

See [Tests](README.md#tests) for optional engine and GPU requirements and the Omarchy
desktop checks. For compatibility or widget changes, record the versions, what you
tested, and which checks remain unverified.
