"""Licens- och kostnadskontroll för alla beroenden.

Läser licensdata från `pip-licenses --format=json` (Python) och
`pnpm licenses list --json` (Node), jämför mot `config/licenses.toml`
och avslutar med felkod om något beroende bryter mot policyn.

Principen är att neka det som är okänt: en licens som inte kan tolkas
till en tillåten SPDX-identifierare är ett brott tills någon har tagit
ställning till den.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

Ecosystem = Literal["python", "node"]


@dataclass(frozen=True)
class Override:
    """Manuellt fastställd licens för ett paket med bristfällig metadata."""

    ecosystem: Ecosystem
    package: str
    license: str
    reason: str


@dataclass(frozen=True)
class Policy:
    """Licenspolicy inläst från TOML."""

    allowed: frozenset[str]
    aliases: dict[str, str]
    overrides: tuple[Override, ...]
    denied: dict[Ecosystem, tuple[str, ...]]

    @classmethod
    def load(cls, path: Path) -> Policy:
        """Läser och validerar policyfilen."""
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        overrides = []
        for raw in data.get("overrides", []):
            if not raw.get("reason"):
                msg = f"Override för {raw.get('package')} saknar motivering (reason)"
                raise ValueError(msg)
            overrides.append(
                Override(
                    ecosystem=raw["ecosystem"],
                    package=raw["package"],
                    license=raw["license"],
                    reason=raw["reason"],
                )
            )
        denied = data.get("denied", {})
        return cls(
            allowed=frozenset(data["allowed"]["spdx"]),
            aliases=dict(data.get("aliases", {})),
            overrides=tuple(overrides),
            denied={
                "python": tuple(denied.get("python", [])),
                "node": tuple(denied.get("node", [])),
            },
        )

    def override_for(self, ecosystem: Ecosystem, package: str) -> Override | None:
        """Returnerar en eventuell override för paketet."""
        for o in self.overrides:
            if o.ecosystem == ecosystem and _norm_name(ecosystem, o.package) == _norm_name(
                ecosystem, package
            ):
                return o
        return None

    def denied_pattern(self, ecosystem: Ecosystem, package: str) -> str | None:
        """Returnerar mönstret som svartlistar paketet, om något."""
        name = _norm_name(ecosystem, package)
        for pattern in self.denied[ecosystem]:
            if fnmatchcase(name, _norm_name(ecosystem, pattern)):
                return pattern
        return None


@dataclass(frozen=True)
class Package:
    """Ett installerat beroende och dess angivna licens."""

    ecosystem: Ecosystem
    name: str
    version: str
    license: str


@dataclass
class Result:
    """Utfallet för ett paket."""

    package: Package
    ok: bool
    reason: str
    resolved: str = ""


@dataclass
class Report:
    """Samlat resultat för alla paket."""

    results: list[Result] = field(default_factory=list)

    @property
    def violations(self) -> list[Result]:
        """Alla paket som bryter mot policyn."""
        return [r for r in self.results if not r.ok]


def _norm_name(ecosystem: Ecosystem, name: str) -> str:
    # PEP 503-normalisering för Python, exakta namn (gemener) för Node.
    if ecosystem == "python":
        return re.sub(r"[-_.]+", "-", name).lower()
    return name.lower()


# --- SPDX-uttryck ---------------------------------------------------------

_TOKEN = re.compile(r"\s*(\(|\)|\bAND\b|\bOR\b|\bWITH\b|[^\s()]+)", re.IGNORECASE)


class LicenseExpressionError(ValueError):
    """Licensuttrycket kunde inte tolkas."""


def _tokenize(expr: str) -> list[str]:
    tokens: list[str] = []
    pos = 0
    while pos < len(expr):
        m = _TOKEN.match(expr, pos)
        if not m:
            break
        tokens.append(m.group(1))
        pos = m.end()
    return tokens


def evaluate_expression(expr: str, is_allowed: Callable[[str], bool]) -> bool:
    """Utvärderar ett SPDX-uttryck. OR: något led räcker. AND: alla led krävs.

    `X WITH undantag` bedöms utifrån X, eftersom undantag bara utökar rättigheter.
    """
    tokens = _tokenize(expr)
    if not tokens:
        raise LicenseExpressionError("tomt licensuttryck")
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        if pos >= len(tokens):
            raise LicenseExpressionError(f"oväntat slut i {expr!r}")
        tok = tokens[pos]
        pos += 1
        return tok

    def parse_or() -> bool:
        value = parse_and()
        while (tok := peek()) is not None and tok.upper() == "OR":
            take()
            rhs = parse_and()
            value = value or rhs
        return value

    def parse_and() -> bool:
        value = parse_atom()
        while (tok := peek()) is not None and tok.upper() == "AND":
            take()
            rhs = parse_atom()
            value = value and rhs
        return value

    def parse_atom() -> bool:
        tok = take()
        if tok == "(":
            value = parse_or()
            if take() != ")":
                raise LicenseExpressionError(f"saknar ')' i {expr!r}")
            return value
        if tok in (")",) or tok.upper() in ("AND", "OR", "WITH"):
            raise LicenseExpressionError(f"oväntat {tok!r} i {expr!r}")
        if (nxt := peek()) is not None and nxt.upper() == "WITH":
            take()
            take()  # undantagets namn
        return is_allowed(tok)

    result = parse_or()
    if pos != len(tokens):
        raise LicenseExpressionError(f"överblivna delar i {expr!r}")
    return result


class _Predicate:
    """Avgör om en enskild licensidentifierare är tillåten."""

    def __init__(self, policy: Policy) -> None:
        self._allowed = {s.lower() for s in policy.allowed}

    def __call__(self, spdx_id: str) -> bool:
        return spdx_id.lower() in self._allowed


def resolve(raw: str, policy: Policy) -> tuple[bool, str]:
    """Tolkar en angiven licenssträng. Returnerar (tillåten, beskrivning).

    pip-licenses slår ihop flera källor med '; ' (t.ex. 'MIT; MIT License'
    eller 'Apache Software License; MIT License' för dubbellicens). Varje
    del ses som ett alternativ: minst en del måste vara tillåten.
    """
    predicate = _Predicate(policy)
    alias_lower = {k.lower(): v for k, v in policy.aliases.items()}
    parts = [p.strip() for p in raw.split(";") if p.strip()]
    if not parts:
        return False, "licens saknas"
    tried: list[str] = []
    for part in parts:
        if part.upper() in ("UNKNOWN", "UNLICENSED", "SEE LICENSE IN LICENSE"):
            tried.append(part)
            continue
        expr = alias_lower.get(part.lower(), part)
        try:
            if evaluate_expression(expr, predicate):
                return True, expr
        except LicenseExpressionError:
            pass
        tried.append(expr)
    return False, "ej tillåten eller okänd: " + " | ".join(tried)


def check(packages: list[Package], policy: Policy) -> Report:
    """Kontrollerar alla paket mot policyn."""
    report = Report()
    for pkg in sorted(packages, key=lambda p: (p.ecosystem, p.name.lower())):
        if pattern := policy.denied_pattern(pkg.ecosystem, pkg.name):
            report.results.append(Result(pkg, ok=False, reason=f"svartlistat ({pattern})"))
            continue
        if override := policy.override_for(pkg.ecosystem, pkg.name):
            ok, desc = resolve(override.license, policy)
            report.results.append(
                Result(pkg, ok=ok, reason=f"override: {override.reason}", resolved=desc)
            )
            continue
        ok, desc = resolve(pkg.license, policy)
        report.results.append(Result(pkg, ok=ok, reason="" if ok else desc, resolved=desc))
    return report


# --- Inläsning av verktygens JSON -----------------------------------------


def parse_pip_licenses(data: list[dict[str, str]]) -> list[Package]:
    """Tolkar utdata från `pip-licenses --format=json`."""
    return [Package("python", d["Name"], d.get("Version", ""), d.get("License", "")) for d in data]


def parse_pnpm_licenses(data: dict[str, list[dict[str, object]]]) -> list[Package]:
    """Tolkar utdata från `pnpm licenses list --json` (grupperad per licens)."""
    packages: list[Package] = []
    for group_license, entries in data.items():
        for entry in entries:
            versions = entry.get("versions") or []
            version = ", ".join(str(v) for v in versions) if isinstance(versions, list) else ""
            lic = entry.get("license") or group_license
            packages.append(Package("node", str(entry["name"]), version, str(lic)))
    return packages


def format_report(report: Report, verbose: bool) -> str:
    """Formaterar rapporten som text."""
    lines: list[str] = []
    rows = report.results if verbose else report.violations
    if rows:
        width = max(len(r.package.name) for r in rows)
        for r in rows:
            status = "OK  " if r.ok else "FEL "
            detail = r.resolved if r.ok else r.reason
            note = f"  [{r.reason}]" if r.ok and r.reason else ""
            lines.append(
                f"{status}{r.package.ecosystem:6} {r.package.name:<{width}} "
                f"{r.package.version:12} {detail}{note}"
            )
    n_py = sum(1 for r in report.results if r.package.ecosystem == "python")
    n_node = len(report.results) - n_py
    lines.append(
        f"\n{len(report.results)} beroenden kontrollerade ({n_py} Python, {n_node} Node): "
        f"{len(report.violations)} brott mot licenspolicyn."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Kommandorad: returnerar 1 om något beroende bryter mot policyn."""
    parser = argparse.ArgumentParser(description="Licens- och kostnadskontroll")
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--python", type=Path, help="JSON från pip-licenses")
    parser.add_argument("--node", type=Path, help="JSON från pnpm licenses list")
    parser.add_argument("-v", "--verbose", action="store_true", help="visa alla paket")
    args = parser.parse_args(argv)

    policy = Policy.load(args.policy)
    packages: list[Package] = []
    if args.python:
        packages += parse_pip_licenses(json.loads(args.python.read_text(encoding="utf-8")))
    if args.node:
        packages += parse_pnpm_licenses(json.loads(args.node.read_text(encoding="utf-8")))
    if not packages:
        print("Inga beroenden att kontrollera. Fel i anropet?", file=sys.stderr)
        return 2

    report = check(packages, policy)
    print(format_report(report, verbose=args.verbose))
    return 1 if report.violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
