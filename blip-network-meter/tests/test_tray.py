import blip


def test_tray_labels_use_bytes_by_default():
    down, up = blip.tray_labels(1_400_000, 320_000, "bytes")
    assert down == "1.3M"
    assert up == "312K"


def test_tray_labels_convert_to_bits_when_configured():
    # FR-604
    down_bytes, _ = blip.tray_labels(1000, 0, "bytes")
    down_bits, _ = blip.tray_labels(1000, 0, "bits")
    assert down_bytes != down_bits


def test_icon_shows_logo_bars_when_idle():
    # TC-012 / FR-203: both rates at zero -> logo, not "0" / "0" text.
    img = blip.make_tray_image("0", "0")
    pixels = img.load()
    colors = {pixels[x, y] for x in range(img.width) for y in range(img.height)}
    # the two bar colours (green/blue) must be present somewhere in the icon
    assert (74, 222, 128, 255) in colors
    assert (96, 165, 250, 255) in colors


def test_icon_is_always_64x64_regardless_of_text_length():
    # TC-013 / FR-206
    for down, up in (("0", "0"), ("7", "1"), ("1.4M", "320K"), ("99G", "99G")):
        img = blip.make_tray_image(down, up)
        assert img.size == (64, 64)


def test_icon_cache_skips_rerender_when_numbers_do_not_change():
    # TC-060 / FR-204
    cache = blip.IconCache()
    first = cache.image_for("7", "1")
    assert first is not None
    again = cache.image_for("7", "1")
    assert again is None


def test_icon_cache_rerenders_when_numbers_change():
    # TC-059 / FR-204
    cache = blip.IconCache()
    cache.image_for("7", "1")
    changed = cache.image_for("8", "1")
    assert changed is not None
