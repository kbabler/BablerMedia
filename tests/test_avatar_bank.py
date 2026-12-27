from pathlib import Path

import pytest

from src.avatar_bank import (
    BankError,
    resolve_avatar,
    resolve_pose_path,
    scaffold_pack,
    validate_slug,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_character_bank_reads_approved_stills_without_writing(tmp_path: Path):
    bank = REPO_ROOT / "assets" / "avatars"
    before = {path: path.stat().st_mtime for path in bank.rglob("*") if path.is_file()}
    resolved = resolve_avatar("personal", "graphic_novel")
    assert resolved.path is not None
    assert resolved.path.name == "neutral.png"
    assert resolved.path.parent.name == "graphic_novel"
    assert resolved.fallback is False
    after = {path: path.stat().st_mtime for path in bank.rglob("*") if path.is_file()}
    assert after == before
    assert not any(tmp_path.iterdir())


def test_missing_preset_falls_back_to_brand_default_and_records_note(tmp_path: Path):
    brand_dir = tmp_path / "personal"
    brand_dir.mkdir()
    (brand_dir / "bank.json").write_text(
        '{"brand":"personal","default_preset":"ink_editorial","presets":{"ink_editorial":"ink_editorial.png","clay_studio":"clay_studio.png"}}',
        encoding="utf-8",
    )
    still = brand_dir / "ink_editorial.png"
    still.write_bytes(b"png-bytes")
    resolved = resolve_avatar("personal", "clay_studio", bank_root=tmp_path)
    assert resolved.fallback is True
    assert resolved.path == still
    assert resolved.note is not None
    assert "falling back to ink_editorial" in resolved.note


def test_speaker_id_alias_can_select_a_preset():
    resolved = resolve_avatar("personal", "flat_vector")
    assert resolved.path is not None
    assert resolved.preset == "flat_vector"


def test_pose_fallback_talking_b_to_talking_a_to_neutral(tmp_path: Path):
    folder = scaffold_pack("brand", "personal", tmp_path)
    talking_a = folder / "ink_editorial" / "talking_a.png"
    talking_a.write_bytes(b"talk-a")
    path, used, fallback, note = resolve_pose_path(folder, "ink_editorial", "talking_b")
    assert path == talking_a
    assert used == "talking_a"
    assert fallback is True
    assert note is not None
    resolved = resolve_avatar("personal", "ink_editorial", bank_root=tmp_path, pose="talking_b")
    assert resolved.path == talking_a
    assert resolved.fallback is True


def test_missing_optional_pose_does_not_fail_when_neutral_exists(tmp_path: Path):
    folder = scaffold_pack("brand", "personal", tmp_path)
    neutral = folder / "ink_editorial" / "neutral.png"
    neutral.write_bytes(b"neutral")
    resolved = resolve_avatar(
        "personal",
        "ink_editorial",
        bank_root=tmp_path,
        pose="reaction_nod",
        fallback_image=None,
    )
    assert resolved.path == neutral
    assert resolved.pose == "neutral"


def test_slug_validation_rejects_path_traversal():
    with pytest.raises(BankError):
        validate_slug("../etc", label="brand")
    with pytest.raises(BankError):
        validate_slug("Personal", label="brand")
    assert validate_slug("client_example") == "client_example"
