#!/usr/bin/env python3
"""DUP-GPT build, validation, global skill sync, and unsync script (stdlib only).

Usage:
    python -X utf8 build.py                              Generate dist/ (83 files) and validate.
    python -X utf8 build.py --check                      Read-only check of dist/ against src/.
    python -X utf8 build.py --check --check-sync         Also verify synced global skill dirs.
    python -X utf8 build.py --sync [--persona ID]        Generate dist/ and safely sync global skills.
    python -X utf8 build.py --unsync [--persona ID]      Safely remove managed global skills.
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SRC_DIR = ROOT / "src"
DIST_DIR = ROOT / "dist"

PERSONAS: tuple[str, ...] = ("dejiko", "usada", "puchiko", "dup", "gema")
TTS_SKILL_ID = "dup-irodori-tts"
SYNC_TARGETS: tuple[str, ...] = (*PERSONAS, TTS_SKILL_ID)
MANAGED_MARKER = ".dupgpt-managed"
MANAGED_HEADER = "# Managed by DUP-GPT build.py --sync"

FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", re.DOTALL)
SINGLE_LINE_KV_RE = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")
LIST_ITEM_RE = re.compile(r"^\s+-\s+(.+)$")

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

PERSONA_SRC_FILES: tuple[str, ...] = (
    "core.md",
    "modeling_muse.md",
    "diff_antigravity.md",
    "diff_claude_skill.md",
    "diff_claude_app.md",
    "diff_codex.md",
    "diff_gemini_app.md",
    "muse_identity.md",
    "muse_soul_diff.md",
    "muse_setup_prompt.md",
    "muse_avatar_prompt.md",
)

TTS_SKILL_SRC_FILES: tuple[str, ...] = (
    "SKILL_body.md",
    "references/voice-design-profiles.md",
    "references/cpu-voice-gguf-guide.md",
    "references/gpu-training-lora-si-guide.md",
    "scripts/build_dup_voices_cpu.py",
    "scripts/render_dup_dialogue.py",
)

SKILL_CLI_TARGETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("antigravity", (".gemini", "config", "skills")),
    ("claude", (".claude", "skills")),
)


def build_char_limits() -> dict[str, int]:
    limits: dict[str, int] = {}
    for persona in PERSONAS:
        limits[f"dist/skills/antigravity/{persona}/SKILL.md"] = 16000
        limits[f"dist/skills/claude/{persona}/SKILL.md"] = 16000
        limits[f"dist/skills/codex/{persona}/SKILL.md"] = 16000
        limits[f"dist/gemini_app/{persona}_gemini.md"] = 16000
        limits[f"dist/claude_app/{persona}_claude.md"] = 16000
        limits[f"dist/muse_app/{persona}/IDENTITY.md"] = 2000
        limits[f"dist/muse_app/{persona}/SOUL.md"] = 16000
        limits[f"dist/muse_app/{persona}/setup_prompt.md"] = 16000
        limits[f"dist/muse_app/{persona}/avatar_prompt.md"] = 16000
    for cli in ("antigravity", "claude", "codex"):
        limits[f"dist/skills/{cli}/{TTS_SKILL_ID}/SKILL.md"] = 16000
    return limits


CHAR_LIMITS: dict[str, int] = build_char_limits()


def normalize_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_frontmatter_subset(raw_yaml: str, label: str) -> dict[str, Any]:
    """Parse strict YAML frontmatter subset (key: value, >-/|, and - list)."""
    lines = normalize_lf(raw_yaml).split("\n")
    parsed: dict[str, Any] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line[0].isspace():
            raise ValueError(f"{label}: unexpected indentation at line {i + 1}: {line!r}")
        match = SINGLE_LINE_KV_RE.match(line)
        if not match:
            raise ValueError(f"{label}: unsupported frontmatter line {i + 1}: {line!r}")
        key, val = match.group(1), match.group(2).strip()
        if key in parsed:
            raise ValueError(f"{label}: duplicate frontmatter key {key!r}")
        if val in (">-", "|", ">", "|-"):
            block_lines: list[str] = []
            i += 1
            while i < len(lines):
                cur = lines[i]
                if not cur.strip():
                    block_lines.append("")
                    i += 1
                    continue
                if cur.startswith("  "):
                    block_lines.append(cur[2:])
                    i += 1
                    continue
                if cur[0].isspace():
                    raise ValueError(
                        f"{label}: invalid block indentation at line {i + 1}: {cur!r}"
                    )
                break
            if not any(b.strip() for b in block_lines):
                raise ValueError(f"{label}: empty block scalar for key {key!r}")
            parsed[key] = "\n".join(block_lines).strip()
            continue
        if val == "":
            items: list[str] = []
            i += 1
            while i < len(lines):
                cur = lines[i]
                if not cur.strip():
                    i += 1
                    continue
                item_match = LIST_ITEM_RE.match(cur)
                if item_match:
                    items.append(item_match.group(1).strip())
                    i += 1
                    continue
                if cur[0].isspace():
                    raise ValueError(
                        f"{label}: invalid list indentation at line {i + 1}: {cur!r}"
                    )
                break
            if not items:
                raise ValueError(f"{label}: empty value/list for key {key!r}")
            parsed[key] = items
            continue
        if (val.startswith('"') or val.endswith('"')) and not (
            len(val) >= 2 and val.startswith('"') and val.endswith('"')
        ):
            raise ValueError(f"{label}: unmatched double quote for key {key!r}: {val!r}")
        if (val.startswith("'") or val.endswith("'")) and not (
            len(val) >= 2 and val.startswith("'") and val.endswith("'")
        ):
            raise ValueError(f"{label}: unmatched single quote for key {key!r}: {val!r}")
        if val.lower() == "true":
            parsed[key] = True
        elif val.lower() == "false":
            parsed[key] = False
        else:
            parsed[key] = (
                val[1:-1]
                if (len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'))
                else val
            )
        i += 1
    return parsed


def split_frontmatter(text: str, label: str) -> tuple[str, dict[str, Any], str]:
    match = FRONTMATTER_RE.match(normalize_lf(text))
    if not match:
        raise ValueError(f"{label}: missing YAML frontmatter block")
    raw_fm = match.group(1).rstrip()
    parsed = parse_frontmatter_subset(raw_fm, label)
    body = match.group(2).strip()
    return raw_fm, parsed, body


def validate_skill_frontmatter(
    text: str,
    label: str,
    expected_name: str | None = None,
    require_disable_auto: bool = False,
) -> dict[str, Any]:
    _, parsed, body = split_frontmatter(text, label)
    name = parsed.get("name")
    desc = parsed.get("description")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]+", name):
        raise ValueError(f"{label}: invalid skill name {name!r}")
    if expected_name is not None and name != expected_name:
        raise ValueError(f"{label}: skill name {name!r} does not match expected {expected_name!r}")
    if not isinstance(desc, str) or len(desc.strip()) < 20:
        raise ValueError(f"{label}: description must be at least 20 characters")
    if "自動発動" not in desc:
        raise ValueError(f"{label}: description must explicitly mention non-auto-invocation ('自動発動')")
    if require_disable_auto and parsed.get("disable-model-invocation") is not True:
        raise ValueError(f"{label}: Claude skill must set 'disable-model-invocation: true'")
    if not body:
        raise ValueError(f"{label}: empty body")
    return parsed


def read_src(base_dir: Path, filename: str) -> str:
    path = base_dir / filename
    if not path.is_file():
        raise FileNotFoundError(f"Missing source file: {path}")
    return normalize_lf(path.read_text(encoding="utf-8")).strip()


def compose_skill(
    diff_text: str,
    core: str,
    modeling: str,
    label: str,
    expected_name: str,
    require_disable_auto: bool = False,
) -> str:
    raw_fm, _, diff_body = split_frontmatter(diff_text, label)
    parts = [f"---\n{raw_fm}\n---", core, modeling]
    if diff_body:
        parts.append(diff_body)
    composed = "\n\n".join(parts) + "\n"
    validate_skill_frontmatter(
        composed,
        label,
        expected_name=expected_name,
        require_disable_auto=require_disable_auto,
    )
    return composed


def compose_tts_skill(raw_skill_doc: str, label: str, require_disable_auto: bool = False) -> str:
    raw_fm, _, body = split_frontmatter(raw_skill_doc, label)
    fm_lines = raw_fm.split("\n")
    if require_disable_auto and not any(line.startswith("disable-model-invocation:") for line in fm_lines):
        insert_at = 1 if fm_lines and fm_lines[0].startswith("name:") else 0
        fm_lines.insert(insert_at, "disable-model-invocation: true")
    fm_joined = "\n".join(fm_lines)
    composed = f"---\n{fm_joined}\n---\n\n{body}\n"
    validate_skill_frontmatter(
        composed,
        label,
        expected_name=TTS_SKILL_ID,
        require_disable_auto=require_disable_auto,
    )
    return composed


def expected_outputs(root: Path = ROOT) -> dict[Path, str]:
    src_dir = root / "src"
    lore = read_src(src_dir, "lore.md") + "\n"
    eval_scenarios = read_src(src_dir, "eval-scenarios.md") + "\n"

    outputs: dict[str, str] = {}

    for persona in PERSONAS:
        p_dir = src_dir / persona
        for fname in PERSONA_SRC_FILES:
            if not (p_dir / fname).is_file():
                raise FileNotFoundError(f"Missing persona source file: {p_dir / fname}")

        core = read_src(p_dir, "core.md")
        modeling = read_src(p_dir, "modeling_muse.md")
        diff_agy = read_src(p_dir, "diff_antigravity.md")
        diff_claude_skill = read_src(p_dir, "diff_claude_skill.md")
        diff_claude_app = read_src(p_dir, "diff_claude_app.md")
        diff_codex = read_src(p_dir, "diff_codex.md")
        diff_gemini = read_src(p_dir, "diff_gemini_app.md")

        muse_identity = read_src(p_dir, "muse_identity.md") + "\n"
        muse_soul_diff = read_src(p_dir, "muse_soul_diff.md")
        muse_setup = read_src(p_dir, "muse_setup_prompt.md") + "\n"
        muse_avatar = read_src(p_dir, "muse_avatar_prompt.md") + "\n"

        agy_rel = f"dist/skills/antigravity/{persona}/SKILL.md"
        claude_rel = f"dist/skills/claude/{persona}/SKILL.md"
        codex_rel = f"dist/skills/codex/{persona}/SKILL.md"

        outputs[agy_rel] = compose_skill(
            diff_agy, core, modeling, agy_rel, expected_name=persona
        )
        outputs[f"dist/skills/antigravity/{persona}/references/lore.md"] = lore
        outputs[f"dist/skills/antigravity/{persona}/references/eval-scenarios.md"] = eval_scenarios

        outputs[claude_rel] = compose_skill(
            diff_claude_skill,
            core,
            modeling,
            claude_rel,
            expected_name=persona,
            require_disable_auto=True,
        )
        outputs[f"dist/skills/claude/{persona}/references/lore.md"] = lore

        outputs[codex_rel] = compose_skill(
            diff_codex, core, modeling, codex_rel, expected_name=persona
        )
        outputs[f"dist/skills/codex/{persona}/references/lore.md"] = lore

        outputs[f"dist/gemini_app/{persona}_gemini.md"] = (
            "\n\n".join(p for p in (core, modeling, diff_gemini) if p) + "\n"
        )
        outputs[f"dist/claude_app/{persona}_claude.md"] = (
            "\n\n".join(p for p in (core, modeling, diff_claude_app) if p) + "\n"
        )

        outputs[f"dist/muse_app/{persona}/IDENTITY.md"] = muse_identity
        outputs[f"dist/muse_app/{persona}/SOUL.md"] = (
            "\n\n".join(p for p in (core, modeling, muse_soul_diff) if p) + "\n"
        )
        outputs[f"dist/muse_app/{persona}/setup_prompt.md"] = muse_setup
        outputs[f"dist/muse_app/{persona}/avatar_prompt.md"] = muse_avatar

    tts_src_dir = src_dir / "dup_irodori_tts"
    for rel_name in TTS_SKILL_SRC_FILES:
        if not (tts_src_dir / rel_name).is_file():
            raise FileNotFoundError(f"Missing TTS skill source file: {tts_src_dir / rel_name}")

    tts_skill_raw = read_src(tts_src_dir, "SKILL_body.md")
    tts_extra_files = {
        rel_name: read_src(tts_src_dir, rel_name) + "\n"
        for rel_name in TTS_SKILL_SRC_FILES
        if rel_name != "SKILL_body.md"
    }
    for cli in ("antigravity", "claude", "codex"):
        tts_skill_rel = f"dist/skills/{cli}/{TTS_SKILL_ID}/SKILL.md"
        outputs[tts_skill_rel] = compose_tts_skill(
            tts_skill_raw,
            tts_skill_rel,
            require_disable_auto=(cli == "claude"),
        )
        for extra_rel, extra_content in tts_extra_files.items():
            outputs[f"dist/skills/{cli}/{TTS_SKILL_ID}/{extra_rel}"] = extra_content

    for rel, content in outputs.items():
        if "\r" in content:
            raise ValueError(f"{rel}: CR character detected after normalization")
        limit = CHAR_LIMITS.get(rel)
        if limit is not None and len(content) > limit:
            raise ValueError(f"{rel}: length {len(content)} exceeds limit {limit}")

    return {root / rel: content for rel, content in outputs.items()}


def replace_with_retry(src: Path, dst: Path, retries: int = 4, delay_sec: float = 0.05) -> None:
    last_err: OSError | None = None
    for attempt in range(retries + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            last_err = exc
            if attempt == retries:
                raise
            time.sleep(delay_sec * (attempt + 1))
    if last_err is not None:
        raise last_err


def atomic_write_bytes(path: Path, data: bytes, base_bound: Path | None = None) -> None:
    if base_bound is not None:
        reject_links_in_target(path, base_bound)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        replace_with_retry(tmp_path, path)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def build_dist(root: Path = ROOT) -> list[Path]:
    dist_dir = root / "dist"
    reject_links_in_target(dist_dir, root)
    outputs = expected_outputs(root)
    written: list[Path] = []
    for path, content in outputs.items():
        atomic_write_bytes(path, content.encode("utf-8"), base_bound=root)
        written.append(path)
    expected_set = set(outputs.keys())
    if dist_dir.is_dir():
        for existing in sorted(dist_dir.rglob("*"), reverse=True):
            if is_link_or_reparse_point(existing):
                raise RuntimeError(f"Conflict: link/junction inside dist/ is not allowed: {existing}")
            if existing.is_file() and existing not in expected_set:
                existing.unlink()
            elif existing.is_dir() and not any(existing.iterdir()):
                existing.rmdir()
    return written


def check_dist(root: Path = ROOT) -> list[str]:
    dist_dir = root / "dist"
    reject_links_in_target(dist_dir, root)
    outputs = expected_outputs(root)
    issues: list[str] = []
    for path, content in outputs.items():
        rel = path.relative_to(root).as_posix()
        if not path.is_file():
            issues.append(f"MISSING: {rel}")
            continue
        actual = path.read_bytes()
        expected = content.encode("utf-8")
        if actual != expected:
            issues.append(f"STALE: {rel}")
    if dist_dir.is_dir():
        expected_set = set(outputs.keys())
        for existing in sorted(dist_dir.rglob("*")):
            if existing.is_file() and existing not in expected_set:
                issues.append(f"EXTRA: {existing.relative_to(root).as_posix()}")
    return issues


def resolve_personas(selected: list[str] | None) -> tuple[str, ...]:
    if not selected:
        return SYNC_TARGETS
    ordered: list[str] = []
    for p in selected:
        if p not in SYNC_TARGETS:
            raise ValueError(f"Unknown target {p!r}; expected one of {SYNC_TARGETS}")
        if p not in ordered:
            ordered.append(p)
    return tuple(ordered)


def resolve_sync_pairs(
    root: Path,
    home: Path,
    personas: tuple[str, ...] = SYNC_TARGETS,
) -> list[tuple[Path, Path]]:
    pairs: list[tuple[Path, Path]] = []
    for persona in personas:
        for cli_key, dst_prefix in SKILL_CLI_TARGETS:
            src_dir = root / "dist" / "skills" / cli_key / persona
            dst_dir = home.joinpath(*dst_prefix, persona)
            pairs.append((src_dir, dst_dir))
    return pairs


def format_managed_manifest(rel_paths: list[str]) -> bytes:
    lines = [MANAGED_HEADER, *sorted(rel_paths)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_managed_manifest(marker_path: Path) -> set[str]:
    text = normalize_lf(marker_path.read_text(encoding="utf-8"))
    entries: set[str] = set()
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        entries.add(stripped)
    return entries


def expected_sync_files(src_dir: Path) -> dict[Path, bytes]:
    files: dict[Path, bytes] = {}
    rel_list: list[str] = []
    for p in sorted(src_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(src_dir)
            files[rel] = p.read_bytes()
            rel_list.append(rel.as_posix())
    rel_list.append(MANAGED_MARKER)
    files[Path(MANAGED_MARKER)] = format_managed_manifest(rel_list)
    return files


def is_link_or_reparse_point(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction_fn = getattr(path, "is_junction", None)
    if callable(is_junction_fn):
        try:
            if is_junction_fn():
                return True
        except OSError:
            pass
    try:
        st = os.lstat(path)
    except OSError:
        return False
    file_attrs = getattr(st, "st_file_attributes", 0)
    if file_attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    return False


def reject_links_in_target(dst_dir: Path, home: Path) -> None:
    """Reject symlinks and Windows directory junctions/reparse points along or inside dst_dir."""
    cur = dst_dir
    try:
        home_resolved = home.resolve()
    except OSError:
        home_resolved = home
    while True:
        if is_link_or_reparse_point(cur):
            raise RuntimeError(f"Conflict: link/junction destination is not allowed: {cur}")
        if cur == home or cur == home_resolved or cur.parent == cur:
            break
        cur = cur.parent
    if dst_dir.is_dir():
        for root_str, dirs, files in os.walk(dst_dir, followlinks=False):
            root_path = Path(root_str)
            for name in (*dirs, *files):
                entry = root_path / name
                if is_link_or_reparse_point(entry):
                    raise RuntimeError(
                        f"Conflict: link/junction inside destination is not allowed: {entry}"
                    )


KNOWN_SKILL_REL_PATHS: frozenset[str] = frozenset(
    {
        "SKILL.md",
        "references/lore.md",
        "references/eval-scenarios.md",
        "references/voice-design-profiles.md",
        "references/cpu-voice-gguf-guide.md",
        "references/gpu-training-lora-si-guide.md",
        "scripts/build_dup_voices_cpu.py",
        "scripts/render_dup_dialogue.py",
        MANAGED_MARKER,
    }
)
KNOWN_SKILL_REL_DIRS: frozenset[str] = frozenset({"references", "scripts"})


def find_unmanaged_entries(dst_dir: Path, expected_rels: set[str]) -> list[Path]:
    marker = dst_dir / MANAGED_MARKER
    if not marker.is_file():
        return sorted(p for p in dst_dir.rglob("*") if p.exists())
    recorded = parse_managed_manifest(marker)
    allowed_files = (recorded & KNOWN_SKILL_REL_PATHS) | expected_rels | {MANAGED_MARKER}
    unmanaged: list[Path] = []
    for existing in sorted(dst_dir.rglob("*")):
        rel_posix = existing.relative_to(dst_dir).as_posix()
        if existing.is_file():
            if rel_posix not in allowed_files:
                unmanaged.append(existing)
        elif existing.is_dir():
            if rel_posix not in KNOWN_SKILL_REL_DIRS:
                unmanaged.append(existing)
    return unmanaged


def check_sync(
    root: Path = ROOT,
    home: Path | None = None,
    personas: tuple[str, ...] = SYNC_TARGETS,
) -> list[str]:
    target_home = home or Path.home()
    issues: list[str] = []
    for src_dir, dst_dir in resolve_sync_pairs(root, target_home, personas):
        if not src_dir.is_dir():
            issues.append(f"SYNC_SRC_MISSING: {src_dir}")
            continue
        try:
            reject_links_in_target(dst_dir, target_home)
        except RuntimeError as exc:
            issues.append(f"SYNC_LINK_CONFLICT: {exc}")
            continue
        if not dst_dir.is_dir():
            issues.append(f"SYNC_DST_MISSING: {dst_dir}")
            continue
        expected = expected_sync_files(src_dir)
        for rel, data in expected.items():
            dst_file = dst_dir / rel
            if not dst_file.is_file():
                issues.append(f"SYNC_MISSING: {dst_file}")
            elif dst_file.read_bytes() != data:
                issues.append(f"SYNC_STALE: {dst_file}")
        for existing in sorted(dst_dir.rglob("*")):
            rel = existing.relative_to(dst_dir)
            if existing.is_file():
                if rel not in expected:
                    issues.append(f"SYNC_EXTRA: {existing}")
            elif existing.is_dir() and rel.as_posix() not in KNOWN_SKILL_REL_DIRS:
                issues.append(f"SYNC_EXTRA_DIR: {existing}")
    return issues


def sync_skills(
    root: Path = ROOT,
    home: Path | None = None,
    personas: tuple[str, ...] = SYNC_TARGETS,
    force: bool = False,
) -> list[Path]:
    target_home = home or Path.home()
    synced_dirs: list[Path] = []
    pairs = resolve_sync_pairs(root, target_home, personas)

    # Pre-flight safety checks across all targets before writing anything
    for src_dir, dst_dir in pairs:
        if not src_dir.is_dir():
            raise FileNotFoundError(f"Missing generated skill directory: {src_dir}")
        reject_links_in_target(dst_dir, target_home)
        if dst_dir.exists():
            if not dst_dir.is_dir():
                raise RuntimeError(f"Conflict: destination is not a directory: {dst_dir}")
            marker = dst_dir / MANAGED_MARKER
            if any(dst_dir.iterdir()) and not marker.is_file() and not force:
                raise RuntimeError(
                    f"Conflict: destination already exists and is not managed by DUP-GPT: {dst_dir} "
                    f"(use --force to overwrite)"
                )
            if marker.is_file() and not force:
                expected_posix = {rel.as_posix() for rel in expected_sync_files(src_dir).keys()}
                unmanaged = find_unmanaged_entries(dst_dir, expected_posix)
                if unmanaged:
                    rels = ", ".join(p.relative_to(dst_dir).as_posix() for p in unmanaged)
                    raise RuntimeError(
                        f"Conflict: user-added unmanaged entries exist in {dst_dir}: {rels} "
                        f"(move them or pass --force)"
                    )

    for src_dir, dst_dir in pairs:
        expected = expected_sync_files(src_dir)
        old_managed: set[str] = set()
        marker = dst_dir / MANAGED_MARKER
        if marker.is_file():
            old_managed = parse_managed_manifest(marker) & KNOWN_SKILL_REL_PATHS
        dst_dir.mkdir(parents=True, exist_ok=True)
        for rel, data in expected.items():
            atomic_write_bytes(dst_dir / rel, data, base_bound=target_home)
        expected_posix = {rel.as_posix() for rel in expected.keys()}
        for existing in sorted(dst_dir.rglob("*"), reverse=True):
            rel_posix = existing.relative_to(dst_dir).as_posix()
            if existing.is_file():
                if rel_posix not in expected_posix and (force or rel_posix in old_managed):
                    existing.unlink()
            elif existing.is_dir() and not any(existing.iterdir()):
                if force or rel_posix in KNOWN_SKILL_REL_DIRS:
                    existing.rmdir()
        synced_dirs.append(dst_dir)
    return synced_dirs


def unsync_skills(
    root: Path = ROOT,
    home: Path | None = None,
    personas: tuple[str, ...] = SYNC_TARGETS,
    force: bool = False,
) -> list[Path]:
    target_home = home or Path.home()
    removed_dirs: list[Path] = []
    pairs = resolve_sync_pairs(root, target_home, personas)

    # Pre-flight validation
    for src_dir, dst_dir in pairs:
        if not dst_dir.exists() and not is_link_or_reparse_point(dst_dir):
            continue
        reject_links_in_target(dst_dir, target_home)
        if not dst_dir.is_dir():
            raise RuntimeError(f"Conflict: destination is not a directory: {dst_dir}")
        marker = dst_dir / MANAGED_MARKER
        if not marker.is_file() and not force:
            raise RuntimeError(
                f"Conflict: refusing to remove unmanaged directory {dst_dir} (use --force to remove)"
            )
        if marker.is_file() and not force:
            expected_posix = (
                {rel.as_posix() for rel in expected_sync_files(src_dir).keys()}
                if src_dir.is_dir()
                else set()
            )
            unmanaged = find_unmanaged_entries(dst_dir, expected_posix)
            if unmanaged:
                rels = ", ".join(p.relative_to(dst_dir).as_posix() for p in unmanaged)
                raise RuntimeError(
                    f"Conflict: refusing to remove directory with user-added entries {dst_dir}: {rels} "
                    f"(remove them manually or pass --force)"
                )

    for _, dst_dir in pairs:
        if not dst_dir.exists():
            continue
        for existing in sorted(dst_dir.rglob("*"), reverse=True):
            if existing.is_file():
                existing.unlink()
            elif existing.is_dir() and not any(existing.iterdir()):
                existing.rmdir()
        if dst_dir.is_dir() and not any(dst_dir.iterdir()):
            dst_dir.rmdir()
        removed_dirs.append(dst_dir)
    return removed_dirs


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build, check, sync, and unsync DUP-GPT assets.")
    parser.add_argument("--check", action="store_true", help="Read-only check of dist/ against src/.")
    parser.add_argument("--check-sync", action="store_true", help="Also verify global skill sync dirs.")
    parser.add_argument("--sync", action="store_true", help="Build dist/ and sync global skills.")
    parser.add_argument("--unsync", action="store_true", help="Remove managed global skills.")
    parser.add_argument(
        "--persona",
        action="append",
        choices=SYNC_TARGETS,
        default=None,
        help="Target specific skill(s) for --sync, --unsync, or --check-sync (repeatable).",
    )
    parser.add_argument("--force", action="store_true", help="Allow overwriting/removing unmanaged skill files.")
    parser.add_argument("--home", type=Path, default=None, help="Override home dir (for testing).")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(sys.argv[1:] if argv is None else argv)

    if args.check_sync:
        args.check = True

    active_modes = sum(bool(x) for x in (args.check, args.sync, args.unsync))
    if active_modes > 1:
        print("Error: --check/--check-sync, --sync, and --unsync are mutually exclusive.", file=sys.stderr)
        return 2

    personas = resolve_personas(args.persona)

    if args.check:
        issues = check_dist(ROOT)
        if args.check_sync:
            issues.extend(check_sync(ROOT, args.home, personas=personas))
        if issues:
            for issue in issues:
                print(issue)
            return 1
        outputs = expected_outputs(ROOT)
        print(f"OK: {len(outputs)} generated files match src/ and satisfy all limits.")
        return 0

    if args.unsync:
        removed = unsync_skills(ROOT, args.home, personas=personas, force=args.force)
        for dst in removed:
            print(f"UNSYNCED: {dst}")
        if not removed:
            print("UNSYNCED: nothing to remove.")
        return 0

    written = build_dist(ROOT)
    for path in written:
        rel = path.relative_to(ROOT).as_posix()
        char_len = len(path.read_text(encoding="utf-8"))
        limit = CHAR_LIMITS.get(rel)
        limit_str = f" / {limit}" if limit else ""
        print(f"BUILT: {rel} ({char_len}{limit_str} chars)")

    if args.sync:
        synced = sync_skills(ROOT, args.home, personas=personas, force=args.force)
        for dst in synced:
            print(f"SYNCED: {dst}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
