# Changelog

リリース前の変更は `Unreleased` に、利用者にとって何が変わるかが分かる形で記録します。追加は `Added`、変更は `Changed`、廃止予定は `Deprecated`、削除は `Removed`、修正は `Fixed`、セキュリティ対応は `Security` に記載します。該当する分類だけを使います。

公開時は該当する項目を `バージョン - YYYY-MM-DD` の節へ移し、互換性を壊す変更には影響と移行手順を添えます。新しいリリースを上に置きます。[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · [バージョンの付け方](docs/support.md#バージョンの付け方)

## Unreleased

### Added

- Added a quick start, host requirements, troubleshooting, and a widget preview to the README.
- Added contributor instructions.
- Added drafts of the upstream proposals, with fact checks, reproductions and duplicate searches (nothing posted).
- Issue と PR のテンプレート、サポートガイド、リリースノートの記載手順を追加。
- バーのウィジェットで、問題があるときはグリフも警告記号に切り替わるようにし（色だけに頼らない）、ボタンにアクセシビリティの名前とロールを設定した。

### Fixed

- The derived run config now keeps the source `model_name` and adds the model ID to `aliases` (a config without `model_name` still gets the model ID as its `model_name`), so models whose Strata settings depend on `model_name` (such as native IQ packs that need `--spec`) start again.
- Corrected the paired model example to use the host-qualified model ID.
- Hardened the helper: `STRATA_BRIDGE_SERVE_EXTRA` no longer adds arguments to `strata serve`, and the post-update hook now skips a missing helper, times out after 60 seconds and always exits 0 so `omarchy update` is never blocked.
- バーの右クリックから開ける読み取り専用の Strata ダッシュボードを追加。

### Changed

- README に利用対象、共有範囲、併用時の注意点とトラブルシューティングを追記し、仕組みを説明する文書を追加した。
- プラグイン ID と公開履歴の再確認、main の UI 検証結果、実機検証チェックリストを記録した。
- CI の Actions をコミット SHA に固定し、pyflakes のバージョンを固定した。
