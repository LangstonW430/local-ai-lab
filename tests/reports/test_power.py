import pytest

from lab.cli import main
from lab.reports.data import ReportError
from lab.reports.power import chance


def test_power_grows_with_tasks_and_gain():
    assert chance(24, 0.3) > chance(24, 0.2) > chance(24, 0.1)
    assert chance(30, 0.2) > chance(15, 0.2)


def test_power_follows_the_verdict_code():
    assert chance(7, 0.3) == 0  # compare never claims a gain on fewer than 8 tasks
    # With no lost tasks the sign test needs 6 wins: at 8 tasks, P(Binomial(8, 0.3) >= 6).
    assert chance(8, 0.3, churn=0) == pytest.approx(0.01129, abs=1e-4)


def test_power_refuses_impossible_settings():
    with pytest.raises(ReportError, match="impossible"):
        chance(20, 0.3, baseline=0.9)


def test_power_command(capsys):
    assert main(["power", "10", "24"]) == 0
    out = capsys.readouterr().out
    assert "+30 points" in out and "\n24 " in out
