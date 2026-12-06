# サポートとリリース方針

## サポート対象

サポートの基準は README の動作要件を満たし、互換性欄に検証結果が記録されている環境です。Omarchy と同梱の `omarchy-local-ai` で確認したバージョンと操作、Strata の記録上のバージョンは README を参照してください。Strata の最小対応バージョンと実機でのモデル起動・共有・ペアリングは未確認です。[動作要件](../README.md#host-requirements) · [互換性](../README.md#compatibility) · [動作確認の記録](runtime-verification.md)

## 報告先と振り分け

- Strata Bridge の不具合は「バグ報告」、機能追加や改善は「機能の提案」から投稿してください。投稿前に既存 Issue を検索し、同じ問題があれば再現情報をその Issue に追記してください。[Issue 一覧](https://github.com/yu1sh/omarchy-strata-bridge/issues) · [投稿フォーム](https://github.com/yu1sh/omarchy-strata-bridge/issues/new/choose)
- バグ報告は、検証済みの環境で再現するか、どの構成要素で起きるかを確認します。情報が足りなければ再現手順やバージョンの追記をお願いします。Bridge を介さずに再現する場合は、該当する Omarchy、`omarchy-local-ai`、Strata などの上流プロジェクトに報告してください。
- 脆弱性の詳細は非公開で報告してください。[SECURITY.md](../SECURITY.md)

## バグ報告に含める情報

- Omarchy、`omarchy-local-ai`、Strata のバージョン。分かれば Strata Bridge のバージョンまたはコミットも添えてください。
- 再現手順、実行したコマンド、期待した動作、実際の出力のうち関連する行。
- 投稿前に、コマンドや出力に含まれる鍵・認証情報・ホスト名・tailnet 名・ユーザー名・ホームの絶対パスを伏せ字にしてください。

## バージョンの付け方

初回リリースのタグを付けるかどうかと、そのバージョンはリポジトリ管理者が決めます。現在の manifest のバージョンは `1.0.0` です。[manifest.json](../manifest.json)

- 検証と公開 API の整理を続ける間は、初回公開を `0.x` にすることを推奨します。この場合、互換性に影響する変更はマイナー版にまとめ、変更内容と移行手順をリリースノートに記載する運用を推奨します。互換性を保つ修正にはパッチ版を使えます。
- コマンド名や出力形式などの公開 API が定まり、クリーン環境での導入と主要な操作の検証が済んだら、`1.0.0` を選べます。安定版では、公開 API の互換性を壊す変更でメジャー、互換性を保つ機能追加でマイナー、互換性を保つバグ修正でパッチを上げる運用を推奨します。[Semantic Versioning](https://semver.org/lang/ja/)
