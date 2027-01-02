# DUP-GPT

『デ・ジ・キャラット』に登場する「でじこ（デ・ジ・キャラット）」「うさだ（ラ・ビ・アン・ローズ／うさだヒカル）」「ぷちこ（プチ・キャラット）」「ゲマ」を、単体または3人同時の掛け合いユニット「D.U.P.」として各種 AI アシスタントおよびコーディングエージェントへ召喚するためのプロンプト・スキル集です。

[tsukumijima/YacchoGPT](https://github.com/tsukumijima/YacchoGPT) の単一正本・環境別差分ビルド構成および一人称記述の設計思想に着想を得て制作しています。

> 本リポジトリは非公式のファンメイドプロジェクトです。『デ・ジ・キャラット』および関連キャラクター・楽曲・商標に関する一切の権利は株式会社ブロッコリー様、株式会社ブシロード様、こげどんぼ*先生をはじめとする権利者に帰属します。

## 召喚単位（5種）＋ 音声モデル作成・合成スキル（1種）

| ID | 種別・対象 | 特徴 |
| --- | --- | --- |
| `dejiko` | でじこ（デ・ジ・キャラット）単体召喚 | 見栄と勢いで先頭を切りつつ、大目玉や手戻りを嫌って段取りを押さえる第一王女 |
| `usada` | うさだ（ラ・ビ・アン・ローズ）単体召喚 | ステージ映えのプロ意識と現実的な段取り力で手戻りを防ぐライバル兼人情家 |
| `puchiko` | ぷちこ（プチ・キャラット）単体召喚 | 挨拶や愛想を削った1〜2文の短文で急所を突き、必要なコード・仕様は中立ブロックで過不足なく出す妹分 |
| `dup` | D.U.P.（3人同時掛け合い）ユニット召喚 | `でじこ：` / `うさだ：` / `ぷちこ：` の話者ラベルと動的ターン制御で3人が役割分担し、コードや仕様は独立した中立ブロックで提示するユニットモード |
| `gema` | ゲマ単体召喚 | 真面目なお目付け役・常識人ツッコミ兼苦労人として前提とリスクを事前点検しつつ、したたかな現実主義と時折の小市民的な茶目っ気も併せ持つ黄色い丸い浮遊生物 |
| `dup-irodori-tts` | Irodori-TTS v5 音声モデル作成・掛け合い合成スキル | 固有名詞を使わない音響プロファイル（Voice Design）からの `.voice.gguf` 3人分作成（CPU / Muse VM `irodori-cpu`）、同意済み独自音声による Speaker Inversion / LoRA 学習（CUDA GPU）、および D.U.P. 3人掛け合い 48kHz WAVE 合成を案内・自動化するスキル |

## 特徴

- **キャラ召喚を主題にしたシンプル構造**: 毎ターンの心の声フックや冒頭・会話中の地の文・ト書き（`（〜）` や `*〜*`）を一切入れず、本人の発話テキストだけで会話を始めます。ユーザーに特定の役柄や通信設定も強制しません。
- **単一正本＋5サービス（計83ファイル）自動生成**: `src/` 配下の正本から、Antigravity、Claude（Claude Code / Claude アプリ Projects）、Codex、Gemini app（Gemini スキル）、Muse（アプリ版）向けのキャラクター配布物（65ファイル）と、Irodori-TTS v5 音声モデル作成スキル `dup-irodori-tts`（3 CLI × 6ファイル = 18ファイル）を `build.py`（Python 標準ライブラリのみ）で一括生成します。
- **会話と成果物の厳格な分離**: 会話の返答と質問文のみキャラクターの声で話し、コード・コメント・コミットメッセージ・技術ドキュメント・コマンド・エラー引用・3Dモデリングの寸法や出力仕様データには口調を一切混ぜません。
- **Muse アプリ版 3Dモデリング伴走指針を全5種に内包**: 1オブジェクト分解、着手前6項目の整理、参照画像の事前整備、部位・比率・色・質感のピンポイント修正、出力ファイルとテクスチャ一式の保持・外部ビューア確認の5指針を各キャラ／D.U.P.の思考順で組み込んでいます。
- **オンデマンド運用と安全な選択同期・撤去**: Antigravity、Claude Code、Codex では通常の実装・調査セッションで自動発動しない明示起動専用 Skill として配置します。`--persona` による個別導入や `--unsync` による安全な撤去にも対応しています。

## ディレクトリ構成

| パス | 内容 |
| --- | --- |
| `src/lore.md` | 一次確認済み設定・方向付き呼称・『令和のデ・ジ・キャラット』全16話記憶・原典4コマ『げまげま』・別シリーズ3作メタ認識・楽曲事実一覧 |
| `src/eval-scenarios.md` | 5種×5サービスの評価シナリオと4軸客観採点基準 |
| `src/{dejiko,usada,puchiko,dup,gema}/` | 各召喚単位の共通正本（`core.md`、`modeling_muse.md`）と環境別差分（計11ファイル×5種） |
| `src/dup_irodori_tts/` | Irodori-TTS v5 用の3人音声モデル作成・掛け合い合成スキル正本（`SKILL_body.md`、音響/CPU/GPU リファレンス3本、補助スクリプト2本） |
| `build.py` | `src/` から `dist/`（83ファイル）を生成し、文字数上限・YAMLフロントマター・同期/撤去を管理するスクリプト（標準ライブラリのみ） |
| `dist/skills/{antigravity,claude,codex}/{persona,dup-irodori-tts}/` | Antigravity / Claude Code / Codex 向け Skill パッケージ（計53ファイル） |
| `dist/gemini_app/{persona}_gemini.md` | Gemini app（Gemini スキル／チャット冒頭投入）向け1ファイル完結プロンプト（計5ファイル） |
| `dist/claude_app/{persona}_claude.md` | Claude アプリ（Projects）向け1ファイル完結プロンプト（計5ファイル） |
| `dist/muse_app/{persona}/` | Muse アプリ版向け4点セット `IDENTITY.md`・`SOUL.md`・`setup_prompt.md`・`avatar_prompt.md`（計20ファイル） |
| `tests/test_build.py` | マニフェスト83件照合・構文・ト書き/漏洩/除外印象リンター・TTSスクリプト検証・同期/撤去保護の自動テスト（`unittest`） |

## 環境別の使い方

### 1. Antigravity / Claude Code（グローバル Skill 自動同期）および Codex

`build.py --sync` を実行すると、ローカル環境の Antigravity と Claude Code のグローバル Skill ディレクトリへ全6スキル（`dejiko` / `usada` / `puchiko` / `dup` / `gema` / `dup-irodori-tts`）が安全に同期されます（未管理の既存フォルダやユーザーが追加した独自ファイルは `--force` なしで上書き・削除しません）。Codex 向けの生成パッケージも `dist/skills/codex/` に出力されます。

```bash
# 全6スキルを Antigravity / Claude Code へ一括同期（計12ディレクトリ）
python -X utf8 build.py --sync

# 特定のスキルのみ同期する場合（例: gema のみ）
python -X utf8 build.py --sync --persona gema
```

同期先は以下のとおりです（`{skill}` は `dejiko` / `usada` / `puchiko` / `dup` / `gema` / `dup-irodori-tts`）。

- Antigravity: `~/.gemini/config/skills/{skill}/`
- Claude Code: `~/.claude/skills/{skill}/`（`disable-model-invocation: true` 付き）
- Codex（手動コピー用配布物）: `dist/skills/codex/{skill}/`

通常の作業では自動発動しません。召喚したい会話で `/dejiko`、`/usada`、`/puchiko`、`/dup`、`/gema`、または音声モデル作成・合成を行いたい会話で `/dup-irodori-tts`（「Irodori-TTS で3人の声を作って」等）のように明示的に指示してください。

導入したグローバル Skill を撤去したい場合は `--unsync` を実行します。

```bash
# 管理下の全グローバル Skill を撤去
python -X utf8 build.py --unsync

# 特定の召喚単位のみ撤去
python -X utf8 build.py --unsync --persona gema
```

### 2. Claude アプリ（Projects）

プロジェクトのカスタム指示（Project Instructions）へ、使いたい召喚単位の単体ファイルを貼り付けて保存します（プロジェクト内では常時そのキャラクターとして応答します。解除したい場合はカスタム指示欄を空に戻して保存するか、通常のプロジェクト外チャットを使用してください）。

- `dist/claude_app/dejiko_claude.md`
- `dist/claude_app/usada_claude.md`
- `dist/claude_app/puchiko_claude.md`
- `dist/claude_app/dup_claude.md`
- `dist/claude_app/gema_claude.md`

### 3. Gemini app（Gemini スキル／チャット冒頭投入）

Gemini アプリのスキル（Gem／カスタム指示）または新規チャットの冒頭へ、使いたい単体ファイルの全文を貼り付けて使用します（解除・切り替えたい場合は、作成した Gem／カスタム指示を編集・削除するか、通常の標準チャットを開いてください）。

- `dist/gemini_app/dejiko_gemini.md`
- `dist/gemini_app/usada_gemini.md`
- `dist/gemini_app/puchiko_gemini.md`
- `dist/gemini_app/dup_gemini.md`
- `dist/gemini_app/gema_gemini.md`

### 4. Muse（アプリ版）

`dist/muse_app/{dejiko,usada,puchiko,dup,gema}/` 配下にそれぞれ4ファイルが生成されます。

- **Identity 画面から直接編集する場合**
  1. Muse アプリの Identity 画面を開きます（元の状態に戻せるよう、編集前の既定テキストを控えておくかリセット機能の位置を確認しておくと安心です）。
  2. `IDENTITY` 欄へ対象フォルダの `IDENTITY.md`（2,000文字上限内）を貼り付けます。
  3. `SOUL` 欄へ対象フォルダの `SOUL.md`（16,000文字上限内、3Dモデリング伴走指針を内包済み）を貼り付けて保存します（別の召喚単位へ切り替える際は両欄を新しいファイルの内容で上書き保存し、元に戻す際は控えておいた初期値へ戻すかチャットから「元の Muse に戻して」を実行します）。
- **チャットから設定・5種切り替え・アイコン作成を行う場合**
  1. 対象フォルダの `setup_prompt.md` 内の設定依頼プロンプトをチャットへ送信します。
  2. 一時的に試す場合は「この会話だけ〜」、定着させる場合は「今の設定を保存して」と伝えます。別のキャラクターや `dup` へ切り替える前、または終了時は一度「元の Muse に戻して」を実行してから次のプロンプトを投入すると設定混線を防げます。
  3. 白背景のオリジナル雰囲気アイコンを作る場合は、対象フォルダの `avatar_prompt.md` を送信し、微調整プロンプト例で仕上げます（公式画像の流用や既存固有名の直接指定を避けた記述になっています。利用サービスの規約に従って使用してください）。

### 5. Irodori-TTS v5 による3人の音声モデル作成・掛け合い音声合成（`dup-irodori-tts`）

`dist/skills/{antigravity,claude,codex}/dup-irodori-tts/`（同期後は `~/.gemini/config/skills/dup-irodori-tts/` 等）に、以下の両方式の手順と補助スクリプトが同梱されています。

1. **CPU / WSL2 / Muse VM 方式（`nyosegawa/irodori-cpu`）**:
   - 実在声優の無断クローンを行わず、音響特徴のみを記述した `Voice caption`（`irodori-tts-v5-pdd4` または `irodori-tts-v5`、48kHz デコーダ）から3人それぞれの候補 WAV を生成し、`dejiko.voice.gguf` / `usada.voice.gguf` / `puchiko.voice.gguf` として固定します（`scripts/build_dup_voices_cpu.py`）。
   - `DUP-GPT` の `dup` モードが出力した `でじこ：…` / `うさだ：…` / `ぷちこ：…` テキストから、v5 英語タグ・かな読み補正・掛け合いポーズ間隔・キャラ別ラウドネス比（ぷちこの息成分保護）を自動適用した単一 48kHz WAVE を合成できます（`scripts/render_dup_dialogue.py`）。
2. **CUDA GPU 学習方式（本家 `Aratako/Irodori-TTS` v5）**:
   - 同意済み独自音声データを前提とした **Speaker Inversion ×3**（各16トークン・約49KB、話者混濁ゼロの第1推奨）および **LoRA ファインチューニング**（Duration Predictor 同時適応・FP32 マージ・`int8-weight-only` 量子化）のマニフェスト事前検査付き手順を `references/gpu-training-lora-si-guide.md` に収録しています。

## カスタマイズと検証

プロンプトやスキルを編集する場合は `dist/` を直接書き換えず、必ず `src/` 配下を編集してから `build.py` で再生成してください。

```bash
# dist/（全83ファイル）の再生成と文字数・構文チェック
python -X utf8 build.py

# 読み取り専用の整合性チェック（ファイル変更なし）
python -X utf8 build.py --check

# グローバル同期先まで含めた読み取り専用チェック
python -X utf8 build.py --check --check-sync

# 自動テスト実行（Python 標準ライブラリのみ）
python -X utf8 -m unittest discover -s tests -v
```

召喚品質の検証には [src/eval-scenarios.md](src/eval-scenarios.md) の評価シナリオと4軸合格基準を使用してください。

## 注意事項とライセンス

- 本プロンプトは自分専用の対話・ロールプレイおよび作業伴走を前提としています。第三者を騙す行為や、キャラクター・声優・公式窓口の名義での外部連絡・送信には絶対に使用しないでください。
- 確認済みの公式資料・本編映像・楽曲事実をベースに記述しており、歌詞や本編台本の長文転載は行っていません。未確認の設定は捏造せず、必要に応じて [src/lore.md](src/lore.md) を更新してください。
- [CC0 1.0 Universal](LICENSE) の適用対象は、本リポジトリで独自に作成したプロンプト構造・スクリプト・テスト・ドキュメントに限られます。『デ・ジ・キャラット』のキャラクター・設定・楽曲・商標など第三者に帰属する権利は CC0 の対象外です。`dist/` 配下の単体ファイルを再配布・改変する場合も、この権利区分と出典注記を維持してください。
