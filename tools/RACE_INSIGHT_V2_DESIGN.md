# RACE INSIGHT V2 — 並行再構築設計案
2026-12-13 / 状態: 設計レビュー（本番切替・書込許可ではない）

## 1. 目的と境界

**所有者指示・P0更新（2026-12-15）**：最優先は①GAS完全非依存化、②既存自動タスク・GitHub Actionsによる確実なデータ取得・照合・正式保存・保存後再読・必要な公開の実運用である。V2構築はこの両目標を達成する手段であり、設計・CI・台帳整理のみを目的化しない。旧2026-12-13のP0優先順位・取得制限と矛盾する記述は本指示を優先する。担当の定時収集と時点依存データ取得、未達工程の復旧・受入に必要な取得を実行し、最新差分に絞って安全に完結する。合成試験や読取だけで実取得・実保存を代替したと判定しない。大量の過去不足補完・件数稼ぎ・新規研究・学習は基盤安定化まで下位とする。既存5タスク、担当境界、利用条件・robots、原典・全車/全頭・本人照合、時点証明、技術的書込許可・時間枠・排他・再読・公開・原本保全の条件を維持する。必要なら正式仕様書・台帳構成・取得経路・定時運用設計を見直してよいが、変更は依存・復旧・競合・品質を検査し、PR/実運用受入と担当指示の同期を経る。停止条件未達のGASは維持する。既存の取得失敗・未起動・未保存を最優先で解消し、実証済みの定時取得・保存・再読・公開、GAS実依存解消、復旧可能性をもって達成判定する。

最優先P0「GAS完全非依存化・既存自動タスクでの確実なデータ取得」を維持する。V2はその達成手段として、実取得・照合・保存・再読が止まっている工程を先に解消する。GitHub Actions + Python の並行再構築は実運用の改善に必要な範囲で進める。既存 keirin-insight / jra-insight リポジトリ、Google Sheets正式原本、正式PASS・事前観測・研究・予想履歴、公開URLを保全する。新規リポジトリ・有料サービス・投票/予想販売・新規定常タスク・重複した正式台帳を作らない。既存定時運用を無断停止しない。公開原本・認証情報・取得許可を変更しない。本設計案は競輪STAGED_INTAKE_V4.mdと競馬現行仕様V1.8の書込・照合・公開条件を置き換えない。

## 2. 起点（設計時の確認）
- KEIRIN main 214a9f7f1399abfee9b8c96cbed551cf2a810b5a。V4 blob b4d984c7a280f7db15e3ea0f892aecf860367905。scripts直下26ファイル、workflows 7本（取得・公開・検査・UIを含む）。既存 daily board 5定時枠、旧公開、過去照合、選手ID、品質/Pages経路を保持。
- JRA main 9e10b5b23808261ad2f4ec460131fc468c43bc2e。現行仕様A1:B13。scripts直下4ファイル、check-sheets.yml 1本、定時19:17 JST。定時過去1R書込の有効行なし。既存の明示受入・再処理経路を保護。
- 競輪PR158はmain CI成功（48975210119/48975210141）。ライン注記独立再読、改修後定時受入は未確認。PR136原典受入待ちを維持。旧V99/V100と日次台帳の直近7日比較（12/5〜11、run48973838828）旧499R、新265R、共通257R（51.5%）、旧のみ242R、新のみ8R。原文差異・出走表なし等は別管理。比較結果だけで移行合格としない。
- 外部制約（JRA robots取得403、定時起動遅延、ChatGPT自動書込承認、GAS実トリガー確認不能）は設計と独立した未解決事項。アクセス制限を迂回しない。観測された最終実行時刻と調査時刻を区別。

## 3. V2の論理構造
既存2リポジトリ内に隔離された v2/ を段階的に実装する。共通のオフライン契約はJRA PR43・競輪PR160でmain統合済み（保存済み1Rずつの実原典読取専用受入成功、新規保存未受入）。単一実行の流れ:
1. plan: JST要求日・対象キー・担当権限・公式仕様版を検査。上限/実行時間、発走前時点、原本境界を固定。
2. fetch: 競技別の許可された掲載元アダプター。robots・HTTP状態・時点・URL・原文証拠を記録。アクセス不可はHOLD、推測補完なし。
3. validate: 競技別の全車/全頭、本人、開催、着順、例外、既存差分検査。発走前観測と確定結果を別契約にする。共有化は共通処理のみに限定し、各競技の条件は弱めない。
4. persist: 原本別の唯一の書込担当。既存正本を再読して計画と照合し、許可範囲内の差分を保存。対象・既存行・キー・件数・注記/出典を再読。未知の書込結果を自動再試行しない。Google APIの読み書き間に他の外部書込があり得ることを前提とする。
5. build: 保存済み・公開許可済みのデータのみから現在の公開スキーマ互換のJSONを作成。正式PASSと日次未正式データを混ぜない。過去予想の改変をしない。
6. publish: 変更前版を保全し、差分・CI・機密検査を通過した配信のみ。失敗時は既存公開版を維持。Pages再取得の値一致と画面動作を独立検証。
7. report: 実行ID、要求日/対象日、予定/実開始/終了、段階別状態、キー件数、書込試行と確定件数、公開結果、保留理由、再開点を既存管理経路へ記録。未確認はnull相当で0と区別。生原本行・認証・私的証拠を公開しない。

共通状態は NOT_RUN / SOURCE_HOLD / VALIDATION_HOLD / PREWRITE_REJECTED / WRITE_UNCONFIRMED / VERIFIED_NO_CHANGE / VERIFIED_SAVED / PUBLICATION_FAILED / PUBLISHED。個別保留は安全な別対象を継続できる。書込成否不明・重大な原本競合は当該書込経路とそれに依存する公開を止める。成功の根拠を状態だけでなく検証結果に持つ。テスト/読取専用実行と本番は権限・トリガー・排他を分離。定時の起動遅延は実開始で判定し、禁止時間帯を拡張しない。

## 4. 再利用する既存機能
| 責務 | KEIRIN | JRA |
|---|---|---|
| 取得 | collect_kdreams_result / collect_historical_pair / collect_tospo_entry / result_robots 等 | jra_result |
| 検証・候補 | compare_race_results / result_hold_diagnostics / auto_daily_results | check_sheets |
| 保存・再読 | upsert_daily_sheets / enrich_daily_rider_stats の空欄補完 | save_result |
| 移行監査 | audit_v99_race_shape | check_sheets の原本差分・再処理検査 |
| 公開 | build_daily_board / build_feeds / 既存正式公開ツール | audit_saved_predictions / 既存公開監査 |
共有コードはまず同じ入出力契約と合成テストを各リポジトリで検証する。暫定的に JRA の v2/intake_contract.py を共通ロジックの編集起点とし、競輪側は同一内容の管理されたミラーとする。変更は両PRで同一blobを確認し、CIを双方で合格させる。片方だけの派生実装・旧版ファイルの残置を禁止する。将来の単一配布方式は実行時の外部依存・費用・復旧性を確認後に選択する。現時点で片方の本番リポジトリへ実行時依存を追加しない。各競技の取得器・安全ガード・テストを再利用する。

### コード整理の受入条件
新規コード・修正ごとに責務、呼出元（Python/import、CLI、Actions、GAS、自動タスク、サイト）、既存の代替処理、参照されるスキーマを確認する。同一責務の旧実装・不要変数・重複関数・一時調査コード・無効な指示を、代替が受入済みで依存先がない場合は同じPRで削除または置換する。削除対象と理由、代替先、回帰検査、復旧コミットをPRに記載する。単なるファイル名の変更や、旧版を別フォルダに退避して現役コードを増やす手法は採らない。Git履歴を旧版の保全手段とする。V2並行検証中に必要な現行本番コードは一時的な併存として扱い、受入・切替後の撤去対象と条件を記録する。正式原本・唯一の証拠・安全ガードは削除しない。既存の仕様・担当指示の整理は切替と同期する。
共通契約は一単位を1レースに限定し、全候補のキー先頭に同じレースIDを要求する。同一レースの原本に候補外キーがあれば拒否し、既存全台帳の索引を重複生成せず対象レースのみを比較する。候補の全車/全頭の妥当性・公式本人・時点・権限の検証は引き続き競技別の責務。

## 5. データの役割
Google Sheetsは正式原本（競輪: 現行正式証拠と日次台帳の区分維持、旧V99/V100保全。JRA: 全レース台帳＋全出走馬成績等）。GitHubはコード・仕様・許可済み公開JSON・回帰テスト。実行証拠は既存許可済み記録先に保存し、公開ログは非機密集計に限定。キーは既存競技別形式を維持（競輪 開催日|2桁場|R＋車番、JRA レースID＋馬番）。公式選手/馬IDは別管理。同名結合禁止。観測時刻と発走時刻を分離。旧台帳移行は新旧対応表と件数・キー・内容・証拠の比較から開始し、公開条件が未達のデータを移行で昇格させない。

## 6. 段階と受入
- A 設計・棚卸し: 両競技の起動経路、書込先、読み手、権限、GASトリガー、復旧経路を一覧化。設計案をレビューし、正本・担当指示の同期範囲を確定。
- B 最小のオフライン基盤: 既存リポジトリの隔離v2/に共通状態・入力契約・合成1R・差分計画・再読検査を実装。合成のみで成功、保留、重複、部分、通信断、再読不一致、事前時点逸脱、権限不許可を検証。原本・ネットワーク・公開なし。既存CIを再利用し、旧処理は動かさない。
- C 読取専用並行: 既存の許可された原典・原本と同じ入力で旧/V2を照合。競輪1R・JRA1Rを最小単位とし、全車/全頭、本人、既存行/時刻、差分結果を比較。取得不可ならHOLD。CIのみを実運用成功としない。
- D 実保存受入: 担当範囲・現行書込条件内の対象1Rを選ぶ。許可された単一書込経路で保存し再読、再処理追加0、出典/注記一致、旧データ無変更を確認。V2と旧の同時書込は禁止。競技別の定時・手動・公開条件は既存仕様のまま。
- E 定時・公開受入: 既存定時枠における実起動と対象別結果を検証。対象なし/未実行/書込失敗/遅延を分離。新旧比較で未解決の欠損・重複・差異を説明。公開JSONの互換、再取得一致、iPhone UIを検査。少なくとも連続した実運用期間を観測し、正式仕様の停止条件を全て満たすこと（期間・対象範囲は切替PRで決定）。
- F 切替と整理: 実トリガー・依存・代替稼働・復旧手順の確認が揃った経路だけを置換。旧原本・履歴は保全、GAS停止は条件確認後。不要コード・重複台帳・指示の整理は依存解消と復旧可能性を検証してから。問題発生時は旧経路に戻す。ただし書込成否不明は原本確認までどちらも当該書込を再開しない。
全段階は小さなPRと検証済み受入証拠で管理。運用の停止や再設計の一括投入はしない。実行時間・課金枠・保守量を実測し、Actionsの本数削減は責務と安全性が同等以上の場合のみ。

## 7. 直近の作業
自動タスク運用: Aの依存関係表とBの合成契約。データ量管理: 新旧比較と受入証拠を既存管理Pageへ。サイト管理: 配信スキーマと復旧の互換条件。研究分析: 既存データ・予想時点・検証履歴を保全、研究の新規拡大はP0を妨げない範囲。5専任タスクは既存運用維持。外部障害は既存障害対応へ引き継ぐ。設計PRの変更は文書のみ、既存品質CI以外の本番処理は起動しない。切替は別PRの実受入後。

## 8. サイト情報設計（2026-12-13、iPhone最優先）
設計案。P0のGAS非依存・実運用受入を阻害しない範囲でUIを並行設計し、稼働中のサイトは置換受入まで維持する。現行公開入口を統合フロントとして再利用し、競輪/JRAの収集リポジトリは独立維持。別サイトの新設や原本コピーを前提にしない。

### 現状の根拠
現行 keirin-insight root のHTMLは58ファイル（移行用リダイレクト含む。全ての利用状況を証明した数ではない）。index.htmlは競輪予想、jra-coverage.htmlは競馬予想、research-hub.htmlは両競技の研究・管理を混在させ、prediction-log.html と saved-predictions.html が予想の記録・閲覧を分担する。race-index-live.html と race-result-detail.html は競輪正式結果検索。daily-board.html は日次出走表・結果。jra-research.html と keirin-research.html のメニューは共通ホームの4項目と異なる。JRA READMEは統合フロントのjra-coverage.htmlへ案内し、JRA repoにはprediction-audit.htmlとpublic-prediction-audits.jsonが存在する。research-hub 2.html はresearch-hub.htmlへの互換リダイレクトであり、名称だけで削除しない。site-ui.cssには既存モバイルスタイルあり。今回はソース構成を検査したもので、実機操作・クリック計測・全58ページの呼出関係は未検証。

### 目標サイトマップ
- RACE INSIGHT（既存公開URLを維持、競輪/JRAの常時切替）
  - 開催・レース：日付→場→R、発走前/発走済/確定/未取得、開催なし区別、今日/過去/翌日、競輪は級班・時間帯、JRAは芝ダート障害・距離・重賞等で絞込。
    - レース詳細（同じ競技別レースキーを保持）：概要・出走表 / 分析・予想 / 確定結果 / 事後検証。別ページへ戻らず同一Rで切替。選手/馬・コース等の詳細へリンク。
  - 予想：選択Rの評価・根拠・不確実性・不足項目・時点、保存済み予想と版、予想入力の出典。現状の保存済み閲覧、手動記録、将来の生成/正式保存を明確に分離。未実装操作は無効または未対応表示。
  - 検証：予想ID＋レースキーで過去予想と確定結果、機械的な一致点、敗因、改善仮説、検証履歴。未検証と未取得を分離。研究や予想の事後改変を禁止。
  - 研究：競技別のテーマ検索・比較・根拠。競輪はライン/単騎/級班/選手/場、JRAは能力/近走/距離/コース/血統/脚質/調教/状態/騎手/厩舎/生産/馬場等。母数・反例・条件・時点を表示し少数例を区別。選手/馬/開催場の詳細データは検索とレース詳細の両方から到達。
  - データ：収録数、品質、更新日時、欠損、結合、正式/日次区分、公開・照合状況。技術監査、障害、同期状態は下層の管理詳細へ。原本・認証・非公開証拠を露出しない。
主要5入口は全ページで同じ順序・名称。競技選択とレース選択は共通状態（明示URL/queryを優先）、JRAを二次メニューに隠さない。トップは既存のレース選択を活かして開催・レースへ誘導。ユーザーの通常操作は開催選択→レース選択→詳細内タブの短い経路。全5入口の操作でスポーツ/日付/場/Rを誤って引き継がない。データがない場合に別Rを代用しない。

### 既存ページの統合先（候補、削除指示ではない）
| 現行 | 統合先・扱い |
|---|---|
| index.html / jra-coverage.html / daily-board.html | 開催・レースの共通UIへ。既存URLは互換入口 |
| race-index-live.html / race-index.html / race-result-detail.html / race-day-replay.html / race-analysis-v12.html | 過去レース検索と同一R詳細。正式結果と日次を区別 |
| prediction-log.html / saved-predictions.html / JRA prediction-audit.html | 予想・検証の役割を整理。元予想と時点は維持し、二重記録しない |
| keirin-research.html / jra-research.html / line-research.html / research-hub.html / research-pack系 / A級・ライン・選手研究系 | 研究検索・テーマ詳細。研究記録と既存出典を保持 |
| rider-records-live.html / rider-records.html / rider-recent-form.html / rider-track-records.html / track-results-live.html / track-analysis.html | 選手/場のデータ詳細（JRAは将来馬/コースを同階層で提供） |
| data-volume.html / coverage-audit.html / publication-audit.html / sync-monitor.html / race-audit-progress.html / data-consistency-audit.html / その他品質監査系 | データ・品質→管理詳細。通常レース導線から分離 |
| horse.html / research-hub 2.html | 互換URL・参照確認。移行後も必要なリダイレクトのみ維持 |
上表は主要例の分類。削除前に全HTML/JS/CSS、リンク・query・外部公開URL、JSONスキーマ、CIを棚卸しし、機能の対応先と復元方法を確定する。旧版の機能実装を残さず、互換入口は同じ現役実装に到達させる。旧研究記録の削除は禁止。

### iPhone UX・受入
- 主要5項目の固定下部ナビ候補（safe-areaを考慮、拡大時も操作可能）。競技切替は上部に常時表示。レース詳細内タブは上部、戻る/直リンク/再読で選択を保持。
- 選手/馬名、車番/馬番列を固定、表は内部横スクロール。本文を画面外に押し出さない。重要情報を先に、詳細は開閉。44px相当以上の操作領域を目標、文字拡大・VoiceOverラベル・コントラスト・フォーカス・縮小動作を検査。
- 取得時刻・出典・検証区分を見える位置へ。未収録/未発表/取得障害を別状態にし、0や単騎に置換しない。予想では事前観測のみ、結果では確定データを独立表示。JRAの競馬固有項目・競輪の競技固有項目は共通評価原則を維持。
- 公開JSONは現行契約を優先、必要な場合のみ後方互換の変更。ブラウザから原本認証/直接書込をしない。GitHub Pagesの静的UIだけでは安全なオンデマンドAI生成・正式保存を保証しない。既存の許可済みバックエンド実行と保存再読の受入後に有効化する。
- 目標：ホームから対象競技/レース選択と詳細へ3操作程度（フィルタ選択を除く目標）、主要5入口は1操作、同一Rの出走表/予想/結果/検証切替は1操作。これらは設計目標で実測ではない。
- 実装順：①共通ナビ/ルート契約と旧URL対応表 ②両競技の開催・レース詳細（JRAの公開データ不足を未取得表示し競輪の値で代用しない）③予想閲覧・検証 ④研究/データ整理 ⑤旧入口の置換・不要コード撤去。JRA優先配分を維持し、両競技の同段階受入。
- 受入：既存公開JSONとの一致、旧URL/query・戻る・競技切替・未収録/非開催/障害表示、予想の時点分離、主要操作のブラウザCI、375px/390px幅・文字拡大、Pages再取得・実iPhone Safariを個別検査。未実機検証は明記。切替失敗時は直前の公開版へ戻し、既存原本を変更しない。

## 9. 2026-12-13 受入更新
- Bの共通基盤・競技別アダプター・オフライン試験をJRA #43と競輪 #160で統合。Cの既存保存済み1Rに限った実原典再処理をJRA中京3R16頭（run49098719091）、競輪玉野5R7車（run49098790511）で受入。どちらも厳格差分は検出、既存再処理条件ではVERIFIED_NO_CHANGE、writes=0。新規保存や全期間受入の証明ではない。
- Dの実装着手: JRA #44、競輪 #161で既存保存関数のオプション追加ガードを検証中。既存の原典・本人・権限・重複・再読条件を維持し、新規レースの直前スナップショットにV2計画を作成、既存再読成功後に同一値の全体差分を比較する。順序を含む正規化済み値の比較であり注記・生値・時点の独立証明を代替しない。失敗時は既存の成否不明例外へ伝播、再追加しない。競輪は全車新規結果のみ（出走表・部分修復・正式PASSには適用しない）。現段階で本番呼出元からガードを有効化しない。次は既存許可条件の下で1Rずつ明示した実保存、再読、再処理追加0の受入。
- 定時・公開受入、GAS依存解消、旧コード撤去は未達。JRA定時書込許可行なし。共通設計は現行仕様を置換せず、両競技の受入を揃える。


## 10. 2026-12-13 実保存受入証拠（段階D・部分E）
- JRA #45 main db76e88: [run 49101888042](https://github.com/umeume6162-ui/jra-insight/actions/runs/49101888042)。12/12中京1R（14頭）、20:06 JSTにレース台帳1行＋出走馬成績14行の新規保存・再読、V2 VERIFIED_SAVED。別経路のGoogle正本再読でも対象1R・14頭、キー・馬番・馬ID重複0を確認。定時書込受入・公開再取得は未達。
- KEIRIN #136（本人別表記5名）と #162（所有者mainの既存再試行タグによる過去1R指定）を統合。main 519535e の [run 49103871743](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49103871743) にて12/12名古屋3R、20:28 JST、2媒体一致・全7車照合、V2 VERIFIED_SAVED、writeUnconfirmedCount=0、savedCount=1、eligibleExamined=1。別経路で正本7行・車番/着順重複0を確認。日次扱い（formalPass=false）。
- KEIRIN 公開コミット 8ef9181、[Pages run 49103905894](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49103905894) 成功。日次ボード・日別履歴の対象7車が正本と一致し、公開URLの直接取得（HTTP 200）でも選手・着順・決まり手・出典・取得時刻を確認。日次ボードの場名キーと日別履歴の場コードキーは既存互換のため変更しない。全配信・iPhone実機検査ではない。
- 段階Cの既存レース再処理証拠をログで再確認：競輪玉野5R [run 49098790511](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49098790511)、JRA中京3R [run 49098719091](https://github.com/umeume6162-ui/jra-insight/actions/runs/49098719091)。取得時刻等を保持する厳格比較はPREWRITE_REJECTED、再処理用比較はVERIFIED_NO_CHANGE、writes=0。読取専用の検査であり、本番書込関数の再実行を意味しない。
- 次の受入は上記新規保存対象での既存読取専用再処理比較、原本件数不変、定時実運用と旧経路比較。競輪は既存所有者main明示V2-Keirin-Replayの対象1キーを使う。JRAは既存所有者mainの明示再処理経路を使い、他モードと混在させない。旧GAS停止・定時V2拡大・新規書込許可・正式PASS変更はこの記録で承認しない。

## 11. 2026-12-13 定時移行・追加保存受入（20:55以降）
- 段階Dの新規保存対象の読取専用再処理: 競輪名古屋3R [run49104320059](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49104320059)、JRA中京1R [run49104612889](https://github.com/umeume6162-ui/jra-insight/actions/runs/49104612889)。厳格比較PREWRITE_REJECTED、再処理比較VERIFIED_NO_CHANGE、writes=0。Google別経路再読は競輪7車、JRA1R・14頭のまま。書込関数の再実行ではない。
- JRA #46 所有者限定・混在防止、#47 定時/明示1RのV2保存関数共通化をmain c01d617へ統合。Google現行仕様B12同期済み。定時 [run49104965422](https://github.com/umeume6162-ui/jra-insight/actions/runs/49104965422) は予定19:17に対して20:39 JST開始、permission_enabled=false、in_write_window=false、12/13中京1R13頭の候補確認、held_date、writes=0。定時書込許可なし・定時実保存未受入。明示読取 [run49104952569](https://github.com/umeume6162-ui/jra-insight/actions/runs/49104952569) は12/12阪神1R14頭 preflight_pass、writes=0。別途明示指定受入が必要。
- 競輪 #164 main 160eb3c に既存定時結果経路の1R毎V2検査を統合。CI/Pages成功。上限48R・720秒、既存発走条件、部分補完経路を維持。定時V2本番保存は未実証。
- 直近7完了日（12/6–12/12）独立Google比較 [PR164監査](https://github.com/umeume6162-ui/keirin-insight/pull/164#issuecomment-7671607468)：旧500R、新275R、共通267R（旧比53.4%）、旧のみ233R（出走表あり148R、なし85R）、新のみ8R。共通の車番構造差0、氏名表記差6R、着順表記差5R。これは20:55追加保存前の観測であり公式照合率・完全収録の証明ではない。旧公開処理はV96–V99/V100参照を継続。実GASトリガー未確認、停止不可。
- 競輪 #72 main 6ab8dd1、[run49106402960](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49106402960) は12/12静岡8Rを20:55 JSTにnetkeirin/chariloto一致・全7車照合して新規保存、VERIFIED_SAVED、writeUnconfirmedCount=0、formalPass=false。別経路で日次結果7行・車番重複0・出走表との本人情報一致。公開main 539533fe、[Pages49106453421](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49106453421) 成功、公開ボード・日別履歴の直接取得HTTP200、対象7車の氏名・府県・期別・着順・決まり手・例外・出典・取得時刻一致。発走時刻23:00、出走表7車preRace、ライン未取得。日次扱い。 [受入記録](https://github.com/umeume6162-ui/keirin-insight/pull/72#issuecomment-7671748610)。
- 次: 静岡8Rの既存V2読取専用再処理と原本件数不変を検査。残り4Rの氏名差補完、JRA阪神1R明示保存、定時V2実保存・連続稼働・公開/原本一致、旧GAS依存/実トリガー・復旧確認を優先する。GAS停止・定時書込許可・正式PASS変更は承認しない。

## 12. P0 公開数量の旧GAS読取分離（2026-12-13）
既存 daily board の本番入力は KI｜日次出走表・KI｜日次結果のみ（build_daily_board.py の fetch_sheets）。旧 build 関数は合成試験・旧fixture用であり、本番のGAS読取ではない。一方 build_feeds.py の旧公開結果はV96–V99、旧集計はV100/AI品質・ライン監査に依存。既存数量候補もV99の診断読取失敗で全体停止し得る。新しい `--independent-volume-preview` では日次2台帳・既存正式JSON・JRA既存原本から同一指標を計算し、旧V99の公開基準（ki.form）は値・履歴・観測日を変更せず保持。V99未読取はnull/RETAINED_NOT_READで、0件・当日増分・移行合格とみなさない。既存check-publication-feeds.ymlの所有者main明示タグ [preview-v2-volume-independent] で読取専用実証、公開書込なし・原典新規取得なし・Git差分なし。旧統合プレビューと旧公開処理は並行受入まで保全する。独立候補の実計測・既存指標/履歴検査は§37の実接続受入で確認済み。次段階は日報初回成功、担当間受入、既存公開指標の読み手との対応付けと保存・公開・再取得検証。旧GAS停止許可・数量公開許可・正式PASSは変更しない。JRA定時制限PR49 main dc171f4、統合後CI49108517377成功。競輪定時制限PR167 main315e588、統合後CI49108447457/49108447480とPages49108446663成功。実定時受入は別。

## 13. P0 サイト旧公開参照の分離（2026-12-13）
[PR #169](https://github.com/umeume6162-ui/keirin-insight/pull/169) main 653e3db、統合前PR CI [49109605932](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49109605932) / [49109605900](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49109605900) 成功。先行するPR #168（数量分離）の独立集計run49109118060/job151064547667成功（legacyRead=false、RETAINED_NOT_READ、公開書込なし）。管理系10ページを固定コミットで実読した範囲では data-feed.html が旧結果JSON、publication-audit.html が旧収集/ID集計JSONを直接参照。全64ルートHTML/JS調査はコネクタ呼出上限のため未完了（動的・間接参照も未棚卸し）。旧結果ページは上流GAS依存を明示し既存日次・正式・収録状況へ導線を置く。公開監査の通常再取得から旧台帳2ファイルを分離し、利用者の明示ボタンでのみ読取。既存自動集計modeを旧手動modeと同様に許容し、他の検証条件は維持。旧JSON・URLは保存、公開件数・取得時刻・正式PASSは変更しない。既存UI回帰テストとCI対象を拡張。旧公開生成処理自体の停止・代替は別受入。新規原典取得なし。

## 14. P0 旧GAS集計と選手ID台帳集計の公開分離（2026-12-13）
[PR #170](https://github.com/umeume6162-ui/keirin-insight/pull/170) main c371a96、統合前PR CI [49109884395](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49109884395) / [49109884409](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49109884409) 成功。
現行公開workflowは旧V100/品質/ライン監査と選手ID台帳集計を同一batchGet・同一成功判定にしていた。選手ID台帳の記載状態集計は旧台帳の取得失敗に依存させない。既存build_feeds.pyの検証・原子置換を共通化し、--legacy-status-only / --identity-status-only を追加、旧--status-only は互換維持。既存定時公開workflow内で認証準備成功を共通条件とし、旧集計・ID集計を独立実行・各成功時のみ対応する1ファイルをstage。ID台帳はA:Hのみ、認証は読取専用、公式プロフィールの新規取得なし、集計の意味・正式ID条件・旧JSONの公開範囲を変更しない。旧集計の失敗を成功に読み替えない。合成検査では旧ファイルなし/ありでIDのみ更新、不正行拒否、同一集計の日時更新なしを検査する。旧研究結果と研究IDフィード自体の分離・GASトリガー停止・実定時受入は別課題。統合後公開検証は別記録。

## 15. P0 研究用選手ID公開経路の分離（2026-12-13）
[PR #171](https://github.com/umeume6162-ui/keirin-insight/pull/171) main 94e2277、統合前PR CI [49110154149](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49110154149) / [49110154158](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49110154158) 成功。従来build_feeds.pyの研究用ID生成はV96–V99結果読取・検証後に実行され、旧結果失敗で到達不能だった。既存のconstruct_ids/validate_id_baselineを再利用したrefresh_research_idsと独立CLIを設け、定時公開workflowの旧結果・ラインと研究IDを別成功判定・個別stageにする。ID元は既存選手ID照合台帳のみ、正式ID JSONは参照のみ、公式プロフィール新規取得・原本書込・公開対象拡大なし。従来CLI互換を維持し、同一内容の再処理では観測日を進めない。合成検査で旧結果ファイル不要・不正出典拒否・既存ファイル保全を検証。実定時公開受入、旧ライン/結果代替、GAS実トリガー確認は別。P0固定・新規原典取得禁止を維持。

## 16. P0 旧研究ライン公開の結果台帳からの分離（2026-12-13）
[PR #172](https://github.com/umeume6162-ui/keirin-insight/pull/172) main c4e6364、統合前PR CI [49110375057](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49110375057) / [49110375035](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49110375035) 成功。旧研究ラインは AI事前出走スナップ 由来の既存7車限定・未正式フィードであり、V2正式ラインへの昇格はしない。従来V96–V99の検証後に処理されていたため、独立CLI --research-lines-only と個別成功/stageを既存定時公開workflow内に設ける。--results-only は結果2ファイル限定。既存construct_linesの全車・並び・位置・取得日検査、旧ID消失拒否、同一内容再処理で日時不変を保護。合成検査は旧結果ファイル不要、不完全/重複/既存消失拒否、追加候補正常生成。旧ラインの元台帳依存は残る。新規原典取得、原本書込、公開対象拡大、定時枠変更、GAS停止なし。次段階は定時独立経路の実受入と旧結果/旧ラインのV2代替。

## 17. P0 旧公開参照の棚卸しと代替条件（2026-12-13）
[PR #173](https://github.com/umeume6162-ui/keirin-insight/pull/173) main 193e82b、統合前PR CI [49111045995](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49111045995) / [49111045965](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49111045965) 成功。旧研究ライン原本2R14行と既存main JSONの全14行一致、車番重複0、統合時の変更3blob再読一致、既存ラインJSON無変更。定時実行とPages再取得は別受入。
既存check-publication-feeds.ymlのcheckジョブで、git追跡HTML/JS/MJS/CJS（tools/tests/scripts/.githubを除外）の公開JSON名の静的参照先とファイル数を集計する。完全一致境界を合成試験しverified名を旧名と誤認しない。コメント・表示文字列も候補に含むため、動的URL・間接依存・実ブラウザ動作・GASトリガーの証明ではない。既存CIの読み取り専用実行であり新規定時枠・原典取得・原本書込・公開変更なし。
旧結果のbuild_feeds.pyはV96–V99の23列から選手級班、S/B、上り等を含む14列公開行と級別集計を生成する。KI｜日次結果の15列は選手ごとの級班を保持する（§23の原本再検査で訂正）。S/B・上りは持たず、日次ボードのレース単位表示級班を選手級班の代わりにしてはならない。日次行を旧14列へ直接変換・推測補完したり旧行を上書きしたりしない。移行は旧結果履歴を保全したまま、既存日次・正式の区分別利用を増やす。旧互換フィード停止は全参照先・不足項目・同一キー整合・履歴保全・定時/公開受入と実GASトリガー・復旧手順を確認後。新旧の単純合算・正式PASS昇格なし。

## 18. P0 旧直近フォームの明示読取化（2026-12-13）
[PR #174](https://github.com/umeume6162-ui/keirin-insight/pull/174) main 381b5d8、統合前PR CI [49111414617](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49111414617) / [49111414623](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49111414623) 成功。静的参照棚卸し64ファイル：旧結果25、旧選手結果24、旧研究ライン/ID各0、旧収集状況1、ID集計1。動的・間接参照は別検査。旧選手直近フォームは選手個別級班を利用し、日次ボードのレース表示級班で代用できない（原本の選手級班は§23参照）。既存正式選手研究への導線を通常入口として明示し、旧収録の検索・集計は利用者が旧読取ボタンを押した時だけ従来の2JSONを取得する。未読取は0件扱いしない、失敗時は旧集計を表示せず再試行可能、母数合算なし。旧URL/データ・分析方式を維持。既存mobile CIで模擬fetchの初期0回、明示読取、失敗後再試行、既存検索描画を確認する。新規原典取得・原本書込・公開データ変更・GAS停止なし。実ブラウザ・iPhone・Pages受入は別。

## 19. P0 旧選手時系列・級班履歴の明示読取化（2026-12-13）
[PR #175](https://github.com/umeume6162-ui/keirin-insight/pull/175) main 95ce5ac、統合前PR CI [49111633018](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49111633018) / [49111633005](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49111633005) 成功。旧選手時系列と級班移動観測も同じ境界で既存正式選手研究への導線を設け、旧2JSONの初期取得を停止する。従来の検索・時系列・級班別母数は明示読取後に維持し、正式母数と合算しない。未読取と0件を区別し、失敗時は集計を隠して再試行可能。既存CIに両ページを追加し模擬fetchで初期0回・失敗・再試行・検索/級班描画を検証する。旧URL・データ・定時運用・権限は保持し、原典新規取得・原本書込・公開JSON変更・GAS停止なし。統合後CI、Pages、iPhone実機、上流依存は別受入。

## 20. P0 結果候補除外・未選択診断（2026-12-13）
[PR #176](https://github.com/umeume6162-ui/keirin-insight/pull/176) main caddff9、統合前PR CI [49112218758](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49112218758) / [49112218752](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49112218752) 成功。12/12の旧83Rに対する日次52R378行はGoogle原本とGitHub履歴が全行一致（[独立再読記録](https://github.com/umeume6162-ui/keirin-insight/pull/173#issuecomment-7672551442)）。旧のみ31Rのうち日別公開履歴の出走表あり27Rは7/9車・車番連続・発走時刻表示あり、4Rは履歴なし。これは既存公開履歴の構造検査で、当時の取得候補・原典状態・未収録原因の確定ではない。
既存auto_daily_results.pyの候補判定を変更せず、既存結果あり/人数不適合/車番不適合/場・級班不整合を排他的に数え、各20キーまで記録する。既存結果ありは完全結果を保証せず部分結果診断と区別する。候補選択キー、未選択数と20キーまでの例、選択済み未検査キー、P0部分補完除外数を既存実行JSONに追加。既存の発走時刻・原典・書込ガード・定時枠・上限・正式PASS境界は変更しない。ログに個人情報・原文・認証情報を追加しない。合成検査で判定不変、除外理由、1R選択・未選択・部分補完除外を検証。原本/原典取得・新規タスク・公開JSON変更なし。過去実行原因の確定・実定時ログ・GAS停止は別受入。

## 21. P0 旧結果公開の同一内容再公開抑制（2026-12-13）
[PR #177](https://github.com/umeume6162-ui/keirin-insight/pull/177) main 552b379、統合前PR CI [49112834220](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49112834220) / [49112834247](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49112834247) 成功。JRA PR50 main 3c0a658、統合後CI49112633332/job151075722233成功。現行仕様B12同期済み、B11不変、実定時受入は別。旧結果の定時公開 --results-only では既存の全行保全・件数・最新日検査と鮮度診断に合格した後、旧レース結果と旧選手結果の両方が観測日以外完全一致する時だけ両ファイルを変更せず終了する。観測成功はログ RESULT_FEED_PAIR_UNCHANGED に記録し、JSONの日時は最後の内容公開スナップショットを維持。片方の実内容差・スキーマ差・旧日時欠損を無変更扱いしない。従来の手動/fixture経路と定時枠、正式PASS条件、旧上流GASタブ、既存履歴は維持。既存integrated-source-self-testで合成両ファイルの同一性/差異を検査。新規原典取得・原本書込・公開範囲拡大・GAS停止なし。定時実行とPages再取得は別受入。

## 22. P0 旧研究JSONの公開受入範囲（2026-12-13）
[PR #178](https://github.com/umeume6162-ui/keirin-insight/pull/178) main d7bb14c、統合前PR CI [49113014229](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49113014229) / [49113014232](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49113014232) 成功。既存Pages照合の対象は正式4、日次、旧集計2、数量と日別履歴1であり、保全対象の旧研究結果・選手結果・ライン・選手IDの4JSONが対象外だった。既存deployedジョブの同一JSON比較に4ファイルを追加し、push/PRのpathsにも同名を追加。既存毎時45分、手動/明示タグ、権限、再試行・タイムアウトを変更しない。GitHub tokenによるpushが通常のCI起動を保証しないため既存定時照合を保持。旧データを正式PASSとみなさず、配信値の一致のみ検査。増加した検査対象の実行時間と実定時Pages一致は別受入。新規取得・原本書込・GAS停止なし。両競技の直近統合コミットのschedule検索は0件（指定SHA範囲のみ）。

## 23. P0 選手級班互換性の原本検査と訂正（2026-12-13）
[PR #179](https://github.com/umeume6162-ui/keirin-insight/pull/179) main 7740413、統合前PR CI [49113474386](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49113474386) / [49113474370](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49113474370) 成功。12/12のKI｜日次結果 A4650:O5013、A5104:O5117 の378行52Rと固定main d7bb14cの旧rider-results-feed-v1.json（同日598行）をレースキー＋車番で比較し378行全件結合。NFKC/空白除去後、選手級班・期別378/378一致、級班混在34R。氏名376一致/2差、府県342一致/36表記差（神奈川/神奈23、北海道/北海10、和歌山/和歌3）、着順376一致/失格/失2差、決まり手双方非空104行は逃/逃げ18、差/差し40、捲/捲くり30、ク/マーク16、片方または双方空274。旧598行中S/B非空144、上り非空584。表記差を自動的に本人照合・正式PASSとしない。日次原本級班は選手単位であり§17の旧記述を訂正。コードの混在級班保持テストと整合するが全期間の証明ではない。S/B・上りの不足、旧履歴、新旧収録差、予想時点、出典の独立性を維持し、日次を旧結果へ無条件変換しない。
既存audit_v99_race_shape.pyの日次/7日比較に府県・期別・選手級班の原文比較（NFKC/空白除去、各R単位）を追加。車番一致かつ重複なしの共通Rのみ、全車比較可能・不一致・比較不能を別集計。旧ヘッダー不足は比較不能。既存bucket・原本・公開・定時条件は不変。新規原典取得、原本書込、GAS停止なし。定時・Pages実配信・全期間互換性は別受入。

## 24. P0 表記差の独立診断（2026-12-13）
[PR #180](https://github.com/umeume6162-ui/keirin-insight/pull/180) main 93610ff、統合前PR CI [49113827908](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49113827908) / [49113827906](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49113827906) 成功。旧新比較の厳格原文診断・既存reviewBucketsを保持し、車番一致・重複なしの共通Rについて府県・着順・決まり手の行単位の表記等価診断を別追加する。府県・決まり手は既存canonical関数を再利用、着順は既存比較で観測した失/失格のみを監査限定で扱う。原文一致、表記のみ等価、実差、両空欄、片空欄、列なしを区別し、7日集計も同じ区分。氏名・本人・正式PASS・取得/保存ガードは変更しない。S/B・上りは日次原本に未格納、enrich_daily_rider_stats.pyのS/H/Bは事前出走表の直近4か月統計であり、当該レース実績の代用禁止。既存データ・原本・公開・定時枠は変更しない。合成試験で表記差と実差、空欄、厳格差維持を検証。実定時/Pages/全期間受入・GAS停止は別。

## 25. P0 当該レース実績の原文抽出基盤（2026-12-13）
[PR #181](https://github.com/umeume6162-ui/keirin-insight/pull/181) main 3bbfb3c、統合前PR CI [49114085640](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49114085640) / [49114085656](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49114085656) 成功。既存netkeirinおよびChariloto/LotoPlaceの結果HTMLパーサーの合成表に上り、後者にS/B列があることを確認。両パーサーの既存全車・本人・開催/R/級班検査を維持し、明示include_result_metrics=True時のみresultMetricsRawを各結果行へ追加。正確な見出し「上り」「S/B」の単一列から原文を抽出し、列なし・曖昧・セルなしはNone、観測された空欄は空文字のまま保持。タイム単位・S/Bの意味・ゼロ値を推測せず、既存正規化・原本書込・正式PASS・定時取得・公開の経路では使用しない。既存合成表で全車、非空/空欄/欠損/重複見出し、既定出力不変を検証。Kドリームスは別の見出し・実原文証拠が必要なため今回変更なし。実媒体の列構造、原典照合、格納先の受入は未完了。新規原典取得・原本書込・公開JSON変更・GAS停止なし。

## 26. P0 実績値の列対応検査と格納境界（2026-12-13）
[PR #182](https://github.com/umeume6162-ui/keirin-insight/pull/182) main e3323e9、統合前PR CI [49114383374](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49114383374) / [49114383371](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49114383371) 成功。Google正本の見出しを再読：KI｜日次結果15列（S/B・上りなし）、KI｜レース結果手動照合21列（元台帳結果JSON・公式結果JSON・照合項目・不一致欠損・独立承認あり）、KI｜公式照合証拠19列（主に本人ID証拠）、V99選手結果蓄積23見出し（上り・S/Bあり）。JRA現行仕様B11:B12実読、P0とPR50記録を保持。格納候補は既存結果証拠JSONと日次結果の互換拡張を比較し、前者を既存担当範囲内の原典証拠候補とするが、実際の書込・列追加・保存先決定はまだ行わない。正式PASS/日次未正式の混在、ID台帳の流用、新規重複台帳は禁止。
オプション実績抽出では見出しの一意性だけでなく表全体に結合セルがないこと、対象行と見出しのセル数一致も要求し、不明な列対応はNoneとして保留。既存の着順・本人・級班の検査、既定出力は変更しない。結合セル・過剰セルの合成反例を両パーサーで検証する。実際のHTML構造・指標意味・照合・保存再読は別受入。原典取得、原本書込、公開変更、GAS停止なし。

## 27. P0 実績値の証拠プレビュー（2026-12-13）
[PR #183](https://github.com/umeume6162-ui/keirin-insight/pull/183) main 2d3cdff、統合前PR CI [49116022816](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116022816) / [49116022801](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116022801) 成功。JRA PR52作業記録7673193174にてKI｜レース結果手動照合の先頭5証拠を確認、3件21車の公式結果JSONにS/B・上りキーなし、2件は公式結果JSON空欄。全台帳の証明ではない。V4の任意補助値規定を維持。既存compare_race_results.pyに明示 --include-result-metrics のオフライン証拠プレビューを追加する。既存2観測比較の全車・開催・本人・異ドメイン検査を先に行い、車番ごとに出典別の生文字列を保持する。原文一致・差・両空欄・片空欄・未観測を別集計し、単位換算・値の選択・空欄のゼロ化はしない。不正型・不完全な実績オブジェクトは拒否。既存比較結果はそのまま残し、追加証拠はPREVIEW_ONLY_NOT_APPROVED、formalPass=false、saveAuthorized=false。既定出力不変、独立性/取得時点の証明や原本書込許可ではない。実績値の相違は独立して確認し、正式PASSへ自動反映しない。現行21列の証拠JSONへの接続・実原典・再読受入は未完了。新規取得・台帳新設・書込・公開・定時変更・GAS停止なし。

## 28. P0 実績値の候補取得接続（2026-12-13）
[PR #184](https://github.com/umeume6162-ui/keirin-insight/pull/184) main 1992780、統合前PR CI [49116235346](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116235346) / [49116235295](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116235295) 成功。Gmail新規失敗通知0（検索対象29、サポート除外）。既存collect_historical_pair.pyの単一R候補CLIに明示 --include-result-metrics を追加し、既存netkeirin/Chariloto/LotoPlaceのオプション抽出とcompare_result_metricsを連結する。既定出力・媒体選択・URL検査・取得回数・一時ファイル置換を維持し、日次collect_auto/正式保存/定時処理に接続しない。合成モックで既定と明示経路の呼出回数・全車比較・保存不可を検査。補助値の証拠収集用であり、2社一致を正式PASSの必須条件に復活させない。実取得・取得時点証明・既存証拠JSON保存再読は未完了。新規取得・原本書込・公開変更・GAS停止なし。

## 29. P0 実績値候補の取得証拠（2026-12-13）
[PR #185](https://github.com/umeume6162-ui/keirin-insight/pull/185) main e1618da、統合前PR CI [49116468847](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116468847) / [49116468846](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116468846) 成功。既存単一R候補の明示 --include-result-metrics に限り、媒体別観測に要求URL・取得開始/完了JST・取得関数が返した復号済みHTML文字列をUTF-8化したSHA256を付加する。取得完了時刻はHTML取得関数終了のローカル観測であり、発走前時点・公式掲載時刻・リダイレクト先・生HTTPバイトの証明ではない。rawHtmlPersisted=false、publicationTimeVerified=falseを明示。原HTML永久保存は行わないためハッシュ単体では独立再検証できない。通常候補・日次経路・取得回数を維持。合成モックで出典URL対応、JST時刻順、ハッシュ、JSON再構成、既定出力不変を検査。正式保存・照合承認・既存証拠台帳の接続・実原典受入は別途必要。Gmail新規失敗0（検索対象29、サポート除外）、JRA現行仕様PR52再読・有効許可行なし。新規原典取得・原本書込・公開変更・GAS停止なし。

## 30. P0 既存V99照合への実績候補接続（2026-12-13）
[PR #186](https://github.com/umeume6162-ui/keirin-insight/pull/186) main 601a497、統合前PR CI [49116750089](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116750089) / [49116750149](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49116750149) 成功。既存classify_historical_candidates.pyは従来compareの完全一致を要求するため追加実績値付き候補を拒否していた。追加証拠付きの場合のみ既存compare_result_metricsで全項目を再計算し完全一致を要求、証拠欠落・改変・保存許可の偽装を拒否する。既存V99本人・着順等の分類結果を保持し、追加補助値の媒体別比較は別項目、ledgerMetricsVerified=false、saveAuthorized=falseのままとする。V99の補助値そのものの照合、取得証拠の独立再検証、原本書込は未受入。旧候補の出力不変。合成反例追加。既存手動照合A1:U6再読（5証拠のうち3件JSONあり、2件なし）。現行手動workflowは追加実績値指定未接続、実行開始コネクタなし。新規取得・原本書込・公開・定時変更・GAS停止なし。Gmail新規失敗0（29通、サポート除外）。

## 31. P0 実績値の最小単位・実媒体受入経路（2026-12-13）
[PR #187](https://github.com/umeume6162-ui/keirin-insight/pull/187) main 8ee39f5、統合前PR CI [49117078826](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49117078826) / [49117078749](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49117078749) 成功。既存update-daily-board.ymlの手動実行に明示 historical_metric_acceptance を追加し、通常updateジョブを完全に除外する専用読取ジョブへ分離する。所有者main、過去日、厳密な単一R、明示2媒体URL、他取得・保存・再試行モードなしを取得前に検査する。GitHub contents:read、Sheets秘密なし、checkout資格情報を保持しない。既存collect_historical_pair.pyを利用、7日間の候補artifactのみ。新規workflow・定時枠・正式PASS基準・原本書込・公開は変更しない。既存原文構造の合成試験では実媒体の列構造・観測証拠を証明できないため、必要最小限の受入として1過去Rのみ許容する。候補対象は既存compare_race_results.pyの公開実例 2026-09-10|27|2（京王閣A3、7車）と既存のnetkeirin/LotoPlace両URL。取得前に目的・対象・受入条件を記録、7車本人・着順、S/B/上りの観測/未観測、媒体別取得証拠、候補artifact再読、追加書込0を確認する。対象外Rの追加取得はしない。アクセス拒否・欠損・不一致は保留し、正式保存やGAS停止の許可にしない。手動実行コネクタなしのためこの回は開発・合成検査のみ、実媒体受入は未実施。JRA現行仕様B11:B12再読、許可行なし、Gmail新規失敗0（29通、サポート除外）。

## 32. P0 実媒体受入の対象固定と候補再読（2026-12-13）
[PR #188](https://github.com/umeume6162-ui/keirin-insight/pull/188) main ccbd406、統合前PR CI [49117403394](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49117403394) / [49117403330](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49117403330) 成功。実媒体専用ジョブはCIではskip。所有者mainの手動受入で§31の京王閣2026-09-10 2R A3 7車、明示した2URLに全入力を固定し、対象差異を取得前に拒否する。候補JSONを再読し、既存比較の完全再計算、レースキー、全車数、取得証拠形式とJST時刻順、保存不可を検査。原文差・主要照合差・補助値が両媒体で非空観測なしの場合はMETRIC_CANDIDATE_HOLD、その他は候補再読OKとして記録し、正式PASS・独立承認・書込許可は付与しない。原HTMLを保存しないのでハッシュ自体の独立照合は未実施。HOLD候補も証拠として既存7日artifactを保持する。現時点で手動実行開始機能なし、実媒体・artifactダウンロード・原本保存再読は未実施。既存の所有者手動実行経路を優先し、新規起動経路は追加しない。Gmail新規失敗0（29通、サポート除外）、JRA現行仕様B11:B12再読、許可行なし、PR52 mainに紐づく定時run未確認。新規取得・原本書込・定時変更・公開変更・GAS停止なし。

## 33. P0 V2サイト実装・日次／正式結果の分離受入（2026-12-14）
§8の既存サイト再利用・両競技の同一レース詳細を継続。新規サイトや原本コピーなし。以下はコード統合、CI、公開処理と公開後ファイル照合を分離した実績であり、設計全体の完成を意味しない。
- [PR #197](https://github.com/umeume6162-ui/keirin-insight/pull/197) main 74fde648f58f、[ブラウザCI 49171416986](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49171416986) 23件合格、[Pages 49171535806](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49171535806) 成功。両ホームに概要・出走表／分析・予想／確定結果／事後検証の4パネル、同一レース保持、直接URLと再読、競技切替時の外国競技キー除去を実装。既存ページを保持し、保存済み予想と個人検証は同一Rの既存導線を再利用。JRA個別結果は未接続と表示。
- [PR #198](https://github.com/umeume6162-ui/keirin-insight/pull/198) main 9487a0efaae4、[ブラウザCI 49171700570](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49171700570) 24件合格、PR197公開7ファイル一致、[Pages 49171800517](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49171800517) 成功。日次結果は7/9車構成・車番・氏名/府県/期別・着順原文・出典/観測時刻の表示条件を検査し、不一致は表示保留。正式照合とは別。車番・氏名列固定、内部横スクロール。
- [PR #199](https://github.com/umeume6162-ui/keirin-insight/pull/199) main 1db958bbbb17、[ブラウザCI 49172197038](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172197038) 25件合格、PR198公開7ファイル一致、[統合後品質 49172294689](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172294689)・[整合性 49172294559](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172294559)・[Pages 49172293406](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172293406) 成功。既存KIVerified v13.8の4配信一括検査、同一R選択・本人・並び条件を共有関数化し、旧結果詳細と新タブで共用。日次と正式を独立表示し、未収録/通信障害/別Rの遅延応答を拒否。既存静的検査を共有関数の検査へ追従。PR199新規公開ファイルの再取得一致・実iPhone Safari・全レースの実画面受入は未確認。375/390px Chromiumは実機の代用ではない。
- JRA [PR #56](https://github.com/umeume6162-ui/jra-insight/pull/56) main 9c50c3bd22c8、[PR CI 49172493739](https://github.com/umeume6162-ui/jra-insight/actions/runs/49172493739)・[統合後CI 49172590523](https://github.com/umeume6162-ui/jra-insight/actions/runs/49172590523) 合格。現行仕様B12同期・再読済み。既存正式保存済み1Rに対するオフライン公開候補投影と全行再処理比較、馬ID/馬番/着順/取消除外補正/出典・取得日・許可列を検査。HOLD_PUBLICATION_REVIEW、formalPass=false、publicationAuthorized=false、writes=0固定。実原本接続・利用条件・機密混入受入・公開JSON・サイト接続は未完了。JRA値を競輪値から推定しない。総合分析・自動検証・学習連携も未完成。

## 34. P0 独立数量の履歴保全・実定時受入の境界（2026-12-14）
[PR #200](https://github.com/umeume6162-ui/keirin-insight/pull/200) main fc2f33ab96d5、PR CI [49172869961](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172869961) / [49172869931](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172869931)、統合後CI [49172982639](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172982639) / [49172982625](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172982625)、[Pages 49172980849](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49172980849) 成功。§12の独立数量プレビューで日次出走表・結果の本人情報結合率を日付・同日観測連番付き履歴へ追記し、同一観測は追加しない。旧未日付値は遡及補完しない。ライン欠損数は原本集計の分母－分子と一致させる。既存V99公開基準・履歴・集計単位を保持。合成検査・保存後再読合格。接続プレビューjobは通常CIでskip、数量JSON変更・自動公開・原本書込・GAS停止なし。
直近の競輪定時日次処理は [49132800191](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49132800191) （12/14 01:14 JST開始、main 1e4693e、成功）。JRA定時処理は [49104965422](https://github.com/umeume6162-ui/jra-insight/actions/runs/49104965422) （12/13 20:39 JST run開始、main c01d617、成功）。いずれも今回改修前のSHAで、改修後の定時保存・再読・公開受入とはみなさない。JRAのrun開始はrunner/Python起動や書込実績を意味しない。現行仕様B11の書込枠19:17〜19:29 JSTと有効許可行の条件を維持。旧GASの実トリガー・復旧確認、旧結果/ライン代替、両競技の定時実運用、独立数量の公開条件は未完了。既存の手動実行経路を使用し、新規タスクや空コミットによる起動回避を行わない。P0両目標達成までは必要以外の取得を制限する。

## 35. P0 定時日次保存・公開画面の実受入（2026-12-14）
競輪 [49264907918](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49264907918) job151567999963、19:26 JST run開始、head 72c678c59047。P0 migrationAcceptance=true、対象127R、発走時刻条件到達103R、選択1R、未選択102R、未到達24R、partialExistingCount=0、writeUnconfirmedCount=0、savedCount=1。対象 2026-12-14|31|2（松戸2R）7車、netkeirinとChariloto OBSERVED、SOURCE_POOL_MATCH、SAVED_UNVERIFIED_RESULTS、v2SaveVerification=VERIFIED_SAVED、formalPass=false。実定時の単一新規日次保存・再読を受入。出走表7車・結果7車、日別履歴と日次ボードの全結果項目は車番順に比較し一致（日次ボードだけのdailyIntake=trueを除外）。Git main d68684eb232dの公開処理 [49265749985](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49265749985) 成功。PR203統合後の再読では履歴blob 1e945d2fffa9644a6aecd20af4133130347b56ec、ボードblob baf36bfb588fe8274bf780b7b0ad87cd5b4e72d9。最新の松戸2R JSONの公開先直接再取得一致はまだ未確認。正式履歴PASS、新規正式ID、全件定時受入、旧GAS停止と同義ではない。
先行 [49215292156](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49215292156) 13:52 JST開始、広島12/13 5R車番5氏名不一致でsavedCount=0。PR202（main 257c5c14ad12）で立川12/13 3Rの既存証拠に基づく限定氏名対応を実装、PR CI49205998683・main CI49206211939合格、当該立川Rの実再処理成功は未確認。広島の氏名差は別途証拠確認までHOLD。JRA PR57 main 997d6bc69643、PR CI49206353923/main CI49206504590、合成19拒否ケース・現行仕様B12同期済み。個別結果再配信の明示許諾未確認、HOLD_PUBLICATION_REVIEW維持。12/14 20:04 JST時点のJRA定時run一覧の最新は12/13 49104965422で、本日分の起動・実定時保存は未確認。許可枠や有効許可行を変更しない。
[PR #203](https://github.com/umeume6162-ui/keirin-insight/pull/203) main 005e5d1c7d6d、[CI 49206771975](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49206771975) job151376875263でPR base 257c5c14ad12の公開10ファイル完全一致（verified-race-selection.js、race-result-detail.html、verified-publication-guard-v138.jsを追加）、job151376874915で25ブラウザテスト合格。統合前の実公開ファイル検査と合成ブラウザ受入を区別。iPhone実機、最新日次JSONの公開先再取得、独立数量の実接続・公開、両競技定時の継続運用、旧GAS実トリガー・復旧確認は未完了。新規原典取得・原本書込・定時設定・GAS停止はこの記録作業では行わない。

## 36. P0 独立数量実原本監査と手動起動経路（2026-12-14）
[PR #200実原本監査](https://github.com/umeume6162-ui/keirin-insight/pull/200#issuecomment-7697470627)：Googleコネクタで旧GAS台帳を参照せず競輪日次2台帳・JRA4台帳とmain正式4フィードを再集計。競輪日次出走表1265R/8955行、結果725R/5123行、本人結合5123/5123。正式355R/2487行、ライン307R、ID432人。JRA277R/3837行、馬マスター727、血統3項目726、取消除外補正277/277。旧V99は未読取、差分は旧公開値との比較で日次新規数ではない。複数読取は非原子的でActions実接続を代替しない。
[PR #207](https://github.com/umeume6162-ui/keirin-insight/pull/207) main 1dea25007665、[PR CI 49277676342](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49277676342) job151612010528合格。既存check-publication-feeds.ymlに所有者main限定手動 `independent_volume=true` を追加、他モードとの混在拒否、個別job条件で隔離。既存明示タグ・定時・読み取り専用・履歴保全を維持。統合後CI49277929285合格、PR208 main 4d25363452c8でV4同期済み。サービスアカウント実接続・独立候補生成は後続§37の明示タグ経路で受入済み。手動dispatch経路自体と数量公開は未受入。CI静的参照集計では旧結果25ファイル、旧選手結果24ファイル、旧ライン/旧ID各0ファイル（間接参照・外部利用・実トリガーを証明しない）。旧処理停止・原本書込・公開JSON変更・新規定時枠なし。JRA PR58の統合と現行仕様B12同期は[作業記録](https://github.com/umeume6162-ui/jra-insight/pull/58#issuecomment-7697417912)参照、実定時保存は未受入。

## 37. P0 独立数量の実接続受入・残存公開条件（2026-12-14）
[PR #210](https://github.com/umeume6162-ui/keirin-insight/pull/210) main 5754694965cf、CI49279751752/49279926590、記録済み実測集計fixtureによる全候補生成・履歴保全・同日再処理一致。 [PR #211](https://github.com/umeume6162-ui/keirin-insight/pull/211) main 55e1593bc0f7、CI49281600658合格、Actions集計表示の競輪日次R/行・競馬R/行分離、合成サマリー再処理検査。既存所有者main明示タグ [preview-v2-volume-independent] で実接続を起動。[run49281810105](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49281810105) の check job151626295336 と independent-volume-preview job151626294856 が成功。2026-12-14 21:03:50 JSTの実ログで dailyCandidateValidated=true、structuralPreflightPassed=true、legacyRead=false、publishable=false、旧V99公開20244行保持・RETAINED_NOT_READ、Git無変更検査成功。
実測は日次出走表1265R/8955行、結果725R/5123行、両台帳重複・無効0、ライン記載3924/8955、本人結合5123/5123。正式355R/2487行、ライン307R、ID432人、結果ライン279/355、ID行695/2487・本人334/1525。JRA277R/3837行、馬727・血統3項目726・コース60、単純頭数266/277、取消除外補正277/277（11件）。馬ID1422/3837、マスター結合672/3837、直接血統78/3837。馬マスター検証状態の既存分類は公式記載44、Work記載61、明示先頭保留0、その他不明622、独立原典照合数null。記載率と独立照合率を混同しない。詳細は[実接続受入記録7698146438](https://github.com/umeume6162-ui/keirin-insight/pull/211#issuecomment-7698146438)。
公開受入：競輪V4・JRA現行仕様の数量条件は同期済み、23:30日報指示を再読。12/13日報run f8220ef7-43c4-832b-a6ef-57651e87c8b9 は履歴completedだが非対話環境の管理Page保存失敗・再読未保存。12/14 23:30枠は本記録作成時点で未到来。通常チャットの管理Page保存成功を日報自動保存成功に代用しない。現行の公開許可は追加所有者承認不要だが、日報初回成功、担当間受入、保存前検査と実行範囲同期、公開後再取得・復旧条件を満たすまでは既存公開JSON保持。既存サービス側承認を回避せず、原本書込・公開・GAS停止・定時変更なし。
関連：[PR209旧フィード比較](https://github.com/umeume6162-ui/keirin-insight/pull/209#issuecomment-7697786338) は旧ID102人未移行、4人手動受付PENDING、旧ライン14車並び一致/本人欠損7。旧処理停止の根拠にしない。[JRA PR59](https://github.com/umeume6162-ui/jra-insight/pull/59) main cc81eb0407a9、PR CI49280648483、明示過去1R保存・再読15行、再処理追加0、定時書込未受入。旧GAS実トリガーと復旧・実定時保存は両競技の全体移行完了条件として残る。

## 38. P0 数量候補競合検査と旧結果の実比較・停止条件（2026-12-14）
- **数量公開の競合・復旧試験（PR #221、2026-12-15 JST確認）**：main `6adcf9fe9da8`、統合後CI [49399518904](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49399518904)・[49399518936](https://github.com/umeume6162-ui/keirin-insight/actions/runs/49399518936) 合格、job152045182044実ログ `P0_QUANTITY_GIT_REHEARSAL_OK`。一時bare remoteと2 cloneで通常pushの競合拒否、復元を新コミットとして実施、古い復元の拒否、対象JSON以外・履歴保全を確認。本番遠隔・公開・復旧の受入ではない。12/14 23:30日報run `b2276590-d520-8331-8afa-82bbcf6a9cde` は履歴completedだが結果本文で両管理Pageの保存が非対話承認要求により失敗、失敗後再読も未保存。日報初回成功・担当間受入・本番公開条件は未達。既存権限・定時・GAS停止条件を維持。

数量候補：[PR213](https://github.com/umeume6162-ui/keirin-insight/pull/213) main 0f64d4838c7d、CI49283505191/49284097967合格、最新確認日と10項目の観測日を同期し旧asOf・V99・既存履歴を保全。[PR214](https://github.com/umeume6162-ui/keirin-insight/pull/214) main 48780fcb249a、CI49284281259/49284551936合格、集計開始時と候補生成後の基準byte一致、厳密JSON直列化、SHA256、同時更新拒否、一時fixtureのbyte復元を検証。遠隔CAS・本番排他・公開後再取得・実復旧ではない。数量公開JSON b1deaff633c20維持、日報初回成功等の§37条件を解除しない。
旧結果：[PR215](https://github.com/umeume6162-ui/keirin-insight/pull/215) main 0512311fda7d、CI49285550640/49285836728合格。旧5411R/38502行、正式355R/2487行、全正式キー・車番集合が共通、旧のみ5056R/36015行。共通Rは原文差異133R・未記載222R、行は8項目全記載一致78・差異なし未記載2160・原文差異249。氏名・期別・級班は2487一致。府県差異124、着順15、決まり手90、SB29、上り2。正式側の空欄はSB371・上り1467（双方空欄とは別）。[PR216](https://github.com/umeume6162-ui/keirin-insight/pull/216) main 300b7071dcdb、PR CI49286030658/job151640812931実ログ：府県差異124のうち既存id_key一致109・要確認15、着順差異15はすべて双方非数字、数字対数字・数字対非数字0。原文差異の集計を維持し、別表記の意味・公式正誤は未判定。公式再取得・正式昇格・フィード置換は実施しない。既存ID未移行102人、旧ラインの本人情報欠損7車と合わせ、旧互換フィードの停止条件は未達。原本・唯一の履歴を保持し、旧のみの履歴を非正式・出典付きで参照可能にする代替経路、同一キーの差異管理、読み手の切替・定時/公開受入、復旧手順を確認後に停止する。既存GAS実トリガーの一覧取得・操作機能は現チャット接続で未確認。停止を実施したとは扱わない。
JRA：[PR60](https://github.com/umeume6162-ui/jra-insight/pull/60) main e7b5b2d60006、PR CI49285042978、現行仕様B12再読一致。定時run49282719897/job151629414567は19:17予定に対し同日runner観測21:08:46（6706秒差）、Python開始まで約8.07秒、開始から条件判定1436ms。仕様・見出し確認成功、全台帳・原典取得未実施、許可行無効、writes=0。時間外停止の実環境受入であり、時間内定時書込・PR58第2台帳境界分岐の実動作・起動遅延解消は未受入。既存時刻・書込許可・5タスクは維持。新規原典取得、収集原本・公開JSON・GAS変更なし。

## 39. P0 旧履歴閲覧・実Pages受入と監視範囲同期（2026-12-14）
[PR218](https://github.com/umeume6162-ui/keirin-insight/pull/218) main c4feb880e192、PR CI49287925443/49287925446、main CI49288269291/49288269360合格。data-feed.htmlの旧値残存・検索再表示を防止し、HTTP失敗・件数不一致・再試行・級別キー順非依存を合成検査。旧公開JSONを変更しない。[PR219](https://github.com/umeume6162-ui/keirin-insight/pull/219) main c0781bb43df6、PR CI49288805792、main CI49289067473合格。既存[verify-pages]経路のdeployed job151651409674、21:44:17〜20 JSTに正式4・日次1・集計2・数量1・旧公開4・日付別2026-12-11の13JSON構造値一致、data-feed.html byte一致、計14/14。公開HTML blob d32e268b7cf1、監視workflow dd5f0551f03e。既存毎時45分・手動・タグ付きmain経路を維持、V4の監視範囲と実行中の公開CLIを現行コードに同期。旧履歴の実配信確認は成功、iPhone操作・上流GAS停止・代替定時運用・復旧・数量自動公開は別の未受入。原本・公開JSON・GAS・既存5タスク変更なし。JRA定時保存および日報初回成功の条件維持。

- 2026-12-15 JST 定時結果の実ログ再検査：run49315472670/job151744194428（12/14 23:58頃開始、奈良7R）、run49339136254/job151829161209（12/15 01:46頃開始、松戸8R）でそれぞれ全7車・savedCount=1・v2SaveVerification=VERIFIED_SAVED・writeUnconfirmedCount=0・DAILY_FEED_PUBLISHED（非強制push）。mainの2026-12-14履歴で両R各7結果行を確認。日次未正式結果であり正式PASSではない。後続定時Pages run49400381034/job152048264414は14/14一致（12/15 06:44 JST）だが履歴対象は12/12。PR223 main 296be08d1f0fで直近履歴監視を追加、実Pages run49407500088/job152073530641で12/14履歴を含む15/15一致（07:20:51〜52 JST）、統合後CI49407500088/49407500119成功。対象2Rの取得・保存・再読・公開の最小受入を確認。全枠の定時遵守、継続運用、正式PASS、旧GAS停止は未受入。JRAの定時保存条件変更なし。
- P0制限に従い、既存5定時枠の結果取得段階だけをNOT_RUN・writes=0と明記して受入済み経路の追加取得を省略する変更。事前出走表、既存原本からの日次再構築・履歴保全、明示手動・タグ、CLI安全検査は保持。追加取得は明示した移行受入上必要な最小単位に限定し、通常収集再開はP0両目標達成後。CIでは実際の定時分岐をPython呼出拒否stubで検査。本番の改修後定時実行は別受入。GAS・許可・定時時刻・正式原本・公開データを今回変更しない。

- P0旧公開の接続境界：既存update-public-feeds.ymlの5独立処理と6許可JSONを再確認。旧結果はV96/V97/V98/V99、旧集計はV100・品質/ライン監査、旧ラインはAI事前出走スナップ、IDは選手ID照合台帳に依存。既存定時枠と旧データを保全し、手動起動もmainのみに限定するガードとCI構造検査を追加。開発ブランチでの接続・公開を防ぐ。旧GAS実トリガーの一覧/操作は現在の接続およびプラグイン検索で確認できず、停止・切替は未受入。PR224 main 837886172e5bの統合後CI49408463625/49408463453合格、修正後の実定時運転は未確認。新規原典取得・正式原本書込・公開JSON変更・GAS停止なし。

- 2026-12-15 GAS監視移行の読取証拠：所有者画面の4トリガー・12/8〜14の28回完了表示を[PR225作業記録](https://github.com/umeume6162-ui/keirin-insight/pull/225#issuecomment-7716143120)に保存済み。PR225 main bdc4daced4dcの統合後CI49409778278/49409778349成功。V100 A1:L1000、品質G1:H7、ラインA5:B7を実再読し、既存collection-status-snapshot-v1.json（blob 15fe4ce064c8、snapshotDate 12/14）の3区分16項目に全一致。557開催キー一意、通常5411R/38502行、中止1、独立照合未実施557、最終開催日12/13。V99品質5347R=4407暫定+332着順要確認+608人数要確認、ライン12/12記載あり。集計値一致であり原典照合・監視関数等価・鮮度保証ではない。旧集計処理の必須ラベル重複/値欠落を拒否する改修と合成試験を追加。関数monitorKeirinInsightDaily本体・実行詳細・通知先/書込先・復旧設定は未確認、Gmail検索では該当監視通知なし（通知なしの証明ではない）。4トリガー維持。JRA現行仕様再読、定時許可・時間枠不変。原本・公開JSON・GAS・自動タスク変更なし。

- 2026-12-15 P0発走前観測診断：定時run49419300978の12/15分76R/532行（既存一致）、広島・玉野・静岡の開催日/場候補なし、立川1〜3R検証保留、12/16分11場候補なし。書込成否不明0、coverageComplete=false。PR226 main 4ddfec1988ccと統合後CI49454658136/49454658211成功、[作業記録](https://github.com/umeume6162-ui/keirin-insight/pull/226#issuecomment-7722250149)。既存東スポ解析・探索・定時サマリーに有限診断コードを追加し、日付見出し・場/R見出し・R番号・本人必須項目・全車表の未証明を区別。原因を推測で確定せず、既存取得回数・7/9車・時点証明・保留・書込条件を維持。合成試験で従来の保留と診断伝播を確認する。実原典での原因判定は次の既存定時実行の証拠待ち。GAS4件維持、JRA現行仕様再読、原本/公開JSON/定時設定変更なし。

- 2026-12-15 所有者明示：GAS非依存化に必要なGoogle正式原本の配列・構成変更可。P0・原本保全・依存/復旧検査・許可条件は維持。実メタデータで競輪/競馬のタブ一覧確認、競輪INSIGHT｜ホームA5:D5が旧V96〜V99・V100・中止台帳を参照、品質H2:H5とラインB5:B7は標準関数（元監査行生成は未確認）、旧公開Pythonの参照範囲と日次2台帳A1:O/独立数量を再確認。既存KI｜タブ棚卸D2,D12,D16,D24:D29,D81:D82の11セルを旧セル一致条件付きで更新、A1:H82再読で対象11セル一致・他変更0・削除許可いいえ維持。JRA収録チェックA3は標準ARRAYFORMULA/LET等で固定列参照、全レース台帳26列・全出走馬成績27列のヘッダー確認、不要な式置換はしない。JRA現行仕様B12に所有者明示を同期・再読一致、B11・書式不変。GAS関数本体・全シート依存・復旧未確認、4トリガー維持。今回の実変更は管理/仕様セルのみ、収集行・構造・数式・公開JSON・定時許可を変更しない。

- 2026-12-15 P0旧結果移行の実サンプル検証：V96/V97/V98/V99先頭100/100/98/100行、日次結果先頭100行（計498行、全件監査ではない）。旧レース級はA/S/L、旧選手級班はA1/A2/A3/S1/S2/L1等、日次級班は事前台帳の級班を継承するため旧どちらの列からも無条件変換しない。旧取得日時398行は秒あり・タイムゾーン表記なし、日次100行は分単位JST明示。JSTを推定付与しない。旧23列を元タブ・元行・原値とともに保持するメモリ内プレビューを既存build_feeds.pyに追加、同名10項目は候補のみ、級班・例外・URL・JST取得日時4項目は保留、日次15列にない9項目を消さない。レースキー/車番の形式・実日付・重複を検査、HOLD_LEGACY_MAPPING_REVIEW、formalPass=false、writes=0。旧結果から発走前データ生成なし。合成テストを既存integrated-source-self-testへ追加、実行経路・公開・シート構造・GASは変更しない。旧全件のキー/値/型と復旧・依存検査は未達。JRA現行仕様再読、定時許可なし、確認対象mainで定時run未検出。

- 2026-12-15 P0旧台帳全件移行前検査：PR229統合 b612ef6b0684、CI両段階合格、[部分検査記録](https://github.com/umeume6162-ui/keirin-insight/pull/229#issuecomment-7732920052)2468行/343R、一意キー2468、JST明示未証明2468。チャットの全件分割読取は呼出上限で未完了。既存build_feeds.pyの読み取り専用Sheets batchGetを利用し、4旧台帳のA1:W表示値を一括取得、返却タブ/範囲・ヘッダー・重複・実日付・キー検査後、件数/旧固有項目充足/時刻表記のみ出力する独立CLIを追加。既存check-publication-feeds.ymlに所有者actor・main・明示pushタグ限定の読取専用ジョブ（[audit-legacy-migration]、他の実行タグとの混在拒否）を追加。通常PR/定時から実接続しない。秘密・個人行・キー・URL・例外本文を出力せず、原本/公開ファイル/発走前/正式PASS変更なし。表示値の検査であり、生セル型/数式や同一時点スナップショット/復元/移行許可ではない。実接続検査はCI合格・統合後の明示実行で確認する。JRA定時許可なし、GAS4件維持。

- 2026-12-15 P0生セル保全検査：PR230 main cb576f7de1e7の実接続job152488149393で旧4台帳表示値38927行/5472R・一意キー38927・JST明示未証明38927を確認（[作業記録](https://github.com/umeume6162-ui/keirin-insight/pull/230#issuecomment-7733274835)）。各旧台帳A1:Z3の生セルサンプルでは文字列型・TEXT書式・空欄を確認、X〜Zの入力値なし（サンプル範囲のみ）。既存所有者main明示タグの監査経路を拡張し、旧4台帳の全グリッド26列を4000行単位で読取専用取得、元入力型・数式・有効値・表示値・数値書式を取得し、先行A:W表示値との全行一致、全グリッド範囲、前後のタブID・寸法、メモリ内JSON往復を検査。X〜Zの入力/有効値、型別、数式、エラーを集計し、選択メタデータのハッシュのみ記録。個別原値・数式本文・認証情報をログ出力しない。合成試験で型・数式・余剰列・欠損・差異を検査。永続バックアップ・実復元・全書式/注記・トランザクション・原典照合・移行許可ではない。監査に合格してもHOLD_LEGACY_MAPPING_REVIEW、formalPass=false、writes=0、publication=falseを維持。GAS4件維持、JRA定時許可なし。実原本書込・台帳再構成・定時変更なし。

- 2026-12-15 P0収集管理の独立観測：既存build_feeds.pyの検証済み日次2台帳キーを再利用し、V100や外部開催予定なしで観測開催数（開催日/場コード）、出走表・結果・共通・和集合R/行を計数。全観測Rを出走表のみ、結果のみ、共通車番差異、7/9車連番形状要確認、全3本人項目が記載された組の不一致、本人項目未証明、共通7/9車形状・本人3項目原文整合の7排他的区分へ分類する。空データ・日付別開催粒度も検査。旧V100の通常結果/中止/収集完了とは別の観測であり、予定R・中止・収集完了はnull、正式PASS=false・writes=0・publication=false。出走表のみは未取得断定不可、共通一致は公式照合/事前時点証明ではない。既存独立数量プレビュー内の集計ログのみ、公開JSON・本番書込・定時枠・取得元・GAS変更なし。旧監視関数の通知/副作用・開催予定照合の代替は未受入。バックアップ・別ファイル復元・統合設計更新は[既存作業記録](https://github.com/umeume6162-ui/keirin-insight/pull/231#issuecomment-7733713816)参照。JRA現行仕様再読、定時許可なし、main446eef7fbfcd定時run未検出。

- 2026-12-15 P0開催予定の独立観測境界：PR232 main fd0e1f685bb5、実接続job152503386024で旧V100未読取の142開催・1329R/9403出走行・727R/5137結果行、共通727R整合、出走表のみ602Rを確認（[受入記録](https://github.com/umeume6162-ui/keirin-insight/pull/232#issuecomment-7733889615)）。既存auto_daily_tospo_intake.pyの同一取得内で、日付選択済みナビゲーション番号（検証済み出走表と失敗Rの和集合）、検証済み/未検証番号、観測最大番号までの間隔を別集計。失敗ページ個別の開催日・場・Rは未証明の場合あり。混在日付のindex候補場数と対象日ナビゲーション観測場数を区別し、未調査・日付不一致を開催なしとしない。予定R・中止・全予定充足はnull、formalPass=false。番号間隔は欠損/中止の証明ではない。既存定時報告JSONの追加項目のみで、新規原典取得・書込/公開スキーマ・取得条件・GAS・定時枠を変更しない。合成試験で全取得・間隔・重複・異常R・全失敗・書込成否不明停止時の未観測区分を確認する。正式な開催予定/中止の独立証拠と監視通知の代替は未受入。JRA現行仕様再読、定時許可なし、確認対象main定時run未検出。

- 2026-12-15 所有者P0更新に基づく定時結果取得再開：旧PR224の定時結果取得NOT_RUN制御を解除し、既存5定時枠の同一結果ステップで `--apply --v2-batch --migration-acceptance --max-races 1 --max-seconds 300 --lookback-days 1` を実行する。既存CLIの受入済み当日/前日・最大1R・全新規・開始時刻証拠・発走後20分・原典/全車照合・V2追加ガード・差分再読を再利用し、部分補完は保留。300秒は候補間の時間予算で強制通信終了保証ではない。書込成否不明では後続公開を停止する既存条件を維持。手動・明示タグ・定時時刻・公開スキーマ・正式PASS・GAS停止条件は変更しない。1Rは安全な再開上限であり全収集完了ではなく、実定時成果を確認して必要な処理量を段階調整する。PR CIでは実シェル分岐を記録用スタブで検査し、正確な引数と異常終了伝播を確認。実運用は次の既存定時runの原典取得・保存・再読・公開ログで別途受入。

- 2026-12-15 P0実取得復旧：PR235定時結果再開統合後CI全成功、現時点の定時実運転は未検出。12/14立川3R（2026-12-14|28|3）は日次公開履歴上7車発走前出走表・発走時刻09:31・結果未収録。既存所有者mainの過去1R限定再取得を実行し、現行原本・原典・全車照合・V2追加ガード・保存後再読・公開を検査する。候補選定は保存成功ではない。定時実績・正式PASS・GAS停止とは区別する。
