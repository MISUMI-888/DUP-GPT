# CPU 環境（WSL2 / Linux / macOS / Muse VM）での `.voice.gguf` 作成・読み上げ手順

`nyosegawa/irodori-cpu` を用いて、GPU なしの CPU 環境だけででじこ・うさだ・ぷちこの3人の声ファイル（`.voice.gguf`）を作成・固定し、単体発話および D.U.P. 3人掛け合い WAVE を生成する詳細手順です。

---

## 1. 環境前提と `irodori-cpu` の導入

- 対応 OS: Linux（x86-64 / arm64、glibc 2.34 以降。Windows では **WSL2 Ubuntu** 上で実行）、macOS 11 以降（Apple Silicon）、および Muse VM。
- メモリと並列数: 通常約 `1 GiB` 消費（`--low-memory` 指定時は約 `430 MiB`）。OOM を防ぐため、常に **1プロセスずつフォアグラウンドで直列実行**します。
- スレッド数: Muse VM（実効約 1.5 vCPU）では必ず `--threads 2` を指定します。ローカル WSL2 / Mac では `--threads` を省略（物理コア自動検出）するか物理コア数を指定します。
- 保存パス:
  - Muse VM: `/home/hatch/irodori/` 配下（`/home/hatch` 以外は VM 入れ替え時に消えるため）
  - ローカル WSL2 / Mac: `$HOME/irodori/` など任意の作業ディレクトリ

### 1.1 セットアップ・署名検証付き更新コマンド

以下は作業ルートを `IRODORI_HOME`（Muse では `/home/hatch/irodori`、ローカルでは `$HOME/irodori`）とした共通手順です。

```bash
export IRODORI_HOME="${IRODORI_HOME:-$HOME/irodori}"
export IRODORI_REPO="${IRODORI_REPO:-$HOME/irodori-cpu}"

mkdir -p "$IRODORI_HOME/voices" "$IRODORI_HOME/candidates" "$IRODORI_HOME/out"
if [ -d "$IRODORI_REPO/.git" ]; then
  git -C "$IRODORI_REPO" pull -q --ff-only
else
  git clone -q --depth 1 https://github.com/nyosegawa/irodori-cpu "$IRODORI_REPO"
fi
[ -x "$HOME/.local/bin/irodori-cpu" ] || curl -fsSL https://raw.githubusercontent.com/nyosegawa/irodori-cpu/main/install.sh | sh
"$HOME/.local/bin/irodori-cpu" update
"$HOME/.local/bin/irodori-cpu" --version
```

※ `irodori-cpu update` または `install.sh` がリリース署名（`SHA256SUMS.sig`）不一致・署名欠落を報告した場合は、別経路から強制導入せず既存のバイナリのまま停止してユーザーへ報告してください。

### 1.2 使用モデルの事前取得

言葉（`Voice caption`）から候補を作るために `irodori-tts-v5-pdd4`（約 1.76 GB、`voice_caption` 対応・4ステップ高速）または高精細な `irodori-tts-v5`（約 1.66 GB、40ステップ・CFG 調整対応）を取得し、固定後の普段使い用に `irodori-tts-v5-mf`（約 1.65 GB）を取得します。

```bash
# 声のデザイン用（高速な pdd4、さらに細かく追い込むなら irodori-tts-v5 も可）
"$HOME/.local/bin/irodori-cpu" pull irodori-tts-v5-pdd4

# 声固定後の高速合成用
"$HOME/.local/bin/irodori-cpu" pull irodori-tts-v5-mf
```

---

## 2. 3人の声の候補生成と `.voice.gguf` 化

`--voice none` や `--voice-caption` のまま毎回合成するとリクエストごとに別人の声になるため、必ず最初に **48kHz の基準 WAV → `.voice.gguf`** を作って声を固定します。作成した `.voice.gguf` は `v5` / `v5-mf` / `pdd4` / `pdd2` の全モデルで共通利用できます。

### 方法A: 同梱スクリプトで3人分を一括作成する（推奨）

このスキルの `scripts/build_dup_voices_cpu.py` を実行します（内部で `irodori-tts-v5-pdd4` または `--model irodori-tts-v5` を 48kHz original デコーダで呼び出します）。

```bash
# 1. でじこ・うさだ・ぷちこの候補 WAV を 5 シードずつ生成（計15ファイル）
python3 scripts/build_dup_voices_cpu.py candidates \
  --out-dir "$IRODORI_HOME/candidates" \
  --count 5 \
  --threads 2

# 2. ユーザーが聴き比べて選んだシード番号で .voice.gguf を作成し、検証セリフを出力
python3 scripts/build_dup_voices_cpu.py finalize \
  --candidates-dir "$IRODORI_HOME/candidates" \
  --voices-dir "$IRODORI_HOME/voices" \
  --dejiko-seed 1 \
  --usada-seed 2 \
  --puchiko-seed 3 \
  --verify \
  --threads 2
```

気に入る候補がなかった場合は `--seeds 6,7,8,9,10` で別シードを追加生成するか、`--variant B`（シャープ寄り／ウィスパー寄りの代替キャプション）または `--model irodori-tts-v5`（40ステップフルモデル）に切り替えて再生成します。

### 方法B: `irodori-cpu` コマンドで1人ずつ手動作成する

```bash
# 例: でじこの基準候補を irodori-tts-v5 (40 step, 48kHz) で生成
"$HOME/.local/bin/irodori-cpu" say irodori-tts-v5 \
  --threads 2 --precision int8 \
  --voice none \
  --voice-caption "張りと明るさのある高めの声の幼い少女。前方で抜ける明瞭な響きを持ち、息漏れが少なく輪郭がはっきりしている。" \
  --instructions "明るくハキハキと、少し元気で歯切れのよい口調で話す。" \
  --text "[bright, clear, cheerful]今日はお天気もいいし、そろそろお店のお手伝いを始めるにょ。まずは棚をきれいにして、お客さんをお迎えする準備をするにょ。準備ができたら、すぐに出発だにょ！" \
  --seed 1 \
  -o "$IRODORI_HOME/candidates/dejiko-seed1.wav"

# 選んだ WAV から .voice.gguf を作成（ぷちこのみ音量持ち上がり防止で --lufs -18 を指定してもよい）
"$HOME/.local/bin/irodori-cpu" voice \
  "$IRODORI_HOME/candidates/dejiko-seed1.wav" \
  "$IRODORI_HOME/voices/dejiko.voice.gguf"
```

作成後は `$IRODORI_HOME/voices/notes.md` に採用モデル名・キャプション案（A/B）・採用 seed 番号を記録しておきます（`build_dup_voices_cpu.py finalize` は自動記録します）。

---

## 3. 単体読み上げと D.U.P. 3人掛け合い合成

### 3.1 単体読み上げ（短文 `say` ／長文 `read-aloud.py`）

```bash
# 短文（48kHz original デコーダ維持のため --codec-decoder fast-24k は付けない）
"$HOME/.local/bin/irodori-cpu" say irodori-tts-v5-mf \
  --threads 2 --precision int8 \
  --voice "$IRODORI_HOME/voices/usada.voice.gguf" \
  --instructions "自信にあふれた華やかなお嬢様口調。語尾を優雅に弾ませて堂々と話す。" \
  --text "[confident, cheerful]お待たせいたしましたわ。今日も<emphasis>ラビアンローズ</emphasis>が華麗に段取りを組んであげるわよ。" \
  -o "$IRODORI_HOME/out/usada_line.wav"

# 長文（irodori-cpu 同梱の read-aloud.py に --original を付けて 48kHz 出力）
python3 "$IRODORI_REPO/skills/irodori-cpu/scripts/read-aloud.py" \
  "$IRODORI_HOME/input.txt" \
  "$IRODORI_HOME/out/puchiko_long.wav" \
  --original \
  --voice "$IRODORI_HOME/voices/puchiko.voice.gguf" \
  -- --threads 2 --precision int8 --instructions "抑揚を抑えた落ち着いた話し方。ややゆっくりめの一定ペースで淡々と話す。"
```

※ お嬢様基準声から激しいツッコミを出す場合など、基準 WAV の穏やかな話し方に引っ張られすぎるときは、モデルを `irodori-tts-v5` にして `--cfg-scale-speaker 3.2`（既定 `5.0` から下げる）を指定するとタグと `--instructions` が強く効きます。

### 3.2 D.U.P. 3人掛け合いテキストの一括 WAVE 化

`DUP-GPT` の `dup` モードが出力した会話テキスト（`でじこ：…` / `うさだ：…` / `ぷちこ：…`）を UTF-8 ファイルに保存し、`scripts/render_dup_dialogue.py` に渡します。コードブロック（` ```...``` `）や中立仕様見出しが含まれていても、スクリプト側で会話行だけを抽出して合成できます。

```bash
cat << 'EOF' > "$IRODORI_HOME/sample_dup.txt"
でじこ：やっほーにょ！今日もアキハバラはでじこ様のおかげで平和そのものにょ！
うさだ：ちょっと！あんたがお店番サボってたせいで品出しが山積みだったじゃないの！
ぷちこ：ふたりとも朝からうるさいにゅ。お茶飲んで落ち着きなせぇ。
EOF

python3 scripts/render_dup_dialogue.py \
  --script "$IRODORI_HOME/sample_dup.txt" \
  --voices-dir "$IRODORI_HOME/voices" \
  --out "$IRODORI_HOME/out/sample_dup.wav" \
  --threads 2
```

---

## 4. トラブルシューティング

- **`unsupported` エラー（`voice_caption`）**: `irodori-tts-v5-mf` に `--voice-caption` を渡すと発生します。候補生成には `irodori-tts-v5-pdd4` または `irodori-tts-v5` を使い、`.voice.gguf` 作成後に `v5-mf` へ `--voice` で渡してください。
- **短文の文末（「〜にょ」「〜にゅ」）が途切れる**: `--speed` を `1.2` 超に上げている場合は `1.0〜1.1` に戻します。等速でも切れる場合は文末句点の直前に読点や `[brief pause]` を補うか、`--seed` を変更して再生成します。
- **メモリ不足（Killed / OOM）**: 複数プロセスの並列起動をやめ、`--precision int8 --low-memory` を付与します。
