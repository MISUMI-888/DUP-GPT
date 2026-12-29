#!/usr/bin/env python3
"""Render DUP-GPT ('でじこ：' / 'うさだ：' / 'ぷちこ：') dialogue text into a single 48kHz WAV file.

Features:
- Strips fenced code blocks and neutral markdown headings/tables so only spoken character turns are synthesized.
- Applies pronunciation kana normalization for Di Gi Charat terms while preserving English v5 tags ([...], <...>).
- Automatically infers default v5 English delivery tag and Style instructions when untagged.
- Applies natural comedic timing pauses (fast retort 110ms, normal turn 260ms, Puchiko deadpan pre-pause 560ms / post-pause 380ms)
  and character loudness balance (Dejiko +0.5 dB, Usada 0.0 dB, Puchiko -2.5 dB) so Puchiko's airy timbre is preserved.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

SPEAKER_ALIASES: dict[str, str] = {
    "でじこ": "dejiko",
    "dejiko": "dejiko",
    "うさだ": "usada",
    "ラ・ビ・アン・ローズ": "usada",
    "ラビアン": "usada",
    "usada": "usada",
    "puchiko": "puchiko",
    "ぷちこ": "puchiko",
}

LINE_LABEL_RE = re.compile(
    r"^\s*(でじこ|うさだ|ラ・ビ・アン・ローズ|ラビアン|ぷちこ|dejiko|usada|puchiko)\s*[：:]\s*(.+?)\s*$",
    re.IGNORECASE,
)

LEADING_TAG_RE = re.compile(r"^\s*(\[[a-z0-9 ,_-]+\]|<(?:whisper|emphasis|soft|fast|slow|stress|forceful)>)")
TAG_TOKEN_RE = re.compile(r"(\[[^\]\n]+\]|</?[a-z]+>)")

ALLOWED_SCOPED_TAGS: frozenset[str] = frozenset(
    {"whisper", "emphasis", "soft", "fast", "slow", "stress", "forceful"}
)
SCOPED_TAG_PARSE_RE = re.compile(r"<(/?)([A-Za-z0-9_-]+)>")
BRACKET_TAG_PARSE_RE = re.compile(r"\[([^\]\n]*)\]")
VALID_BRACKET_CONTENT_RE = re.compile(r"^[a-z][a-z0-9 ,'-]*$")

KANA_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("AKIHABARAゲーマーズ本店", "アキハバラゲーマーズほんてん"),
    ("Rabi~en~Rose", "ラビアンローズ"),
    ("ラ・ビ・アン・ローズ", "ラビアンローズ"),
    ("D.U.P.", "ディーユーピー"),
    ("P・K・O", "ピーケーオー"),
    ("コケ高校", "コケこうこう"),
    ("目からビーム", "めからビーム"),
    ("めからびーむ", "めからビーム"),
)

GAIN_DB: dict[str, float] = {
    "dejiko": 0.5,
    "usada": 0.0,
    "puchiko": -2.5,
}


@dataclass(frozen=True)
class DialogueTurn:
    index: int
    persona: str
    raw_text: str
    tagged_text: str
    instructions: str
    is_retort: bool


def validate_v5_tags(text: str) -> None:
    for b_match in BRACKET_TAG_PARSE_RE.finditer(text):
        inner = b_match.group(1).strip()
        if not inner or not VALID_BRACKET_CONTENT_RE.fullmatch(inner):
            raise ValueError(
                f"Invalid v5 bracket tag [{b_match.group(1)}] in text (must be lowercase English descriptors): {text!r}"
            )
    stack: list[str] = []
    for match in SCOPED_TAG_PARSE_RE.finditer(text):
        closing, name = match.group(1) == "/", match.group(2)
        if name not in ALLOWED_SCOPED_TAGS:
            raise ValueError(f"Unsupported scoped tag <{match.group(1)}{name}> in text: {text!r}")
        if not closing:
            stack.append(name)
        else:
            if not stack or stack[-1] != name:
                raise ValueError(f"Mismatched closing tag </{name}> in text: {text!r}")
            stack.pop()
    if stack:
        raise ValueError(f"Unclosed scoped tag(s) {stack} in text: {text!r}")


def apply_kana_outside_tags(text: str) -> str:
    parts = TAG_TOKEN_RE.split(text)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        replaced = part
        for src, dst in KANA_REPLACEMENTS:
            replaced = replaced.replace(src, dst)
        out.append(replaced)
    return "".join(out)


def infer_delivery_and_instructions(persona: str, text: str) -> tuple[str, str, bool]:
    is_retort = any(
        text.lstrip().startswith(prefix)
        for prefix in ("ちょっと", "うさだって呼", "ふざけ", "いい加減に", "違う", "待ちなさい")
    )
    if persona == "dejiko":
        if "ビーム" in text or "許さない" in text or "限界" in text:
            return (
                "[furious, shouting]",
                "激しく怒って勢いよく叫ぶ話し方。速いテンポで力強く声を張り上げる。",
                True,
            )
        if any(w in text for w in ("眠い", "お腹", "ぺこぺこ", "にょー", "にょぉ")):
            return (
                "[weary, sleepy, breathy]",
                "眠そうで力のない話し方。少し息を混ぜてゆっくり語尾を伸ばす。",
                False,
            )
        return (
            "[cheerful, confident]",
            "明るく元気で少し自信満々な話し方。歯切れよくテンポよく話す。",
            is_retort,
        )

    if persona == "usada":
        if is_retort or "でしょ！" in text or "じゃないの" in text:
            return (
                "[exasperated, scolding]",
                "あきれたような鋭いツッコミ口調。テンポよく歯切れのよい胸声できっぱりと言い切る。",
                True,
            )
        if any(w in text for w in ("冷房", "扇風機", "光熱費", "はぁ")):
            return (
                "[soft breathy sigh][weary, exasperated]",
                "少し疲れた素の話し方。肩の力を抜いて現実的なため息を交えつつ話す。",
                False,
            )
        return (
            "[confident, cheerful, animated]",
            "自信にあふれた華やかなお嬢様口調。少し高めの明るいトーンで語尾を優雅に弾ませて話す。",
            False,
        )

    # puchiko
    if any(w in text for w in ("ぷいぷい", "疲れた", "眠い")):
        return (
            "[sleepy, breathy]",
            "眠そうに力が抜けたゆっくりとした話し方。息を多めに含み語尾を柔らかく逃がす。",
            False,
        )
    if any(w in text for w in ("ありがと", "休みなせぇ", "大丈夫")):
        return (
            "[gentle, breathy]",
            "控えめだが温かみのある素直な話し方。柔らかく穏やかに話す。",
            False,
        )
    return (
        "[calm, deadpan]",
        "抑揚を抑えた落ち着いた話し方。ややゆっくりめの一定ペースで力を抜いて淡々と話す。",
        False,
    )


def parse_dialogue_script(script_text: str) -> list[DialogueTurn]:
    turns: list[DialogueTurn] = []
    in_fence = False
    for raw_line in script_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw_line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped or stripped.startswith(("#", "|", "- ", "* ")):
            continue
        match = LINE_LABEL_RE.match(raw_line)
        if not match:
            continue
        label, body = match.group(1).lower(), match.group(2).strip()
        persona = SPEAKER_ALIASES[label]
        normalized = apply_kana_outside_tags(body)
        default_tag, instructions, is_retort = infer_delivery_and_instructions(persona, normalized)
        if LEADING_TAG_RE.match(normalized):
            tagged = normalized
        else:
            tagged = f"{default_tag}{normalized}"
        validate_v5_tags(tagged)
        turns.append(
            DialogueTurn(
                index=len(turns) + 1,
                persona=persona,
                raw_text=body,
                tagged_text=tagged,
                instructions=instructions,
                is_retort=is_retort,
            )
        )
    return turns


def compute_pause_ms(prev_turn: DialogueTurn, next_turn: DialogueTurn) -> int:
    if next_turn.persona == "puchiko":
        return 560
    if prev_turn.persona == "puchiko":
        return 380
    if next_turn.is_retort:
        return 110
    return 260


def scale_pcm16(raw_bytes: bytes, gain_db: float) -> bytes:
    if abs(gain_db) < 1e-6:
        return raw_bytes
    factor = math.pow(10.0, gain_db / 20.0)
    samples = array.array("h")
    samples.frombytes(raw_bytes)
    if sys.byteorder != "little":
        samples.byteswap()
    for i, val in enumerate(samples):
        scaled = int(round(val * factor))
        if scaled > 32767:
            scaled = 32767
        elif scaled < -32768:
            scaled = -32768
        samples[i] = scaled
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


def concat_wavs_with_pauses(
    segments: list[tuple[DialogueTurn, Path]],
    out_wav: Path,
    apply_gain: bool = True,
) -> dict[str, object]:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    target_rate: int | None = None
    target_channels: int | None = None
    chunks: list[bytes] = []
    timeline: list[dict[str, object]] = []
    cursor_sec = 0.0

    for idx, (turn, seg_path) in enumerate(segments):
        with wave.open(str(seg_path), "rb") as wf:
            rate = wf.getframerate()
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            nframes = wf.getnframes()
            frames = wf.readframes(nframes)
        if sampwidth != 2:
            raise ValueError(f"Expected 16-bit PCM WAV from irodori-cpu, got {sampwidth * 8}-bit in {seg_path}")
        if rate != 48000:
            raise ValueError(f"Expected 48000 Hz WAV segment, got {rate} Hz in {seg_path}")
        if nframes <= 0 or len(frames) == 0:
            raise ValueError(f"Empty 0-frame WAV segment in {seg_path}")
        if target_rate is None:
            target_rate = rate
            target_channels = channels
        elif rate != target_rate or channels != target_channels:
            raise ValueError(
                f"WAV format mismatch in {seg_path}: ({rate}Hz, {channels}ch) vs ({target_rate}Hz, {target_channels}ch)"
            )

        if idx > 0:
            pause_ms = compute_pause_ms(segments[idx - 1][0], turn)
            pause_frames = int(round(target_rate * (pause_ms / 1000.0)))
            chunks.append(b"\x00" * (pause_frames * target_channels * 2))
            cursor_sec += pause_frames / float(target_rate)

        gain = GAIN_DB.get(turn.persona, 0.0) if apply_gain else 0.0
        adjusted = scale_pcm16(frames, gain)
        seg_frames = len(adjusted) // (target_channels * 2)
        seg_dur = seg_frames / float(target_rate)
        chunks.append(adjusted)
        timeline.append(
            {
                "turn": turn.index,
                "persona": turn.persona,
                "start_sec": round(cursor_sec, 3),
                "duration_sec": round(seg_dur, 3),
                "gain_db": gain,
                "tagged_text": turn.tagged_text,
            }
        )
        cursor_sec += seg_dur

    assert target_rate is not None and target_channels is not None
    with wave.open(str(out_wav), "wb") as out_wf:
        out_wf.setnchannels(target_channels)
        out_wf.setsampwidth(2)
        out_wf.setframerate(target_rate)
        for chunk in chunks:
            out_wf.writeframes(chunk)

    return {
        "output_wav": str(out_wav),
        "sample_rate": target_rate,
        "channels": target_channels,
        "total_duration_sec": round(cursor_sec, 3),
        "size_bytes": out_wav.stat().st_size,
        "turns": timeline,
    }


def resolve_irodori_bin(explicit: str | None) -> str:
    if explicit:
        return explicit
    found = shutil.which("irodori-cpu")
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / "irodori-cpu"
    if local_bin.is_file():
        return str(local_bin)
    return "irodori-cpu"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Synthesize DUP-GPT multi-speaker dialogue into a single 48kHz WAV.")
    parser.add_argument("--script", required=True, help="UTF-8 text file containing 'でじこ：' / 'うさだ：' / 'ぷちこ：' lines.")
    parser.add_argument("--voices-dir", required=True, help="Directory containing dejiko.voice.gguf, usada.voice.gguf, puchiko.voice.gguf.")
    parser.add_argument("--out", required=True, help="Output combined WAV file path.")
    parser.add_argument("--model", default="irodori-tts-v5-mf", help="irodori-cpu model name (default: irodori-tts-v5-mf).")
    parser.add_argument("--threads", type=int, default=None, help="CPU threads (use 2 on Muse VM).")
    parser.add_argument("--precision", default="int8", choices=("int8", "bf16", "f32"), help="Compute precision (default: int8).")
    parser.add_argument("--low-memory", action="store_true", help="Pass --low-memory to irodori-cpu.")
    parser.add_argument("--no-gain-balance", action="store_true", help="Disable per-character loudness balancing.")
    parser.add_argument("--keep-parts", default=None, help="Optional directory to keep per-turn WAV files.")
    parser.add_argument("--bin", default=None, help="Path to irodori-cpu binary.")
    parser.add_argument("--dry-run", action="store_true", help="Parse script and print planned commands as JSON without executing.")
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    script_path = Path(args.script)
    if not script_path.is_file():
        print(f"Error: script file not found: {script_path}", file=sys.stderr)
        return 2

    turns = parse_dialogue_script(script_path.read_text(encoding="utf-8"))
    if not turns:
        print("Error: no speaker lines ('でじこ：', 'うさだ：', 'ぷちこ：') found in script.", file=sys.stderr)
        return 2

    voices_dir = Path(args.voices_dir)
    binary = resolve_irodori_bin(args.bin)

    planned: list[dict[str, object]] = []
    for idx, turn in enumerate(turns):
        voice_file = voices_dir / f"{turn.persona}.voice.gguf"
        if not args.dry_run and not voice_file.is_file():
            print(f"Error: missing voice file {voice_file} (run build_dup_voices_cpu.py first).", file=sys.stderr)
            return 2
        pause_before = 0 if idx == 0 else compute_pause_ms(turns[idx - 1], turn)
        planned.append(
            {
                "turn": turn.index,
                "persona": turn.persona,
                "voice_file": str(voice_file),
                "pause_before_ms": pause_before,
                "gain_db": 0.0 if args.no_gain_balance else GAIN_DB[turn.persona],
                "instructions": turn.instructions,
                "tagged_text": turn.tagged_text,
            }
        )

    if args.dry_run:
        print(json.dumps({"dry_run": True, "model": args.model, "turns": planned}, ensure_ascii=False, indent=2))
        return 0

    temp_ctx = tempfile.TemporaryDirectory() if args.keep_parts is None else None
    parts_dir = Path(args.keep_parts) if args.keep_parts is not None else Path(temp_ctx.name)  # type: ignore[union-attr]
    parts_dir.mkdir(parents=True, exist_ok=True)

    try:
        rendered_segments: list[tuple[DialogueTurn, Path]] = []
        for turn in turns:
            seg_wav = parts_dir / f"turn_{turn.index:03d}_{turn.persona}.wav"
            voice_file = voices_dir / f"{turn.persona}.voice.gguf"
            cmd = [
                binary,
                "say",
                args.model,
                "--precision",
                args.precision,
                "--voice",
                str(voice_file),
                "--instructions",
                turn.instructions,
                "--text",
                turn.tagged_text,
                "-o",
                str(seg_wav),
            ]
            if args.threads is not None:
                cmd[3:3] = ["--threads", str(args.threads)]
            if args.low_memory:
                cmd.insert(3, "--low-memory")
            res = subprocess.run(cmd, stdin=subprocess.DEVNULL, check=False)
            if res.returncode != 0:
                raise RuntimeError(f"irodori-cpu failed on turn {turn.index} ({turn.persona}) with code {res.returncode}")
            rendered_segments.append((turn, seg_wav))

        report = concat_wavs_with_pauses(
            rendered_segments,
            Path(args.out),
            apply_gain=not args.no_gain_balance,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
