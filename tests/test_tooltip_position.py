"""Положение всплывающей подсказки: не уходит за край экрана."""
from ui.enhanced_tooltip import fit_tooltip

SCREEN = dict(right_limit=1920, bottom_limit=1080)


def test_fits_as_before_to_the_right_and_below():
    assert fit_tooltip(100, 300, 80, below_y=200, above_y=150, **SCREEN) == (100, 200)


def test_shifted_left_at_the_right_edge():
    x, y = fit_tooltip(1800, 300, 80, below_y=200, above_y=150, **SCREEN)
    assert x + 300 == 1920
    assert y == 200


def test_shown_above_at_the_bottom_edge():
    x, y = fit_tooltip(100, 300, 80, below_y=1050, above_y=1020, **SCREEN)
    assert y + 80 == 1020


def test_wider_than_screen_keeps_left_edge_visible():
    x, _ = fit_tooltip(500, 2500, 80, below_y=200, above_y=150, **SCREEN)
    assert x == 0


def test_second_monitor_uses_its_own_limits():
    """Окно на втором мониторе справа: граница — край окна, а не основного экрана."""
    x, _ = fit_tooltip(3700, 300, 80, below_y=200, above_y=150,
                       right_limit=3840, bottom_limit=1080, left_limit=0)
    assert x + 300 == 3840
