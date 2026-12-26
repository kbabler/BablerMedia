from src.config import BrandProfile, Settings, load_brand


def test_settings_defaults_match_current_model_pins():
    assert Settings.model_fields["gemini_model"].default == "gemini-3.5-flash-lite"
    assert Settings.model_fields["whisper_model"].default == "small"


def test_brand_style_hooks_default_when_omitted():
    brand = BrandProfile(name="legacy")
    assert brand.caption_preset == "clean_bottom"
    assert brand.crop_mode == "center"
    assert brand.visualizer_mode == "showwaves"
    assert brand.cover_style == "blur_square"


def test_existing_brand_yaml_loads_style_hooks():
    brand = load_brand("personal")
    assert brand.caption_preset in {"clean_bottom", "bold_center"}
    assert brand.crop_mode == "center"
