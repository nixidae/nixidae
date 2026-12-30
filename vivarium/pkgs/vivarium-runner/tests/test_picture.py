"""A picture's coordinates reach the screen's pixel they show."""

from __future__ import annotations

import struct
import zlib

import pytest
from vivarium_runner import Position, View
from vivarium_runner.picture import checked, png

PHONE = (1080, 2340)


def test_a_small_picture_keeps_the_shape() -> None:
    view = View.of(PHONE, max_edge=1280)
    assert (view.shown_width, view.shown_height) == (591, 1280)


def test_max_edge_never_enlarges() -> None:
    assert View.of((640, 480), max_edge=1280) == View.of((640, 480))


@pytest.mark.parametrize("view", [View.of(PHONE, scale=0.5), View.of(PHONE, max_edge=700), View.of(PHONE)])
def test_the_corners_stay_on_the_screen(view: View) -> None:
    left, top = view.at(0, 0)
    right, bottom = view.at(view.shown_width - 1, view.shown_height - 1)
    slack = PHONE[0] / view.shown_width
    assert left < slack
    assert top < slack
    assert PHONE[0] - slack <= right < PHONE[0]
    assert PHONE[1] - slack <= bottom < PHONE[1]


def test_a_full_picture_changes_no_coordinate() -> None:
    view = View.of(PHONE)
    assert [view.at(x, x) for x in (0, 1, 777, 1079)] == [(0, 0), (1, 1), (777, 777), (1079, 1079)]


def test_a_region_adds_its_place() -> None:
    view = View.of(PHONE, scale=2, region=(100, 200, 50, 60))
    assert (view.shown_width, view.shown_height) == (100, 120)
    assert view.at(0, 0) == (100, 200)
    assert view.at(99, 119) == (149, 259)


def test_a_point_outside_the_picture_is_refused() -> None:
    with pytest.raises(ValueError, match="outside a picture of 540x1170"):
        View.of(PHONE, scale=0.5).at(800, 10)


@pytest.mark.parametrize("region", [(1000, 0, 100, 10), (-1, 0, 10, 10), (0, 0, 0, 10)])
def test_a_region_off_the_screen_is_refused(region: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError, match="not a part of a screen"):
        View.of(PHONE, region=region)


def test_a_view_survives_its_text() -> None:
    view = View.of(PHONE, max_edge=300, region=(10, 20, 300, 400))
    assert View.parse(str(view)) == view
    with pytest.raises(ValueError, match="is not a view"):
        View.parse("1080x2340")


@pytest.mark.parametrize(
    ("held", "first", "last"),
    [
        ("normal", (0, 0), (1079, 2339)),
        ("left-up", (0, 2339), (1079, 0)),
        ("bottom-up", (1079, 2339), (0, 0)),
        ("right-up", (1079, 0), (0, 2339)),
    ],
)
def test_the_corners_a_person_sees_are_the_panels(held: str, first: tuple[int, int], last: tuple[int, int]) -> None:
    position = Position(held)
    width, height = position.seen(PHONE)
    assert position.on_panel((0, 0), PHONE) == first
    assert position.on_panel((width - 1, height - 1), PHONE) == last
    for off in ((width, 0), (0, height), (-1, 0)):
        if position is not Position.NORMAL:
            with pytest.raises(ValueError, match=f"off a screen of {width}x{height}"):
                position.on_panel(off, PHONE)


def test_a_view_says_how_the_device_was_held() -> None:
    view = View.of((2340, 1080), max_edge=1280, turn=Position.LEFT_UP)
    assert str(view) == "2340x1080+0+0@1280x591:left-up"
    assert View.parse(str(view)) == view


def test_png_holds_the_pixels() -> None:
    pixels = bytes(range(18))
    data = png(b"P6\n3 2\n255\n" + pixels)
    assert struct.unpack(">II", data[16:24]) == (3, 2)
    size = struct.unpack(">I", data[33:37])[0]
    assert data[37:41] == b"IDAT"
    assert zlib.decompress(data[41 : 41 + size]) == b"\0" + pixels[:9] + b"\0" + pixels[9:]
    with pytest.raises(ValueError, match="not a binary PPM"):
        png(b"P5\n3 2\n255\n" + pixels)


def test_a_guests_picture_keeps_only_its_pixels() -> None:
    pixels = bytes(range(18))
    assert checked(b"P6 3\n2 255\n" + pixels, (3, 2)) == (b"P6\n3 2\n255\n" + pixels, (3, 2))
    assert checked(b"P6 3\n2 255\n" + pixels, (2, 3), (3, 2))[1] == (3, 2)
    with pytest.raises(ValueError, match=r"the screen is 2x3; `vm\.screen\.turn`"):
        checked(b"P6 3\n2 255\n" + pixels, (2, 3))


@pytest.mark.parametrize(
    ("ppm", "why"),
    [
        (b"P5\n3 2\n255\n" + bytes(18), "not a binary PPM"),
        (b"P6\n2 3\n255\n" + bytes(18), "a picture of 2x3"),
        (b"P6\n3 2\n255\n" + bytes(17), "17 bytes"),
        (b"P6\n3 2\n255\n" + bytes(19), "19 bytes"),
        (b"", "not a binary PPM"),
    ],
)
def test_a_guests_picture_of_another_shape_is_refused(ppm: bytes, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        checked(ppm, (3, 2))


def test_a_fraction_of_the_last_pixel_stays_on_the_screen() -> None:
    assert View.of(PHONE, max_edge=1280).at(590.9, 1279.9) == (1079, 2339)
    assert View.of(PHONE, region=(10, 20, 30, 40)).at(29.9, 39.9) == (39, 59)
