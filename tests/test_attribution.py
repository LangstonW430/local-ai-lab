import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("attribution", Path(__file__).parents[1] / "scripts" / "attribution.py")
attribution = importlib.util.module_from_spec(spec)
spec.loader.exec_module(attribution)


def test_assistant_lines_are_stripped_and_people_kept():
    message = (
        "Fix thing\n\nBody mentions Claude Code settings.\n\n"
        "Co-authored-by: Someone <someone@example.com>\n"
        "Co-Authored-By: Claude Sonnet <noreply@anthropic.com>\n"
        "\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)\n"
    )
    cleaned = attribution.strip(message)
    assert "anthropic" not in cleaned and "Generated with" not in cleaned
    assert "Someone" in cleaned and "Claude Code settings" in cleaned
