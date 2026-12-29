#!/usr/bin/env python3
"""Generate Voice Design candidate WAVs and finalize .voice.gguf files for Dejiko, Usada, and Puchiko.

Uses nyosegawa/irodori-cpu (48kHz original decoder) with acoustic-only Voice captions
(zero character/voice-actor proper nouns) so voices remain distinct across the 3 heroines.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

PERSONA_KEYS: tuple[str, ...] = ("dejiko", "usada", "puchiko")


@dataclass(frozen=True)
class VoiceDesignSpec:
    persona: str
    caption_a: str
    caption_b: str
    instructions: str
    ref_text: str
    verify_instructions: str
    verify_text: str
    default_lufs: float


SPECS: dict[str, VoiceDesignSpec] = {
    "dejiko": VoiceDesignSpec(
        persona="dejiko",
        caption_a="張りと明るさのある高めの声の幼い少女。前方で抜ける明瞭な響きを持ち、息漏れが少なく輪郭がはっきりしている。",
        caption_b="甲高く芯のある元気な少女の声。わずかに鼻にかかったシャープな前方共鳴と歯切れのよいアタックを持ち、声量に張りがある。",
        instructions="明るくハキハキと、少し元気で歯切れのよい口調で話す。",
        ref_text="[bright, clear, cheerful]今日はお天気もいいし、そろそろお店のお手伝いを始めるにょ。まずは棚をきれいにして、お客さんをお迎えする準備をするにょ。準備ができたら、すぐに出発だにょ！",
        verify_instructions="明るく元気で少し自信満々な話し方。歯切れよくテンポよく話す。",
        verify_text="[cheerful, confident]やっほーにょ！今日も<emphasis>バッチリ</emphasis>仕切ってやるにょ！",
        default_lufs=-15.5,
    ),
    "usada": VoiceDesignSpec(
        persona="usada",
        caption_a="芯のある澄んだ中〜中高域を持つ、10代半ばの少女の声。幼すぎず大人びすぎない自然な明るさと、胸声の安定した響きがあり、滑らかで明瞭な声質。",
        caption_b="クリアで通りのよい中高域の、15歳前後の少女の声。甲高さや甘ったるさを抑えた凛とした響きと、滑舌のよいハリのある声質で、語尾に自然な艶がある。",
        instructions="自然で明瞭な普段の話し方。感情を過剰に乗せず、一定のテンポではっきり話す。",
        ref_text="[calm, matter-of-fact]今日は少し風が強いけれど、空が晴れていて気持ちがいいね。駅前の通りでお買い物を済ませてから、夕方にはお店の手伝いに戻るつもり。やることはたくさんあるけれど、一つずつ片づけていけば大丈夫。",
        verify_instructions="自信にあふれた華やかなお嬢様口調。少し高めの明るいトーンで、語尾を優雅に弾ませて堂々と話す。",
        verify_text="[confident, cheerful]お待たせいたしましたわ。今日も華麗に段取りを組んであげるわよ。",
        default_lufs=-16.0,
    ),
    "puchiko": VoiceDesignSpec(
        persona="puchiko",
        caption_a="力みの抜けた中〜やや高めの音域を持つ、幼く透明感のある少女の声。甲高さや鋭い倍音がなく、わずかに息を含んだ柔らかく丸い声質。語頭の立ち上がりが穏やかで、落ち着いた静かな響きがある。",
        caption_b="息の成分がうっすら混ざる、繊細で穏やかな幼い少女の声。声域は中〜やや高めだがキンキンせず、耳当たりの優しい軽やかな響き。声圧が控えめで、自然体で力の抜けた透明なトーン。",
        instructions="落ち着いた穏やかな話し方。一定のゆっくりめのペースで、抑揚を抑えて柔らかく語る。",
        ref_text="[calm, gentle]今日は朝から静かな天気ですね。窓の外を見ると、白い雲がゆっくり流れています。[pause][calm, breathy]机の上には温かいお茶と、読みかけの本が置いてあります。急ぐ用事は何もないので、このまま少しだけ休んでから出かけようと思います。",
        verify_instructions="抑揚を抑えた落ち着いた話し方。ややゆっくりめの一定ペースで、力を抜いて淡々と話す。",
        verify_text="[calm, deadpan]店番は落ち着いてるにゅ。急ぐ用事なら早く言え。",
        default_lufs=-18.0,
    ),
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


def parse_seeds(seeds_arg: str | None, count: int) -> list[int]:
    if seeds_arg is not None:
        raw_items = [item.strip() for item in seeds_arg.split(",")]
        if not seeds_arg.strip() or any(not item for item in raw_items):
            raise ValueError("--seeds must be a non-empty comma-separated list of integers")
        try:
            parsed = [int(item) for item in raw_items]
        except ValueError as exc:
            raise ValueError(f"--seeds contains a non-integer value: {seeds_arg!r}") from exc
        if any(s < 0 for s in parsed):
            raise ValueError("--seeds must contain non-negative integers")
        return parsed
    if count <= 0:
        raise ValueError("--count must be a positive integer")
    return list(range(1, count + 1))


def inspect_wav(path: Path, require_48k: bool = True) -> dict[str, float | int]:
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"WAV file is missing or empty: {path}")
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.getnframes()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
    if frames <= 0:
        raise ValueError(f"WAV file has 0 audio frames: {path}")
    if channels not in (1, 2):
        raise ValueError(f"Unsupported channel count {channels} in {path}")
    if sampwidth not in (2, 3, 4):
        raise ValueError(f"Unsupported sample width {sampwidth} bytes in {path}")
    if require_48k and rate != 48000:
        raise ValueError(f"Expected 48000 Hz WAV, got {rate} Hz in {path}")
    duration = frames / float(rate)
    return {
        "sample_rate": rate,
        "channels": channels,
        "sample_width_bytes": sampwidth,
        "frames": frames,
        "duration_sec": round(duration, 2),
        "size_bytes": path.stat().st_size,
    }


def run_cmd(cmd: list[str], dry_run: bool) -> None:
    if dry_run:
        print("DRY-RUN:", json.dumps(cmd, ensure_ascii=False))
        return
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Command exited with status {res.returncode}: {' '.join(cmd)}")


def cmd_candidates(args: argparse.Namespace) -> int:
    if args.model.startswith("irodori-tts-v5-mf"):
        print(
            "Error: irodori-tts-v5-mf does not support --voice-caption. "
            "Use irodori-tts-v5-pdd4 (default) or irodori-tts-v5.",
            file=sys.stderr,
        )
        return 2

    binary = resolve_irodori_bin(args.bin)
    try:
        seeds = parse_seeds(args.seeds, args.count)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    personas = tuple(args.persona) if args.persona else PERSONA_KEYS
    out_root = Path(args.out_dir)

    summary: list[dict[str, object]] = []
    for persona in personas:
        spec = SPECS[persona]
        caption = spec.caption_a if args.variant == "A" else spec.caption_b
        p_dir = out_root / persona
        if not args.dry_run:
            p_dir.mkdir(parents=True, exist_ok=True)
        for seed in seeds:
            wav_path = p_dir / f"candidate-{seed}.wav"
            if wav_path.is_file() and not args.overwrite and not args.dry_run:
                meta = inspect_wav(wav_path)
                summary.append({"persona": persona, "seed": seed, "path": str(wav_path), "reused": True, **meta})
                continue
            cmd = [
                binary,
                "say",
                args.model,
                "--precision",
                args.precision,
                "--voice",
                "none",
                "--voice-caption",
                caption,
                "--instructions",
                spec.instructions,
                "--text",
                spec.ref_text,
                "--seed",
                str(seed),
                "-o",
                str(wav_path),
            ]
            if args.threads is not None:
                cmd[3:3] = ["--threads", str(args.threads)]
            if args.low_memory:
                cmd.insert(3, "--low-memory")
            run_cmd(cmd, dry_run=args.dry_run)
            if not args.dry_run:
                meta = inspect_wav(wav_path)
                summary.append({"persona": persona, "seed": seed, "path": str(wav_path), "reused": False, **meta})
            else:
                summary.append({"persona": persona, "seed": seed, "path": str(wav_path), "dry_run": True})

    print(json.dumps({"action": "candidates", "model": args.model, "variant": args.variant, "items": summary}, ensure_ascii=False, indent=2))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    binary = resolve_irodori_bin(args.bin)
    cand_root = Path(args.candidates_dir)
    voices_root = Path(args.voices_dir)

    seed_map: dict[str, int | None] = {
        "dejiko": args.dejiko_seed,
        "usada": args.usada_seed,
        "puchiko": args.puchiko_seed,
    }
    selected = {k: v for k, v in seed_map.items() if v is not None}
    if not selected:
        print("Error: specify at least one of --dejiko-seed, --usada-seed, --puchiko-seed.", file=sys.stderr)
        return 2

    if not args.dry_run:
        voices_root.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, object]] = []
    notes_lines: list[str] = []
    today = dt.date.today().isoformat()

    for persona, seed in selected.items():
        assert seed is not None
        spec = SPECS[persona]
        src_wav = cand_root / persona / f"candidate-{seed}.wav"
        if not args.dry_run:
            if not src_wav.is_file():
                print(f"Error: Candidate WAV not found: {src_wav}", file=sys.stderr)
                return 2
            inspect_wav(src_wav, require_48k=True)

        voice_out = voices_root / f"{persona}.voice.gguf"
        voice_cmd = [
            binary,
            "voice",
            "--lufs",
            str(spec.default_lufs),
            str(src_wav),
            str(voice_out),
        ]
        run_cmd(voice_cmd, dry_run=args.dry_run)

        rec: dict[str, object] = {
            "persona": persona,
            "seed": seed,
            "source_wav": str(src_wav),
            "voice_gguf": str(voice_out),
            "lufs": spec.default_lufs,
        }
        if not args.dry_run:
            rec["voice_size_bytes"] = voice_out.stat().st_size

        if args.verify:
            verify_wav = voices_root / f"verify_{persona}.wav"
            say_cmd = [
                binary,
                "say",
                args.verify_model,
                "--precision",
                args.precision,
                "--voice",
                str(voice_out),
                "--instructions",
                spec.verify_instructions,
                "--text",
                spec.verify_text,
                "--seed",
                "1",
                "-o",
                str(verify_wav),
            ]
            if args.threads is not None:
                say_cmd[3:3] = ["--threads", str(args.threads)]
            if args.low_memory:
                say_cmd.insert(3, "--low-memory")
            run_cmd(say_cmd, dry_run=args.dry_run)
            rec["verify_wav"] = str(verify_wav)
            if not args.dry_run:
                rec["verify_wav_meta"] = inspect_wav(verify_wav)

        results.append(rec)
        notes_lines.append(
            f"- `{persona}.voice.gguf` ({today}): generated via Voice Design (`candidate-{seed}.wav`, target `{spec.default_lufs} LUFS`, 48kHz)"
        )

    if not args.dry_run and notes_lines:
        notes_path = voices_root / "notes.md"
        header = "# Registered DUP Voices\n\n" if not notes_path.is_file() else ""
        with notes_path.open("a", encoding="utf-8", newline="\n") as fh:
            if header:
                fh.write(header)
            fh.write("\n".join(notes_lines) + "\n")

    print(json.dumps({"action": "finalize", "voices": results}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build and register Dejiko, Usada, and Puchiko .voice.gguf files with irodori-cpu.")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_cand = sub.add_parser("candidates", help="Generate 48kHz candidate WAVs from acoustic Voice captions.")
    p_cand.add_argument("--out-dir", required=True, help="Directory to store candidate WAVs per persona.")
    p_cand.add_argument("--persona", action="append", choices=PERSONA_KEYS, help="Limit to specific persona(s).")
    p_cand.add_argument("--model", default="irodori-tts-v5-pdd4", help="Voice-caption capable model (default: irodori-tts-v5-pdd4; or irodori-tts-v5).")
    p_cand.add_argument("--variant", choices=("A", "B"), default="A", help="Voice caption variant A (standard) or B (alt timbre).")
    p_cand.add_argument("--count", type=int, default=5, help="Number of candidate seeds starting from 1 (default: 5).")
    p_cand.add_argument("--seeds", default=None, help="Explicit comma-separated seeds (e.g. 6,7,8,9,10).")
    p_cand.add_argument("--threads", type=int, default=None, help="CPU threads (use 2 on Muse VM).")
    p_cand.add_argument("--precision", default="int8", choices=("int8", "bf16", "f32"), help="Compute precision (default: int8).")
    p_cand.add_argument("--low-memory", action="store_true", help="Pass --low-memory to irodori-cpu.")
    p_cand.add_argument("--overwrite", action="store_true", help="Regenerate even if candidate WAV already exists.")
    p_cand.add_argument("--bin", default=None, help="Path to irodori-cpu binary.")
    p_cand.add_argument("--dry-run", action="store_true", help="Print commands without executing.")

    p_fin = sub.add_parser("finalize", help="Convert chosen candidate WAVs into .voice.gguf files.")
    p_fin.add_argument("--candidates-dir", required=True, help="Directory created by 'candidates'.")
    p_fin.add_argument("--voices-dir", required=True, help="Output directory for <persona>.voice.gguf and notes.md.")
    p_fin.add_argument("--dejiko-seed", type=int, default=None, help="Chosen candidate seed for Dejiko.")
    p_fin.add_argument("--usada-seed", type=int, default=None, help="Chosen candidate seed for Usada.")
    p_fin.add_argument("--puchiko-seed", type=int, default=None, help="Chosen candidate seed for Puchiko.")
    p_fin.add_argument("--verify", action="store_true", help="Synthesize a short verification WAV for each finalized voice.")
    p_fin.add_argument("--verify-model", default="irodori-tts-v5-mf", help="Model for verification synthesis (default: irodori-tts-v5-mf).")
    p_fin.add_argument("--threads", type=int, default=None, help="CPU threads (use 2 on Muse VM).")
    p_fin.add_argument("--precision", default="int8", choices=("int8", "bf16", "f32"), help="Compute precision.")
    p_fin.add_argument("--low-memory", action="store_true", help="Pass --low-memory to irodori-cpu.")
    p_fin.add_argument("--bin", default=None, help="Path to irodori-cpu binary.")
    p_fin.add_argument("--dry-run", action="store_true", help="Print commands without executing.")

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.subcmd == "candidates":
        return cmd_candidates(args)
    return cmd_finalize(args)


if __name__ == "__main__":
    raise SystemExit(main())
