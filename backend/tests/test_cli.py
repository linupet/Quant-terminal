import pytest

from quant_terminal import __version__
from quant_terminal.cli import main


def test_cli_utan_argument_visar_hjalp(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "Quant Terminal" in capsys.readouterr().out


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out
