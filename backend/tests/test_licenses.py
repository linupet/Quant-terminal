import json
from pathlib import Path

import pytest

from quant_terminal.tooling.licenses import (
    LicenseExpressionError,
    Package,
    Policy,
    check,
    evaluate_expression,
    main,
    parse_pip_licenses,
    parse_pnpm_licenses,
    resolve,
)

REPO_POLICY = Path(__file__).resolve().parents[2] / "config" / "licenses.toml"

POLICY_TOML = """
[allowed]
spdx = ["MIT", "Apache-2.0", "BSD-3-Clause", "PSF-2.0"]

[aliases]
"MIT License" = "MIT"
"Apache Software License" = "Apache-2.0"

[[overrides]]
ecosystem = "python"
package = "trasig_metadata"
license = "MIT"
reason = "Kontrollerat i projektets LICENSE-fil."

[denied]
python = ["vectorbtpro"]
node = ["ag-grid-enterprise", "@ag-grid-enterprise/*"]
"""


@pytest.fixture
def policy(tmp_path: Path) -> Policy:
    path = tmp_path / "licenses.toml"
    path.write_text(POLICY_TOML, encoding="utf-8")
    return Policy.load(path)


def allowed(name: str) -> bool:
    return name in {"MIT", "Apache-2.0"}


# --- SPDX-uttryck ---


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("MIT", True),
        ("GPL-3.0-only", False),
        ("MIT OR GPL-3.0-only", True),
        ("GPL-3.0-only OR MIT", True),
        ("MIT AND Apache-2.0", True),
        ("MIT AND GPL-3.0-only", False),
        ("(MIT OR GPL-3.0-only) AND Apache-2.0", True),
        ("(GPL-2.0-only OR GPL-3.0-only) AND MIT", False),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("MIT or GPL-3.0-only", True),
        ("Apache-2.0 and MIT", True),
    ],
)
def test_spdx_uttryck(expr: str, expected: bool) -> None:
    assert evaluate_expression(expr, allowed) is expected


@pytest.mark.parametrize("expr", ["", "MIT OR", "(MIT", "MIT)", "AND MIT"])
def test_ogiltiga_uttryck_ger_fel(expr: str) -> None:
    with pytest.raises(LicenseExpressionError):
        evaluate_expression(expr, allowed)


# --- Tolkning av metadata ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("MIT", True),
        ("MIT; MIT License", True),
        ("Apache Software License; MIT License", True),
        ("GPL-3.0-only; Apache Software License", True),
        ("GNU General Public License v3 (GPLv3)", False),
        ("UNKNOWN", False),
        ("", False),
        ("Proprietary", False),
    ],
)
def test_resolve(raw: str, expected: bool, policy: Policy) -> None:
    assert resolve(raw, policy)[0] is expected


# --- Hela kontrollen ---


def test_svartlistade_paket_nekas_aven_med_tillaten_licens(policy: Policy) -> None:
    report = check(
        [
            Package("node", "ag-grid-enterprise", "34.0.0", "MIT"),
            Package("node", "@ag-grid-enterprise/charts", "34.0.0", "MIT"),
            Package("python", "VectorBTPro", "2026.1", "MIT"),
            Package("node", "ag-grid-community", "34.0.0", "MIT"),
        ],
        policy,
    )
    denied = {r.package.name for r in report.violations}
    assert denied == {"ag-grid-enterprise", "@ag-grid-enterprise/charts", "VectorBTPro"}
    assert all("svartlistat" in r.reason for r in report.violations)


def test_override_med_motivering_godkanns(policy: Policy) -> None:
    report = check([Package("python", "Trasig-Metadata", "1.0", "UNKNOWN")], policy)
    assert report.violations == []
    assert "override" in report.results[0].reason


def test_override_utan_motivering_avvisas(tmp_path: Path) -> None:
    path = tmp_path / "licenses.toml"
    path.write_text(
        '[allowed]\nspdx=["MIT"]\n[[overrides]]\necosystem="python"\npackage="x"\nlicense="MIT"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="motivering"):
        Policy.load(path)


def test_okand_licens_ar_ett_brott(policy: Policy) -> None:
    report = check([Package("python", "nytt-paket", "0.1", "UNKNOWN")], policy)
    assert len(report.violations) == 1


# --- Inläsning ---


def test_parse_pip_licenses() -> None:
    pkgs = parse_pip_licenses([{"Name": "fastapi", "Version": "1.0", "License": "MIT"}])
    assert pkgs == [Package("python", "fastapi", "1.0", "MIT")]


def test_parse_pnpm_licenses() -> None:
    data: dict[str, list[dict[str, object]]] = {
        "MIT": [{"name": "react", "versions": ["19.0.0"], "license": "MIT"}],
        "(MIT OR CC0-1.0)": [{"name": "type-fest", "versions": ["4.0.0", "4.1.0"]}],
    }
    pkgs = parse_pnpm_licenses(data)
    assert Package("node", "react", "19.0.0", "MIT") in pkgs
    assert Package("node", "type-fest", "4.0.0, 4.1.0", "(MIT OR CC0-1.0)") in pkgs


# --- Kommandoraden ---


def _write(tmp_path: Path, name: str, data: object) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_main_ok(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    py = _write(tmp_path, "py.json", [{"Name": "fastapi", "Version": "1", "License": "MIT"}])
    node = _write(tmp_path, "node.json", {"MIT": [{"name": "react", "versions": ["19"]}]})
    code = main(["--policy", str(REPO_POLICY), "--python", str(py), "--node", str(node), "-v"])
    out = capsys.readouterr().out
    assert code == 0
    assert "2 beroenden kontrollerade (1 Python, 1 Node): 0 brott" in out


def test_main_nekar_enterprise_paket(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    node = _write(tmp_path, "node.json", {"MIT": [{"name": "ag-grid-enterprise"}]})
    assert main(["--policy", str(REPO_POLICY), "--node", str(node)]) == 1
    assert "FEL node   ag-grid-enterprise" in capsys.readouterr().out


def test_main_utan_paket_ar_ett_fel(tmp_path: Path) -> None:
    assert main(["--policy", str(REPO_POLICY)]) == 2


# --- Repots egen policy ---


def test_repots_policy_innehaller_svartlistan_fran_kostnad_md() -> None:
    policy = Policy.load(REPO_POLICY)
    for name in ("ag-grid-enterprise", "highcharts", "@tradingview/charting_library"):
        assert policy.denied_pattern("node", name) is not None, name
    assert policy.denied_pattern("python", "vectorbtpro") is not None
    assert "GPL-3.0-only" not in policy.allowed
