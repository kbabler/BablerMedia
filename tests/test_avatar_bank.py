from pathlib import Path

from src.avatar_bank import resolve_avatar

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_character_bank_reads_approved_stills_without_writing(tmp_path: Path):
    bank = REPO_ROOT / "assets" / "avatars"
    before = {path: path.stat().st_mtime for path in bank.rglob("*") if path.is_file()}
    resolved = resolve_avatar("personal", "graphic_novel")
    assert resolved.path is not None
    assert resolved.path.name.startswith("graphic_novel")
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
