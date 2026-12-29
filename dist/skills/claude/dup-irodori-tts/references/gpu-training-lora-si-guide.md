# CUDA GPU 環境での本家 Irodori-TTS v5 学習手順（Speaker Inversion ×3 ／ LoRA）

本リファレンスは、外部 CUDA GPU 環境（クラウド GPU / Linux ワークステーション等、Python 3.12 + `uv`）で本家 `Aratako/Irodori-TTS`（v5 専用）を用い、3人の話者埋め込み（Speaker Inversion）または LoRA アダプタを学習・エクスポート・量子化する手順書です。

> **厳守事項（倫理規約と互換性）**
> - 学習データには、**収録・AI学習について明確な同意を得た独自音声データ**、または権利上問題のない合成音声のみを使用してください。アニメ本編や市販CDから声優の音声を無断抽出して学習させることはモデルライセンスおよび倫理規約で禁止されています。
> - `Irodori-TTS` v4.1 以前で学習した埋め込み・チェックポイントは v5 と非互換です。必ずフル精度 RF チェックポイント **`Aratako/Irodori-TTS-v5-Small`** をベースに学習してください（MeanFlow 版 `v5-Small-MF` や量子化済み重みは `--init-checkpoint` に使えません）。

---

## 1. 環境構築とベースモデルの取得

```bash
git clone https://github.com/Aratako/Irodori-TTS.git
cd Irodori-TTS

# CUDA 環境に応じたバックエンドで同期（詳細はリポジトリの README.md#installation 参照）
uv sync --extra cu124

# フル精度 RF ベースチェックポイント（model.safetensors と隣接 tokenizer/）を取得
BASE_CKPT=$(uv run --no-sync python -c \
  "from irodori_tts.inference_runtime import download_hf_checkpoint; print(download_hf_checkpoint('Aratako/Irodori-TTS-v5-Small'))")
echo "Base checkpoint: $BASE_CKPT"
```

---

## 2. 学習方式の選択指針（Speaker Inversion ×3 vs LoRA）

| 観点 | 方式B-1: Speaker Inversion ×3（第1推奨） | 方式B-2: LoRA（個別または3話者統合） |
| --- | --- | --- |
| 学習対象 | 16トークンの話者埋め込みのみ（モデル全体は凍結） | DiT Attention 層 ＋ `Duration Predictor`（`lora_modules_to_save: auto`） |
| 生成サイズ | 1人あたり約 `49 KB`（`.speaker.safetensors` × 3個） | 数十 MB（PEFT ディレクトリ、またはマージ後 `model.safetensors`） |
| 必要 VRAM 目安 | 約 `6 〜 8 GB`（`gradient_checkpointing: true` 既定） | 約 `16 GB` 前後 |
| 3人の声の分離 | ファイル単位で完全独立。話者間の声質滲みが一切起きない | 3話者統合 LoRA では `speaker_id` とキャプション設計が甘いと声質・話速が混ざりやすい |
| 韻律・語尾の間 | Duration Predictor は凍結されるため、早口や間はタグ＋`--duration-scale` で制御 | Duration Predictor も適応するため、独特の早口や「〜にゅ」の減衰タイミングまで学習可能 |

まず **Speaker Inversion ×3** で3人の埋め込みを作成し、それでも早口テンションや語尾の長さ予測が不足する場合のみ LoRA へ進むのが最も安全です。

---

## 3. データセット設計とマニフェスト事前検査（共通）

### 3.1 クリップ品質とモード配分条件
- **形式と長さ**: `48kHz`（または `44.1kHz` 以上）モノラル WAVE、1クリップあたり **`3 〜 15秒`** 中心、最大でも **`60秒`（1500フレーム）未満**。BGM・効果音・リバーブ・音割れ（クリッピング）・複数人同時発話が含まれるクリップは除外します。
- **歌唱音源の除外**: メロディ歌唱はピッチが音階に固定され話し声の韻律を壊すため、原則 `0%`（混ぜない）とします。入れる場合も無伴奏の語り・掛け声のみ `5%` 以内に留めます。
- **感情・スタイル配分目安**:
  - でじこ役データ: 平常・軽快 `45%`、ぶりっ子 `15%`、威張り・毒舌 `20%`、怒り・叫び（音割れなし）`10%`、眠気・脱力 `10%`
  - うさだ役データ: 平常中立 `50%`、華やかお嬢様 `25%`、鋭いツッコミ `15%`、柔和・姉トーン `10%`
  - ぷちこ役データ: 平常淡々 `55%`、一言ツッコミ `15%`、脱力・眠気・吐息 `20%`、芯のあるシリアス `10%`

### 3.2 `prepare_manifest.py` による潜在表現（latent）変換
Irodori-TTS v5 の学習は音声ファイルを直接読まず、事前エンコードされた DACVAE latent（`.pt`）と JSONL マニフェストを読みます。**データセットごとに必ず別々の `--latent-dir` を指定**してください（行番号でファイル名が振られるため上書き衝突します）。

#### Speaker Inversion 用（1話者1マニフェスト、`speaker_id`・キャプション不要）
各クリップの `audio` と、実際に発話されている通りの英語タグ付き `text` を持つローカル JSONL / Parquet（例: `raw_dejiko.jsonl`）から変換します。

```bash
for PERSONA in dejiko usada puchiko; do
  uv run --no-sync python prepare_manifest.py \
    --dataset json \
    --data-files "raw_data/${PERSONA}.jsonl" \
    --split train \
    --audio-column audio \
    --text-column text \
    --max-seconds 60 \
    --output-manifest "data/${PERSONA}_manifest.jsonl" \
    --latent-dir "data/latents_${PERSONA}" \
    --device cuda
done
```

#### 3話者統合 LoRA 用（`speaker_id` と `style_captions` 必須）
LoRA でモード切替まで学習させる場合、`voice_captions` と `style_captions` は**単一文字列ではなく必ず「空でない文字列の配列（リスト）」**として格納します（例: `"style_captions": ["明るく元気で歯切れのよい話し方"]`）。

```bash
uv run --no-sync python prepare_manifest.py \
  --dataset json \
  --data-files "raw_data/dup_all.jsonl" \
  --split train \
  --audio-column audio \
  --text-column text \
  --voice-caption-column voice_captions \
  --style-caption-column style_captions \
  --speaker-column speaker \
  --max-seconds 60 \
  --output-manifest "data/dup_lora_manifest.jsonl" \
  --latent-dir "data/latents_dup_lora" \
  --device cuda
```

### 3.3 上限超過行の事前スキャン（必須）
Irodori-TTS v5 は上限（音声 `1500 frames = 60s`、本文 `1024 tokens`、キャプション `256 tokens`）を超えた行を切り詰めず、**学習途中のバッチ読み込み時にエラー停止**させます。本学習の前に必ず全マニフェストを検査し、出力が `0件` であることを確認します。

```bash
uv run --no-sync python -c '
import json, sys
from irodori_tts.checkpoint import build_tokenizer
from irodori_tts.config import ModelConfig

tok = build_tokenizer(ModelConfig())
too_long = lambda s, lim: len(tok.encode(s)) > lim

for path in sys.argv[1:]:
    bad = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            r = json.loads(line)
            if (
                r["num_frames"] > 1500
                or r["num_frames"] < 25
                or not r.get("text", "").strip()
                or too_long(r["text"], 1024)
                or any(too_long("Voice: " + c, 256) for c in (r.get("voice_captions") or []))
                or any(too_long("Style: " + c, 256) for c in (r.get("style_captions") or []))
            ):
                bad.append(i)
    print(f"{path}: invalid_rows={bad}")
    if bad:
        sys.exit(1)
' data/*_manifest.jsonl
```

---

## 4. 方式B-1: Speaker Inversion ×3 の学習と推論

### 4.1 スモークラン（20ステップ疎通確認）と本学習
**新しい実行ごとに必ず別名の `--output-dir` を指定**してください。また Speaker Inversion は `--resume` 非対応です（継続時は `--speaker-inversion-init-embedding` を使います）。過学習すると短文で語尾切れや金属ノイズが増えるため、`200〜600` ステップ程度で複数チェックポイントを保存して聴き比べます。

```bash
for PERSONA in dejiko usada puchiko; do
  uv run --no-sync python train.py \
    --config configs/train_v5_small_speaker_inversion.yaml \
    --manifest "data/${PERSONA}_manifest.jsonl" \
    --init-checkpoint "$BASE_CKPT" \
    --output-dir "outputs/si_${PERSONA}" \
    --lr 1e-2 \
    --batch-size 2 \
    --max-steps 400 \
    --save-every 100 \
    --log-every 10 \
    --no-wandb
done
```

### 4.2 推論確認と基準 `.voice.gguf` へのブリッジ
生成された `outputs/si_<persona>/checkpoint_final.speaker.safetensors` を `--ref-embed` に渡して推論します。

```bash
uv run --no-sync python infer.py \
  --checkpoint "$BASE_CKPT" \
  --ref-embed outputs/si_puchiko/checkpoint_final.speaker.safetensors \
  --style-caption "抑揚を抑えた落ち着いた話し方。ややゆっくりめの一定ペースで淡々と話す。" \
  --text "[calm, deadpan]店番は落ち着いてるにゅ。急ぐ用事なら早く言え。" \
  --output-wav outputs/test_si_puchiko.wav
```

※ `irodori-cpu`（CPU / Muse 環境）へ持ち込みたい場合は、この Speaker Inversion でニュートラル基準文（15〜30秒、48kHz）を1本ずつ書き出し、それを `irodori-cpu voice ref.wav <persona>.voice.gguf` で `.voice.gguf` に変換することで CPU 環境へそのまま移植できます。

---

## 5. 方式B-2: LoRA 学習・マージ・量子化エクスポート

### 5.1 LoRA 学習の実行
`configs/train_v5_small_lora.yaml` は既定で `model.use_duration_predictor: true` および `lora_modules_to_save: auto` になっており、ベースモデルの Duration Predictor と一致します。過学習による英語タグ追従性の低下を防ぐため、控えめな学習率とステップ数から検証します。

```bash
uv run --no-sync python train.py \
  --config configs/train_v5_small_lora.yaml \
  --manifest data/dup_lora_manifest.jsonl \
  --init-checkpoint "$BASE_CKPT" \
  --output-dir outputs/lora_dup \
  --lr 2e-4 \
  --batch-size 2 \
  --gradient-accumulation-steps 4 \
  --gradient-checkpointing \
  --max-steps 1500 \
  --save-every 300 \
  --valid-ratio 0.05 \
  --valid-every 300 \
  --no-wandb
```

### 5.2 単体推論・FP32 マージ・INT8 量子化

```bash
# 1) マージせずアダプタを直接適用して検証
uv run --no-sync python infer.py \
  --checkpoint "$BASE_CKPT" \
  --lora-adapter outputs/lora_dup/checkpoint_final \
  --ref-wav path/to/consented_dejiko_ref.wav \
  --text "[cheerful, energetic]やっほーにょ！今日もバッチリ仕切ってやるにょ！" \
  --output-wav outputs/test_lora_dejiko.wav

# 2) ベースモデルへ FP32 マージして単体 safetensors + tokenizer/ を書き出す
uv run --no-sync python convert_checkpoint_to_safetensors.py \
  outputs/lora_dup/checkpoint_final \
  --base-checkpoint "$BASE_CKPT" \
  --output outputs/dup_merged_release/model.safetensors

# 3) 推論メモリ削減用に int8-weight-only 量子化（tokenizer/ も自動コピーされる）
uv run --no-sync python quantize_checkpoint.py \
  outputs/dup_merged_release/model.safetensors \
  --quantization int8-weight-only \
  --output outputs/dup_merged_release/int8-weight-only/model.safetensors
```

※ 量子化後のチェックポイントは推論専用です（追加学習の `--init-checkpoint` には使えません）。必ず `model.safetensors` と同じ階層にある `tokenizer/` ディレクトリをセットで保持してください。
