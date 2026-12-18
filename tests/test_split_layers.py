"""Pure helpers of the public splitters (``kiwibeat/splitter/layers.py``):
base64 decoding, the visible-pixel crop and its box, the mapping from the
provider's canvas to the reference image's, empty layers, file names.

Every image is drawn here with Pillow; no network.
"""
from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from kiwibeat.splitter import layers as L


def rgba(size, fill=(0, 0, 0, 0)):
    return Image.new("RGBA", size, fill)


def png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def block(size, box, color=(220, 30, 30, 255)):
    """A transparent canvas with one solid block covering ``box`` = (x0, y0, x1, y1), x1/y1 exclusive."""
    image = rgba(size)
    image.paste(color, box)
    return image


# --- decoding ------------------------------------------------------------------------

def test_decode_base64_image_bare_and_data_url_and_wrapped_lines():
    raw = png(block((8, 8), (2, 2, 6, 6)))
    text = base64.b64encode(raw).decode("ascii")
    assert L.decode_base64_image(text) == raw
    assert L.decode_base64_image("data:image/png;base64," + text) == raw
    wrapped = "\n".join(text[i:i + 20] for i in range(0, len(text), 20))
    assert L.decode_base64_image(wrapped) == raw
    assert L.decode_base64_image(text.rstrip("=")) == raw  # missing padding


@pytest.mark.parametrize("bad", ["", "   ", None, 12, "not base64 !!", base64.b64encode(b"plain text").decode()])
def test_decode_base64_image_rejects_non_images(bad):
    with pytest.raises(ValueError):
        L.decode_base64_image(bad)


# --- visible box and crop --------------------------------------------------------------

def test_full_canvas_layer_is_cropped_to_its_visible_pixels():
    image = block((120, 80), (10, 20, 40, 50))
    crop, box = L.place_full_canvas(image, canvas=(120, 80), source=(120, 80))
    assert box == (10, 20, 30, 30)
    assert crop.size == (30, 30) and crop.getpixel((0, 0)) == (220, 30, 30, 255)


def test_faint_alpha_below_the_threshold_does_not_widen_the_box():
    image = block((120, 80), (10, 20, 40, 50))
    image.putpixel((100, 70), (255, 255, 255, L.ALPHA_THRESHOLD))      # at the threshold: invisible
    assert L.place_full_canvas(image, canvas=(120, 80), source=(120, 80))[1] == (10, 20, 30, 30)
    image.putpixel((100, 70), (255, 255, 255, L.ALPHA_THRESHOLD + 1))  # above it: visible
    assert L.place_full_canvas(image, canvas=(120, 80), source=(120, 80))[1] == (10, 20, 91, 51)


def test_opaque_layer_covers_the_canvas():
    image = Image.new("RGB", (120, 80), (20, 60, 160)).convert("RGBA")
    crop, box = L.place_full_canvas(image, canvas=(120, 80), source=(120, 80))
    assert box == (0, 0, 120, 80) and crop.size == (120, 80)
    assert L.is_opaque(image) and not L.is_opaque(block((10, 10), (0, 0, 5, 5)))


def test_is_opaque_counts_highly_opaque_pixels_not_the_single_most_transparent_one():
    # A flat picture with three noisy pixels (one fully transparent) is opaque.
    image = Image.new("RGBA", (120, 80), (20, 60, 160, 255))
    for xy, alpha in (((0, 0), 0), ((119, 79), 128), ((60, 40), 200)):
        image.putpixel(xy, (20, 60, 160, alpha))
    assert L.is_opaque(image)
    assert L.is_opaque(Image.new("RGBA", (120, 80), (20, 60, 160, L.OPAQUE_ALPHA)))
    assert not L.is_opaque(Image.new("RGBA", (120, 80), (20, 60, 160, L.OPAQUE_ALPHA - 1)))
    # A cut-out leaving a 20x20 hole (4% of the canvas) is not opaque.
    image.paste((0, 0, 0, 0), (50, 30, 70, 50))
    assert not L.is_opaque(image)
    assert L.is_opaque(Image.new("RGB", (4, 4)))  # no alpha band


@pytest.mark.parametrize("image", [
    rgba((120, 80)),                                   # nothing visible
    block((120, 80), (50, 50, 53, 53)),                # a 3x3 speck: 9 px < MIN_LAYER_AREA
])
def test_empty_layers_are_dropped(image):
    assert L.visible_box(image) is None
    assert L.place_full_canvas(image, canvas=(120, 80), source=(120, 80)) is None


def test_a_layer_at_twice_the_resolution_maps_back_to_the_reference_canvas():
    image = block((240, 160), (20, 40, 80, 100))
    crop, box = L.place_full_canvas(image, canvas=(240, 160), source=(120, 80))
    assert box == (10, 20, 30, 30)
    assert crop.size == (30, 30)  # resampled to the box


def test_each_axis_is_scaled_on_its_own_and_the_box_stays_inside_the_canvas():
    # A square answer for a 2:1 reference: x is halved, y kept.
    image = block((100, 100), (50, 10, 100, 100))
    crop, box = L.place_full_canvas(image, canvas=(100, 100), source=(50, 100))
    assert box == (25, 10, 25, 90) and crop.size == (25, 90)
    assert L.to_source(crop, (99.6, 99.6, 5, 5), canvas=(100, 100), source=(100, 100))[1] == (99, 99, 1, 1)


def test_a_cropped_layer_is_placed_in_its_region():
    # A 30x30 image that shows region [20, 40, 80, 100] of a 240x160 canvas,
    # its visible part in the lower-right quarter.
    image = block((30, 30), (15, 15, 30, 30))
    crop, box = L.place_in_region(image, (20, 40, 80, 100), canvas=(240, 160), source=(120, 80))
    # region scale 2 (60 px for 30 px), visible part at canvas (50, 70) size 30 -> source (25, 35, 15, 15)
    assert box == (25, 35, 15, 15) and crop.size == (15, 15)


# --- parsing and naming ------------------------------------------------------------------

def test_parse_region_and_canvas():
    assert L.parse_region([1.4, 3.3, 1023.0, 1022.0]) == (1.4, 3.3, 1023.0, 1022.0)
    for bad in (None, [1, 2, 3], [5, 5, 5, 9], [0, 0, 10, float("nan")], [True, 0, 4, 4], "0,0,4,4"):
        assert L.parse_region(bad) is None
    assert L.parse_canvas([1024, 768]) == (1024, 768) and L.parse_canvas([1024.0, 768.0]) == (1024, 768)
    for bad in (None, [0, 10], [10.5, 10], [10], [True, 4]):
        assert L.parse_canvas(bad) is None


def test_layer_file_names_are_stable_and_safe():
    assert L.layer_file_name(0, 3, "background") == "00-background.png"
    assert L.layer_file_name(2, 3, "Foreground Image!") == "02-foreground-image.png"
    assert L.layer_file_name(7, 120, "../../etc") == "007-etc.png"
    assert L.layer_file_name(1, 2, "") == "01-layer.png"


def test_closest_aspect_choice():
    choices = ("1:1", "3:4", "4:3", "9:16", "16:9")
    assert L.closest_choice((750, 1334), choices) == "9:16"
    assert L.closest_choice((120, 80), choices) == "4:3"
    assert L.closest_choice((500, 500), choices) == "1:1"


def test_background_layers_move_to_the_bottom_in_order():
    rows = [L.PlacedLayer(image=None, box=(0, 0, 1, 1), role=role, provider_index=i)
            for i, role in enumerate(["foreground", "background", "text", "foreground"])]
    assert [row.provider_index for row in L.background_first(rows)] == [1, 0, 2, 3]


def test_png_bytes_round_trip():
    layer = L.PlacedLayer(image=block((10, 10), (0, 0, 10, 5)), box=(0, 0, 10, 10), role="x", provider_index=0)
    with Image.open(io.BytesIO(layer.png_bytes())) as image:
        assert image.format == "PNG" and image.mode == "RGBA" and image.size == (10, 10)
