from src.audiogram import audiogram_caption_margin, layout_for
from src.config import ass_color_to_ffmpeg, load_brand


def test_cover_and_waveform_stay_clear_of_captions():
    brand = load_brand("personal")
    vertical_margin = audiogram_caption_margin(brand, vertical=True)
    hero_margin = audiogram_caption_margin(brand, vertical=False)
    vertical = layout_for(1080, 1920, vertical_margin, brand.caption_preset)
    hero = layout_for(1920, 1080, hero_margin, brand.caption_preset)
    for layout in (vertical, hero):
        assert layout.cover_max_w == layout.cover_max_h
        assert layout.cover_bottom < layout.wave_y
        assert layout.cover_bottom < layout.caption_top
        assert layout.wave_bottom < layout.caption_top
        assert layout.cover_max_w <= layout.width
        assert layout.wave_w <= layout.width
        assert layout.wave_y - layout.cover_bottom <= 220
        assert layout.caption_top - layout.wave_bottom <= 80

    assert vertical.wave_h <= 128
    assert hero.wave_h <= 100
    assert vertical_margin >= 280
    assert hero_margin <= 80

    centered = layout_for(1080, 1920, brand.caption.margin_v, "bold_center")
    assert centered.cover_bottom < centered.caption_top
    assert centered.wave_y > 1920 // 2 + 80

    hero_centered = layout_for(1920, 1080, hero_margin, "bold_center")
    assert hero_centered.cover_bottom < hero_centered.caption_top
    assert hero_centered.wave_y > 1080 // 2 + 80
    assert hero_centered.cover_bottom < hero_centered.wave_y


def test_ass_highlight_converts_to_ffmpeg_rgb():
    assert ass_color_to_ffmpeg("&H0000E5FF") == "0xFFE500"
