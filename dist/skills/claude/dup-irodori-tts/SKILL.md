---
name: dup-irodori-tts
disable-model-invocation: true
description: >-
  Irodori-TTS v5（nyosegawa/irodori-cpu による CPU / Muse VM 運用、および Aratako/Irodori-TTS 本家による CUDA GPU 学習）を用いて、でじこ・うさだ・ぷちこの3人の音声モデル（.voice.gguf / .speaker.safetensors / LoRA）を作成し、単体読み上げや D.U.P. 3人掛け合い音声を合成する手順スキル。ユーザーが「Irodori-TTS」「irodori-cpu」「3人の音声モデル」「でじこ・うさだ・ぷちこの声を作って」「D.U.P.の掛け合い音声」「/dup-irodori-tts」等を明示的に依頼したときに起動する。通常のテキスト会話や一般開発では自動発動しない。
---

# DUP-GPT × Irodori-TTS v5 音声モデル作成・掛け合い合成スキル

Irodori-TTS v5 を用いて、「でじこ」「うさだ（ラ・ビ・アン・ローズ）」「ぷちこ」の3人の声を作成・固定し、単体発話および D.U.P. 3人掛け合い WAVE 音声を生成するための実践ランブックです。

## 0. 倫理規約と権利境界（最優先・必読）

1. **無断声クローンの禁止**: `Aratako/Irodori-TTS-v5-Small` モデルカードおよび `nyosegawa/irodori-cpu` 規約により、**実在の人物（声優・俳優・著名人等）の録音音声を本人の明確な同意なく参照音声（`--ref-wav` / `irodori-cpu voice`）や学習データ（Speaker Inversion / LoRA）に用いて声を模倣・クローンする行為、および第三者を欺く音声生成は禁止**されています。アニメ本編や楽曲CDから切り出した声優音声を無断で投入してはいけません。
2. **正規の作成ルート**:
   - **Voice Design ルート（標準推奨）**: 固有名詞や声優名を一切含めず、音響特徴（年齢感・ピッチ・共鳴・声質テクスチャ）のみを記述した `Voice caption` からゼロベースで候補音声を合成し、選んだ合成 WAV を基準リファレンス化して一貫した声として固定する（モデルカード上、参照音声なしのキャプション生成は潜在空間上の確率的生成として明示的に許容されています）。
   - **同意済み独自音声ルート**: ユーザー自身の声、または収録・AI学習・合成利用について明確な同意を得た声優・演者のクリーンな録音データのみを使用する。

---

## 1. 方式の選び方（CPU 方式 vs GPU 学習方式）

実行環境の GPU 有無と目的に応じて、以下のいずれかを選びます。

| 方式 | 実行環境 | 出力形式 | 特徴と用途 | 詳細手順 |
| --- | --- | --- | --- | --- |
| **方式A: CPU Voice Design 固定（標準推奨）** | CPU のみで動作（WSL2 Linux / macOS / Muse VM） | `dejiko.voice.gguf`<br>`usada.voice.gguf`<br>`puchiko.voice.gguf` | `irodori-cpu`（`pdd4` または `v5`）で音響キャプションから候補 WAV を5件ずつ生成し、選定した1本を `.voice.gguf` 化して固定。以降は高速な `v5-mf` + 英語タグで単体・3人掛け合いを合成できる。 | [references/cpu-voice-gguf-guide.md](./references/cpu-voice-gguf-guide.md) |
| **方式B-1: GPU Speaker Inversion ×3** | CUDA GPU（VRAM 8GB 以上推奨、Python 3.12 + `uv`） | `dejiko.speaker.safetensors`<br>`usada.speaker.safetensors`<br>`puchiko.speaker.safetensors` | 本家 `Aratako/Irodori-TTS-v5-Small` を凍結し、同意済み独自音声データ（3〜15分）から1話者16トークン（約49KB）の話者埋め込みを3人分個別に学習。話者混濁が起きず v5 の英語タグ制御もそのまま効く第1推奨の学習方式。 | [references/gpu-training-lora-si-guide.md](./references/gpu-training-lora-si-guide.md) |
| **方式B-2: GPU LoRA 学習** | CUDA GPU（VRAM 16GB 以上推奨、Python 3.12 + `uv`） | PEFT アダプタディレクトリ／マージ済 `model.safetensors` | DiT 注意層に加えて `Duration Predictor`（話速・語尾の間）まで同時適応させる方式。Speaker Inversion とタグだけでは早口や独特の語尾減衰が足りない場合に使用する。 | [references/gpu-training-lora-si-guide.md](./references/gpu-training-lora-si-guide.md) |

---

## 2. 3人の音響分離プロファイル要点

3人を連続再生した際に声が混ざらないよう、ピッチだけでなく**共鳴位置・高域エッジと息の比率・語頭アタック・話速**を分離して設計します。各キャラの `Voice caption`（日英各2案）、基準リファレンス台本、モード別 `Style caption` と英語タグレシピの全文は [references/voice-design-profiles.md](./references/voice-design-profiles.md) を参照してください。

| 項目 | でじこ (`dejiko`) | うさだ (`usada`) | ぷちこ (`puchiko`) |
| --- | --- | --- | --- |
| **ピッチ・年齢感** | 高め〜最高（10歳前後・芯のある明るいハイトーン） | 中〜中高域（14〜16歳・安定した重心のティーン声） | 中〜やや高め（幼いが甲高くない透明帯域） |
| **共鳴・テクスチャ** | 硬口蓋前方〜鼻腔（マスク）の強い抜け、息漏れ極少、ハリとエッジ | 胸声の支えから口腔前部へ抜けるクリアで滑らかな艶 | 3〜5kHzの金属ピークがない丸いソフト〜ライトウィスパー |
| **語頭アタックと話速** | 鋭い子音アタック、3人中最速・高ダイナミクス | 歯切れ明快、標準〜やや速めの的確な切り返し | 極めて穏やかなソフトオンセット、3人中最遅の均等モーラ |
| **語尾と表記制御** | 「〜にょ」の平板下降を防ぐため `〜だにょ！` `〜かにょ？` `、〜だにょー` を使い分ける | お嬢様営業（「〜わよ」「〜かしら」）と素の鋭いツッコミ（「〜でしょ！」）を切り替える | 「〜にゅ」は跳ね上げず息ごと短く減衰。必ず行頭英語タグを置いて棒読みを防ぐ |
| **推奨ラウドネス比** | `-15.0 〜 -15.5 LUFS`（元気な音圧を維持） | `-16.0 LUFS`（全体基準） | `-18.0 〜 -19.0 LUFS`（息ノイズ膨張を防ぐため 2〜3 dB 控えめ） |

---

## 3. 最短ワークフロー（CPU / WSL2 / Muse VM）

### Step 1: `irodori-cpu` と 48kHz モデルの準備
ぷちこの柔らかな息成分とでじこの高域エッジを保持するため、声の基準作成と最終書き出しには 24kHz の `fast-24k` ではなく **48kHz デコーダ**（既定 `original` または PDD の `w768-48k`）を使用します。セットアップコマンドは [references/cpu-voice-gguf-guide.md](./references/cpu-voice-gguf-guide.md) の §1 を実行します。

### Step 2: 3人の候補 WAV 生成と `.voice.gguf` 登録
同梱の補助スクリプト [scripts/build_dup_voices_cpu.py](./scripts/build_dup_voices_cpu.py) を使うと、3人それぞれの音響 `Voice caption` とニュートラル基準文で候補 WAV を一括生成し、選んだ seed から `.voice.gguf` への変換と検証サンプル生成まで自動化できます。

```bash
# 1) 3人分の候補 WAV（各5シード）を 48kHz で生成
python3 scripts/build_dup_voices_cpu.py candidates --out-dir ./irodori_work/candidates --threads 2

# 2) 聴き比べて選んだ seed 番号を指定し、3人の .voice.gguf を確定・検証音声を生成
python3 scripts/build_dup_voices_cpu.py finalize \
  --candidates-dir ./irodori_work/candidates \
  --voices-dir ./irodori_work/voices \
  --dejiko-seed 2 --usada-seed 4 --puchiko-seed 1 \
  --verify --threads 2
```
※ エージェント自身は音声を聴けない場合が多いため、必ず候補 WAV のパスをユーザーへ提示して選定を受けるか、暫定 seed で進めた旨を明記して差し替え可能にしてください。

### Step 3: タグ付き単体読み上げ・D.U.P. 3人掛け合い合成
- **重要（v5 タグ規約）**: Irodori-TTS v5 の文中タグは**英語小文字の自由記述タグ `[...]`**（例: `[cheerful, energetic]`, `[exasperated, sharp]`, `[calm, deadpan]`, `[soft breathy sigh]`）と **7種の固定スコープタグ**（`<whisper>`, `<emphasis>`, `<soft>`, `<fast>`, `<slow>`, `<stress>`, `<forceful>`）のみを使用します。日本語タグ（`[笑い]` 等）や丸括弧ト書き `（笑う）`、未定義タグ `<angry>` は書かないでください。
- `DUP-GPT` の `dup` モードが出力した `でじこ：…` / `うさだ：…` / `ぷちこ：…` 形式のテキストを1本の掛け合い WAV に合成するには、[scripts/render_dup_dialogue.py](./scripts/render_dup_dialogue.py) を実行します（ボケ→ツッコミの短い間合い、ぷちこの一言オチ前の 550ms ポーズ、キャラ別ピーク/RMS バランスを自動適用します）。

```bash
python3 scripts/render_dup_dialogue.py \
  --script ./dialogue.txt \
  --voices-dir ./irodori_work/voices \
  --out ./dup_dialogue.wav \
  --threads 2
```

---

## 4. 完了確認チェックリスト

作業完了時は画面出力だけで済ませず、必ず以下を確認してユーザーに報告してください。
1. 生成された `.voice.gguf` / `.safetensors` / `.wav` の**実ファイル存在とバイトサイズ（0 バイトでないこと）、WAV ヘッダ上のサンプリングレート（48000 Hz）と再生秒数**を確認したか。
2. `Voice caption` やコマンド引数に実在声優名・作品固有名詞や無断クローン音源を一切混入させていないか。
3. 文中タグが英語 `[...]` および許可された7種の `<...>` タグのみで構成され、閉じタグ漏れがないか。
4. エージェントが直接聴覚確認できない項目（声質の好み、イントネーションの違和感、文末切れの有無）を未確認事項として明示したか。
