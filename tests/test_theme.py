"""The panel's palette, read from whichever desktop is there.

Imports the toolkit-free module on purpose: the suite must not need GTK."""

from pathlib import Path

from opal_c1 import theme

BREEZE_DARK = """\
[ColorEffects:Disabled]
Color=56,56,56

[Colors:Button]
BackgroundNormal=41,44,48
ForegroundNormal=252,252,252

[Colors:Header][Inactive]
BackgroundNormal=1,2,3

[Colors:Selection]
BackgroundNormal=61,174,233

[Colors:Window]
BackgroundNormal=32,35,38
ForegroundInactive=161,169,177
ForegroundNegative=218,68,83
ForegroundNeutral=246,116,0
ForegroundNormal=252,252,252
ForegroundPositive=39,174,96

[General]
ColorScheme=BreezeDark
"""


def _desktop(tmp_path, monkeypatch, kdeglobals=None):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(theme, "STATE_THEME", tmp_path / "omarchy/theme")
    monkeypatch.setattr(theme, "NAME_FILE", tmp_path / "omarchy/theme.name")
    if kdeglobals is not None:
        (tmp_path / "kdeglobals").write_text(kdeglobals)


def test_plasma_colour_scheme_becomes_the_palette(tmp_path, monkeypatch):
    _desktop(tmp_path, monkeypatch, BREEZE_DARK)
    loaded = theme.load()
    assert loaded.name == "BreezeDark"
    assert loaded.is_dark
    assert loaded.color("dark_background") == "#202326"
    assert loaded.color("lighter_background") == "#292c30"
    assert loaded.color("foreground") == "#fcfcfc"
    assert loaded.color("dark_foreground") == "#a1a9b1"
    assert loaded.color("accent") == "#3daee9"
    assert loaded.color("red") == "#da4453"
    assert loaded.color("green") == "#27ae60"
    # Between the window and the accent, nearer the window.
    assert loaded.color("selection") == theme._mix("#202326", "#3daee9", 0.3)


def test_light_plasma_scheme_is_a_light_panel(tmp_path, monkeypatch):
    light = BREEZE_DARK.replace(
        "BackgroundNormal=32,35,38", "BackgroundNormal=239,240,241"
    ).replace("ForegroundNormal=252,252,252", "ForegroundNormal=35,38,41")
    _desktop(tmp_path, monkeypatch, light)
    assert not theme.load().is_dark


def test_scheme_set_by_the_global_theme_has_no_name_of_its_own(tmp_path, monkeypatch):
    _desktop(tmp_path, monkeypatch, BREEZE_DARK.replace("ColorScheme=BreezeDark", ""))
    assert theme.load().name == "Plasma"


def test_omarchy_palette_wins_over_plasma(tmp_path, monkeypatch):
    _desktop(tmp_path, monkeypatch, BREEZE_DARK)
    (tmp_path / "omarchy/theme").mkdir(parents=True)
    (tmp_path / "omarchy/theme/colors.toml").write_text('accent = "#123456"\n')
    (tmp_path / "omarchy/theme.name").write_text("nord\n")
    loaded = theme.load()
    assert loaded.name == "nord"
    assert loaded.color("accent") == "#123456"
    assert loaded.color("background") == theme.FALLBACK["background"]


def test_no_desktop_palette_is_the_fallback(tmp_path, monkeypatch):
    _desktop(tmp_path, monkeypatch)
    loaded = theme.load()
    assert loaded.name == "fallback"
    assert loaded.colors == theme.FALLBACK


def test_kdeglobals_without_usable_colours_is_the_fallback(tmp_path, monkeypatch):
    for text in (
        "[General]\nColorScheme=BreezeDark\n",
        "[Colors:Window]\nBackgroundNormal=32,35\nForegroundNormal=252,252,252\n",
        "[Colors:Window]\nBackgroundNormal=32,35,999\nForegroundNormal=252,252,252\n",
        "[Colors:Window]\nBackgroundNormal=dark\nForegroundNormal=252,252,252\n",
    ):
        _desktop(tmp_path, monkeypatch, text)
        assert theme.load().colors == theme.FALLBACK, text


def test_stylesheet_builds_from_a_plasma_palette(tmp_path, monkeypatch):
    _desktop(tmp_path, monkeypatch, BREEZE_DARK)
    monkeypatch.setattr(theme, "system_font", lambda: ("sans-serif", 11.0))
    css = theme.css(theme.load())
    assert "background: #202326" in css
    assert Path(theme.kde_globals()) == tmp_path / "kdeglobals"
