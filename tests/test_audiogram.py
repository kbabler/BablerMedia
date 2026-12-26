from src.audiogram import layout_for
from src.config import ass_color_to_ffmpeg, load_brand


def test_cover_and_waveform_stay_clear_of_captions():
    brand = load_brand("personal")
    vertical = layout_for(1080, 1920, brand.caption.margin_v, brand.caption_preset)
    hero = layout_for(1920, 1080, min(brand.caption.margin_v, 96), brand.caption_preset)
    for layout in (vertical, hero):
        assert layout.cover_bottom < layout.wave_y
        assert layout.cover_bottom < layout.caption_top
        assert layout.wave_bottom < layout.caption_top
        assert layout.cover_max_w <= layout.width
        assert layout.wave_w <= layout.width

    centered = layout_for(1080, 1920, brand.caption.margin_v, "bold_center")
    assert centered.cover_bottom < centered.caption_top
    assert centered.wave_y > 1920 // 2 + 80

    hero_centered = layout_for(1920, 1080, min(brand.caption.margin_v, 96), "bold_center")
    assert hero_centered.cover_bottom < hero_centered.caption_top
    assert hero_centered.wave_y > 1080 // 2 + 80
    assert hero_centered.cover_bottom < hero_centered.wave_y


def test_ass_highlight_converts_to_ffmpeg_rgb():
    assert ass_color_to_ffmpeg("&H0000E5FF") == "0xFFE500"
