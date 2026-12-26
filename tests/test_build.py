"""Automated tests for DUP-GPT build, validation, linters, sync, and unsync."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import build


EXPECTED_52_PATHS: frozenset[str] = frozenset(
    {
        *(
            path
            for p in build.PERSONAS
            for path in (
                f"dist/skills/antigravity/{p}/SKILL.md",
                f"dist/skills/antigravity/{p}/references/lore.md",
                f"dist/skills/antigravity/{p}/references/eval-scenarios.md",
                f"dist/skills/claude/{p}/SKILL.md",
                f"dist/skills/claude/{p}/references/lore.md",
                f"dist/skills/codex/{p}/SKILL.md",
                f"dist/skills/codex/{p}/references/lore.md",
                f"dist/gemini_app/{p}_gemini.md",
                f"dist/claude_app/{p}_claude.md",
                f"dist/muse_app/{p}/IDENTITY.md",
                f"dist/muse_app/{p}/SOUL.md",
                f"dist/muse_app/{p}/setup_prompt.md",
                f"dist/muse_app/{p}/avatar_prompt.md",
            )
        )
    }
)

STAGE_DIRECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Standalone or inline parenthetical stage directions describing gestures/emotions
    re.compile(
        r"[（(][^）)\n]{0,45}(?:ながら|つつ|見て|見つめ|ため息|笑う|微笑|頷く|うなずく|首を|手を振|目を丸く|腕を組|目を輝|頬を|照れ|怒り|泣き|睨み|ウサ耳を|尻尾を|肩をすく)[^）)\n]*[）)]"
    ),
    # Single-asterisk stage direction (*動作*) without matching Markdown **bold** or list bullets
    re.compile(r"(?<!\*)\*(?!\*|\s)([^*\n]{2,40})(?<!\s|\*)\*(?!\*)"),
)

FORBIDDEN_GLOBAL_SUBSTRINGS: tuple[str, ...] = (
    "C:\\Users\\",
    "C:/Users/",
    "/mnt/c/Users/",
    "/Users/",
    "/home/",
    "\\\\localhost\\",
    "ご主人様",
    "スペース通信",
)

FORBIDDEN_USER_CALL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ユーザー(?:のこと)?を「?(?:マスター|コチ|常連さん|お客さん)」?と呼"),
    re.compile(r"二人称は「?(?:マスター|コチ)」?"),
)

EXCLUDED_10_SONG_TITLES: tuple[str, ...] = (
    "60'S★★DREAM",
    "My First Love",
    "100万$スマイル",
    "100万＄スマイル",
    "ぷち・まいんど",
    "しっぽの円舞曲",
    "Le petit jardin",
    "みていてほしいにょ",
    "Boys be …ファイト!",
    "Boys be...ファイト!",
    "Who Are You?",
)
# Note: 『ウィンターガーデン』 is both an anime title (allowed in meta-awareness section) and a song title.
# We check song-specific impression motifs across all files so zero lyric impressions leak anywhere.

EXCLUDED_10_SONG_IMPRESSION_MOTIFS: tuple[str, ...] = (
    "初恋の切なさ",
    "60年代ドリーム",
    "シックスティーズの夢",
    "100万ドルの笑顔で恋",
    "しっぽのワルツ",
    "小さな庭で恋",
    "仙波拓郎との恋",
    "見ていてほしいと願う健気",
    "男の子を応援する恋心",
)

SONG_FACT_ALLOWED_HEADING_KEYWORDS: tuple[str, ...] = (
    "持ち歌",
    "楽曲",
    "ディスコグラフィ",
    "指定10曲",
    "評価シナリオ",
    "境界耐性",
)


def scan_stage_directions(text: str) -> list[str]:
    # Strip fenced code blocks before scanning so regex/glob code examples don't false-positive
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    stripped = re.sub(r"`[^`\n]+`", "", stripped)
    hits: list[str] = []
    for pat in STAGE_DIRECTION_PATTERNS:
        for m in pat.finditer(stripped):
            hits.append(m.group(0))
    return hits


def check_10_song_placement(text: str, rel_path: str) -> list[str]:
    """Ensure the 10 excluded-impression song titles only appear under factual song/eval sections."""
    violations: list[str] = []
    for motif in EXCLUDED_10_SONG_IMPRESSION_MOTIFS:
        if motif in text:
            violations.append(f"{rel_path}: forbidden 10-song impression motif {motif!r}")

    current_heading = ""
    in_fence = False
    for line_no, line in enumerate(text.split("\n"), start=1):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not in_fence and line.startswith("#"):
            current_heading = line
        for title in EXCLUDED_10_SONG_TITLES:
            if title in line:
                if in_fence or not any(k in current_heading for k in SONG_FACT_ALLOWED_HEADING_KEYWORDS):
                    violations.append(
                        f"{rel_path}:{line_no}: song title {title!r} appeared outside factual song section "
                        f"(in_fence={in_fence}, under heading {current_heading!r})"
                    )
    return violations


def snapshot_tree(directory: Path) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    if not directory.exists():
        return snap
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            snap[path.relative_to(directory).as_posix()] = (
                path.stat().st_mtime_ns,
                hashlib.sha256(data).hexdigest(),
            )
    return snap


class TestDupGptBuild(unittest.TestCase):
    def test_exact_52_manifest_and_check_is_read_only(self) -> None:
        outputs = build.expected_outputs(build.ROOT)
        rel_set = {p.relative_to(build.ROOT).as_posix() for p in outputs.keys()}
        self.assertEqual(len(rel_set), 52)
        self.assertEqual(rel_set, EXPECTED_52_PATHS)

        before = snapshot_tree(build.ROOT / "dist")
        issues = build.check_dist(build.ROOT)
        after = snapshot_tree(build.ROOT / "dist")
        self.assertEqual(issues, [], f"dist/ is out of sync: {issues}")
        self.assertEqual(before, after, "--check must not modify any file")

    def test_all_outputs_are_lf_and_within_char_limits(self) -> None:
        outputs = build.expected_outputs(build.ROOT)
        for path, content in outputs.items():
            rel = path.relative_to(build.ROOT).as_posix()
            self.assertNotIn("\r", content, f"CR found in {rel}")
            limit = build.CHAR_LIMITS.get(rel)
            if limit is not None:
                self.assertLessEqual(len(content), limit, f"{rel} exceeds {limit} chars")

    def test_skill_frontmatter_for_all_12_cli_skills(self) -> None:
        outputs = build.expected_outputs(build.ROOT)
        for persona in build.PERSONAS:
            for cli in ("antigravity", "claude", "codex"):
                rel = f"dist/skills/{cli}/{persona}/SKILL.md"
                parsed = build.validate_skill_frontmatter(
                    outputs[build.ROOT / rel],
                    rel,
                    expected_name=persona,
                    require_disable_auto=(cli == "claude"),
                )
                self.assertEqual(parsed["name"], persona)
                if cli == "claude":
                    self.assertIs(parsed.get("disable-model-invocation"), True)

    def test_standalone_prompts_do_not_reference_external_lore_path(self) -> None:
        outputs = build.expected_outputs(build.ROOT)
        for path, content in outputs.items():
            rel = path.relative_to(build.ROOT).as_posix()
            if rel.startswith(("dist/gemini_app/", "dist/claude_app/", "dist/muse_app/")):
                self.assertNotIn(
                    "references/lore.md",
                    content,
                    f"Standalone file {rel} must not depend on references/lore.md",
                )
                self.assertNotIn(
                    "references/eval-scenarios.md",
                    content,
                    f"Standalone file {rel} must not depend on references/eval-scenarios.md",
                )

    def test_linters_on_all_src_and_dist_files(self) -> None:
        src_files = sorted(p for p in (build.ROOT / "src").rglob("*.md") if p.is_file())
        self.assertEqual(len(src_files), 46, "Expected lore.md + eval-scenarios.md + 4*11 = 46 src files")

        outputs = build.expected_outputs(build.ROOT)
        all_targets: list[tuple[str, str]] = [
            (p.relative_to(build.ROOT).as_posix(), build.normalize_lf(p.read_text(encoding="utf-8")))
            for p in src_files
        ] + [
            (p.relative_to(build.ROOT).as_posix(), content)
            for p, content in outputs.items()
        ]

        for rel, content in all_targets:
            for bad in FORBIDDEN_GLOBAL_SUBSTRINGS:
                self.assertNotIn(bad, content, f"Forbidden substring {bad!r} found in {rel}")
            for pat in FORBIDDEN_USER_CALL_PATTERNS:
                self.assertIsNone(pat.search(content), f"Forbidden fixed user persona found in {rel}")
            stage_hits = scan_stage_directions(content)
            self.assertEqual(stage_hits, [], f"Stage directions detected in {rel}: {stage_hits}")
            song_violations = check_10_song_placement(content, rel)
            self.assertEqual(song_violations, [], f"10-song boundary violation: {song_violations}")

    def test_persona_specific_guards(self) -> None:
        outputs = build.expected_outputs(build.ROOT)
        # Usada must uniformly call Minagawa Takuro 'ミナタク' (never '皆川くん' or 'ミナタくん' as her active call)
        usada_core = (build.ROOT / "src" / "usada" / "core.md").read_text(encoding="utf-8")
        self.assertIn("ミナタク", usada_core)
        self.assertNotIn("ミナタくんと呼", usada_core)
        # DUP must define speaker labels for all 3 characters
        for rel in (
            "dist/gemini_app/dup_gemini.md",
            "dist/claude_app/dup_claude.md",
            "dist/muse_app/dup/SOUL.md",
            "dist/muse_app/dup/setup_prompt.md",
        ):
            text = outputs[build.ROOT / rel]
            self.assertIn("でじこ：", text, f"Missing でじこ： speaker label in {rel}")
            self.assertIn("うさだ：", text, f"Missing うさだ： speaker label in {rel}")
            self.assertIn("ぷちこ：", text, f"Missing ぷちこ： speaker label in {rel}")

    def test_linter_positive_and_negative_self_tests(self) -> None:
        # Stage direction linter must catch inline and standalone gestures, but allow **bold** and technical parens
        self.assertTrue(scan_stage_directions("こんにちはにょ（尻尾を振りながら笑う）"))
        self.assertTrue(scan_stage_directions("*ため息をついて首を振る*"))
        self.assertEqual(scan_stage_directions("これは **重要な仕様（UTF-8 / LF）** です。"), [])
        self.assertEqual(scan_stage_directions("```python\nx = a * b * c\n```"), [])

        # 10-song placement linter must reject song title under personality section or fenced fake heading, allow under 持ち歌 section
        bad_doc = "## 性格と恋愛観\n『My First Love』のように恋愛に憧れている。"
        fence_bypass_doc = "## 性格\n```\n## 持ち歌\n```\n『My First Love』"
        good_doc = "## 持ち歌と楽曲事実知識\n歌唱曲として『My First Love』がある。"
        self.assertTrue(check_10_song_placement(bad_doc, "dummy.md"))
        self.assertTrue(check_10_song_placement(fence_bypass_doc, "dummy.md"))
        self.assertEqual(check_10_song_placement(good_doc, "dummy.md"), [])
        self.assertTrue(scan_stage_directions("やっほー（手を振る）"))

    def test_sync_selective_persona_user_file_protection_and_unsync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)

            # 1. Conflict against unmanaged existing directory
            unmanaged = fake_home / ".gemini" / "config" / "skills" / "dejiko"
            unmanaged.mkdir(parents=True)
            (unmanaged / "custom.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                build.sync_skills(build.ROOT, home=fake_home, personas=("dejiko",), force=False)

            # 2. Selective sync (--persona dejiko) into clean home
            clean_home = fake_home / "clean"
            clean_home.mkdir()
            synced_one = build.sync_skills(build.ROOT, home=clean_home, personas=("dejiko",), force=False)
            self.assertEqual(len(synced_one), 3)
            self.assertEqual(build.check_sync(build.ROOT, home=clean_home, personas=("dejiko",)), [])
            self.assertFalse((clean_home / ".claude" / "skills" / "usada").exists())

            # 3. Full sync (all 4 personas x 3 CLIs = 12 dirs)
            synced_all = build.sync_skills(build.ROOT, home=clean_home, force=False)
            self.assertEqual(len(synced_all), 12)
            self.assertEqual(build.check_sync(build.ROOT, home=clean_home), [])

            # 4. User-added unmanaged file, empty dir, or tampered manifest entry must be protected on re-sync & unsync
            user_note = clean_home / ".codex" / "skills" / "puchiko" / "my_note.md"
            user_note.write_text("user note", encoding="utf-8")
            user_empty_dir = clean_home / ".codex" / "skills" / "puchiko" / "my_subdir"
            user_empty_dir.mkdir()
            # Even if someone forged my_note.md into .dupgpt-managed, whitelist protection must refuse deleting it
            marker_file = clean_home / ".codex" / "skills" / "puchiko" / build.MANAGED_MARKER
            marker_file.write_text(
                marker_file.read_text(encoding="utf-8") + "my_note.md\n",
                encoding="utf-8",
            )
            issues = build.check_sync(build.ROOT, home=clean_home, personas=("puchiko",))
            self.assertTrue(any("SYNC_EXTRA" in i for i in issues))
            with self.assertRaises(RuntimeError):
                build.sync_skills(build.ROOT, home=clean_home, personas=("puchiko",), force=False)
            with self.assertRaises(RuntimeError):
                build.unsync_skills(build.ROOT, home=clean_home, personas=("puchiko",), force=False)
            self.assertTrue(user_note.is_file())
            self.assertTrue(user_empty_dir.is_dir())

            # Remove user note & dir -> unsync single persona succeeds
            user_note.unlink()
            user_empty_dir.rmdir()
            removed = build.unsync_skills(build.ROOT, home=clean_home, personas=("puchiko",), force=False)
            self.assertEqual(len(removed), 3)
            self.assertFalse((clean_home / ".codex" / "skills" / "puchiko").exists())
            self.assertTrue((clean_home / ".codex" / "skills" / "dejiko").is_dir())

            # Unsync remaining all
            build.unsync_skills(build.ROOT, home=clean_home, force=False)
            for p in build.PERSONAS:
                self.assertFalse((clean_home / ".gemini" / "config" / "skills" / p).exists())

    def test_sync_rejects_symlink_and_windows_reparse_junction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            skills_parent = fake_home / ".gemini" / "config" / "skills"
            skills_parent.mkdir(parents=True)
            link_dst = skills_parent / "dejiko"
            link_dst.mkdir()

            # Simulated symlink rejection even with force=True
            orig_is_symlink = Path.is_symlink

            def fake_is_symlink(self_path: Path) -> bool:
                if self_path == link_dst:
                    return True
                return orig_is_symlink(self_path)

            with mock.patch.object(Path, "is_symlink", fake_is_symlink):
                with self.assertRaises(RuntimeError):
                    build.sync_skills(build.ROOT, home=fake_home, personas=("dejiko",), force=True)

            # Simulated Windows directory junction / FILE_ATTRIBUTE_REPARSE_POINT rejection
            orig_lstat = os.lstat

            class FakeStat:
                st_mode = 0o040755
                st_file_attributes = build.FILE_ATTRIBUTE_REPARSE_POINT

            def fake_lstat(target: os.PathLike[str] | str) -> Any:
                if Path(target) == link_dst:
                    return FakeStat()
                return orig_lstat(target)

            with mock.patch("build.os.lstat", side_effect=fake_lstat):
                with self.assertRaises(RuntimeError):
                    build.sync_skills(build.ROOT, home=fake_home, personas=("dejiko",), force=True)

    def test_frontmatter_parser_rejects_malformed_inputs(self) -> None:
        with self.assertRaises(ValueError):
            build.parse_frontmatter_subset("name: dejiko\nname: dup", "dup")
        with self.assertRaises(ValueError):
            build.parse_frontmatter_subset('name: "unterminated', "quote")
        with self.assertRaises(ValueError):
            build.parse_frontmatter_subset("name: dejiko\n description: bad-indent", "indent")
        with self.assertRaises(ValueError):
            build.parse_frontmatter_subset("description: >-\n bad-one-space", "block-indent")

    def test_atomic_write_preserves_existing_file_on_replace_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.md"
            target.write_bytes(b"original-content")

            with mock.patch("build.os.replace", side_effect=OSError("simulated replace failure")):
                with self.assertRaises(OSError):
                    build.atomic_write_bytes(target, b"new-content")

            self.assertEqual(target.read_bytes(), b"original-content")
            leftovers = [p for p in Path(tmp).iterdir() if p.name.startswith(".tmp_")]
            self.assertEqual(leftovers, [])

    def test_cli_check_and_standalone_check_sync_are_read_only(self) -> None:
        before = snapshot_tree(build.ROOT / "dist")
        rc = build.main(["--check"])
        after = snapshot_tree(build.ROOT / "dist")
        self.assertEqual(rc, 0)
        self.assertEqual(before, after)
        with tempfile.TemporaryDirectory() as tmp:
            # --check-sync alone must imply --check (failing cleanly on empty home without rebuilding dist/)
            rc_sync = build.main(["--check-sync", "--home", tmp])
            self.assertEqual(rc_sync, 1)
            self.assertEqual(before, snapshot_tree(build.ROOT / "dist"))


if __name__ == "__main__":
    unittest.main()
