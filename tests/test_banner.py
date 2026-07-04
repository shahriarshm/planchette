from planchette import banner
from planchette.cli import main


def test_plain_render_has_mark_and_wordmark():
    out = banner.render(color=False)
    assert "█" in out and "▄" in out
    assert "\x1b" not in out


def test_ascii_fallback():
    out = banner.render(color=False, unicode_ok=False)
    assert not set(out) & set("█▄▀—")
    assert "#" in out


def test_mini_logo_is_pure_block_art():
    # the agent panel's log detects icon art by this exact charset
    logo = banner.mini_logo()
    assert logo.strip()
    assert not set(logo) - set("█▄▀ \n")


def test_color_render_resets():
    out = banner.render(color=True)
    assert "\x1b[38;2;" in out
    assert out.endswith("\x1b[0m")


def test_bare_invocation_prints_banner_and_help(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "planchette pick" in out
    assert "usage: planchette" in out
    assert "mcp" in out  # subcommand list is shown
