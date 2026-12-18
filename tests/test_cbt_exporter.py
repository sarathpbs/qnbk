"""Unit tests for the CBT bundle exporter."""

import io
import json
import zipfile
from pathlib import Path

from qnbk.cbt_exporter import build_cbt_bundle, should_allow_option_shuffle


def test_build_cbt_bundle_with_images_and_shuffling(tmp_path: Path) -> None:
    img_dir = tmp_path / "data" / "images"
    img_dir.mkdir(parents=True)
    sample_img = img_dir / "diag.png"
    sample_img.write_bytes(b"fake-png-bytes")

    q_file = tmp_path / "questions_output" / "Class-XI" / "Bonding" / "q_00001.md"
    q_file.parent.mkdir(parents=True)
    q_file.write_text("dummy", encoding="utf-8")

    questions = [
        {
            "path": q_file,
            "relpath": "Class-XI/Bonding/q_00001.md",
            "meta": {"topic": "Unsorted", "chapter": "Bonding", "difficulty": "Medium", "answer": "b"},
            "question_text": r"Identify structure: \includegraphics[width=0.5\textwidth]{../data/images/diag.png}",
            "options": {"A": r"\ce{H2O}", "B": r"\ce{CO2}", "C": r"\ce{NH3}", "D": r"\ce{CH4}"},
        },
        {
            "path": q_file,
            "relpath": "Class-XI/Bonding/q_00002.md",
            "meta": {"topic": "Bonding", "difficulty": "Easy", "answer": "D"},
            "question_text": "Which is true?",
            "options": {"A": "Opt 1", "B": "Opt 2", "C": "Both A and B", "D": "All of the above"},
        },
    ]

    bundle_bytes, missing = build_cbt_bundle(
        questions,
        exam_title="Unit Test 1",
        duration_minutes=45,
        marking_correct=4.0,
        marking_wrong=-1.0,
        project_root=tmp_path,
    )

    assert missing == []
    with zipfile.ZipFile(io.BytesIO(bundle_bytes), "r") as zf:
        names = zf.namelist()
        assert "exam.json" in names
        img_entries = [n for n in names if n.startswith("images/") and n.endswith("_diag.png")]
        assert len(img_entries) == 1
        assert zf.read(img_entries[0]) == b"fake-png-bytes"

        payload = json.loads(zf.read("exam.json").decode("utf-8"))
        assert payload["exam_title"] == "Unit Test 1"
        assert payload["duration_minutes"] == 45
        assert len(payload["questions"]) == 2
        assert payload["questions"][0]["topic"] == "Bonding"
        assert payload["questions"][0]["correct_answer"] == "B"
        assert payload["questions"][0]["allow_option_shuffle"] is True
        assert f'<img src="{img_entries[0]}"' in payload["questions"][0]["question_html"]
        assert payload["questions"][1]["allow_option_shuffle"] is False


def test_build_cbt_bundle_reports_missing_image(tmp_path: Path) -> None:
    q_file = tmp_path / "q_00003.md"
    q_file.write_text("dummy", encoding="utf-8")

    questions = [
        {
            "path": q_file,
            "relpath": "q_00003.md",
            "meta": {"topic": "Solutions", "difficulty": "Hard", "answer": "A"},
            "question_text": r"\includegraphics{nonexistent.png}",
            "options": {"A": "1", "B": "2", "C": "3", "D": "4"},
        }
    ]

    _, missing = build_cbt_bundle(questions, exam_title="Test", project_root=tmp_path)
    assert missing == ["nonexistent.png"]


def test_should_allow_option_shuffle_respects_explicit_flag() -> None:
    opts = {"A": "1", "B": "2", "C": "3", "D": "4"}
    assert should_allow_option_shuffle(opts, {"shuffle_options": False}) is False
    assert should_allow_option_shuffle(opts, {}) is True
