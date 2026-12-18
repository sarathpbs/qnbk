"""Export selected qnbk questions into a self-contained CBT exam_bundle.zip."""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

_INCLUDEGRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_NO_SHUFFLE_PHRASES = (
    "all of the above",
    "none of the above",
    "none of these",
    "all of these",
    "both a and b",
    "both (a) and (b)",
    "both a & b",
)


def resolve_image_path(raw_path: str, question_path: Path, project_root: Path) -> Path | None:
    """Resolve an image path from a question file against common qnbk locations."""
    cleaned = raw_path.strip().strip('"').strip("'")
    if not cleaned:
        return None

    candidate = Path(cleaned)
    candidates: list[Path] = []
    if candidate.is_absolute():
        candidates.append(candidate)
        # Handle POSIX paths like /home/ranga/qnbk/... when running on Windows/WSL UNC
        parts = candidate.parts
        if "qnbk" in parts:
            idx = parts.index("qnbk")
            candidates.append(project_root.joinpath(*parts[idx + 1 :]))
    else:
        candidates.append(question_path.parent / candidate)
        candidates.append(project_root / candidate)
        if cleaned.startswith("../"):
            candidates.append(project_root / cleaned.removeprefix("../"))

    candidates.append(project_root / "data" / "images" / candidate.name)
    candidates.append(question_path.parent / "images" / candidate.name)

    for path in candidates:
        if path.is_file():
            return path
    return None


def _register_image(
    raw_path: str,
    question_path: Path,
    project_root: Path,
    collected_images: dict[str, Path],
) -> str | None:
    resolved = resolve_image_path(raw_path, question_path, project_root)
    if resolved is None:
        return None

    digest = hashlib.sha1(str(resolved).encode("utf-8")).hexdigest()[:8]
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", resolved.name)
    arcname = f"images/{digest}_{safe_name}"
    collected_images[arcname] = resolved
    return arcname


def rewrite_images_for_cbt(
    text: str,
    question_path: Path,
    project_root: Path,
    collected_images: dict[str, Path],
) -> tuple[str, list[str]]:
    """Replace LaTeX/Markdown image references with HTML <img> tags pointing to bundle images/."""
    if not text:
        return "", []

    missing: list[str] = []

    def _replace_latex(match: re.Match[str]) -> str:
        raw_path = match.group(1)
        arcname = _register_image(raw_path, question_path, project_root, collected_images)
        if arcname is None:
            missing.append(raw_path.strip())
            return match.group(0)
        return f'<img src="{arcname}" alt="diagram" class="q-img" />'

    def _replace_md(match: re.Match[str]) -> str:
        alt_text = match.group(1) or "diagram"
        raw_path = match.group(2)
        arcname = _register_image(raw_path, question_path, project_root, collected_images)
        if arcname is None:
            missing.append(raw_path.strip())
            return match.group(0)
        return f'<img src="{arcname}" alt="{alt_text}" class="q-img" />'

    rewritten = _INCLUDEGRAPHICS_RE.sub(_replace_latex, text)
    rewritten = _MD_IMAGE_RE.sub(_replace_md, rewritten)
    return rewritten, missing


def should_allow_option_shuffle(options: dict[str, str], meta: dict[str, Any]) -> bool:
    """Return False if metadata disables shuffling or options reference letter positions."""
    explicit = meta.get("shuffle_options")
    if isinstance(explicit, bool):
        return explicit

    combined = " ".join(str(v).lower() for v in options.values() if v)
    return not any(phrase in combined for phrase in _NO_SHUFFLE_PHRASES)


def build_cbt_bundle(
    questions: list[dict[str, Any]],
    exam_title: str,
    duration_minutes: int = 60,
    marking_correct: float = 4.0,
    marking_wrong: float = -1.0,
    project_root: Path | None = None,
) -> tuple[bytes, list[str]]:
    """Build an in-memory exam_bundle.zip containing exam.json and resolved images/."""
    root = project_root or Path.cwd()
    collected_images: dict[str, Path] = {}
    missing_images: list[str] = []
    exported_questions: list[dict[str, Any]] = []

    for q in questions:
        meta = q.get("meta", {}) or {}
        q_path = Path(q.get("path", ""))
        q_text_raw = q.get("question_text", "") or ""
        q_html, q_missing = rewrite_images_for_cbt(q_text_raw, q_path, root, collected_images)
        missing_images.extend(q_missing)

        raw_options = q.get("options", {}) or {}
        exported_options: dict[str, str] = {}
        for letter in ("A", "B", "C", "D"):
            opt_raw = str(raw_options.get(letter, "") or "")
            opt_html, opt_missing = rewrite_images_for_cbt(opt_raw, q_path, root, collected_images)
            missing_images.extend(opt_missing)
            exported_options[letter] = opt_html.strip()

        topic = (meta.get("topic") or "").strip()
        if not topic or topic.lower() == "unsorted":
            topic = (meta.get("chapter") or "").strip() or q_path.parent.name

        exported_questions.append(
            {
                "relpath": q.get("relpath", q_path.name),
                "topic": topic,
                "difficulty": meta.get("difficulty") or "Unknown",
                "question_html": q_html.strip(),
                "options": exported_options,
                "correct_answer": str(meta.get("answer") or "").strip().upper(),
                "allow_option_shuffle": should_allow_option_shuffle(raw_options, meta),
            }
        )

    exam_payload = {
        "exam_title": exam_title,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "duration_minutes": duration_minutes,
        "marking": {
            "correct": marking_correct,
            "wrong": marking_wrong,
        },
        "questions": exported_questions,
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("exam.json", json.dumps(exam_payload, indent=2, ensure_ascii=False))
        for arcname, img_path in collected_images.items():
            zf.write(img_path, arcname=arcname)

    return buf.getvalue(), sorted(set(missing_images))
