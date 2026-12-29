"""Hur mycket man kan lita på en Sharpekvot (#70).

- **Probabilistic Sharpe Ratio** (Bailey och López de Prado 2012): sannolikheten att
  den verkliga Sharpekvoten är över ett tröskelvärde, givet seriens längd, skevhet och
  kurtosis. Tjocka svansar och negativ skevhet gör en uppmätt Sharpe mindre säker.
- **Deflated Sharpe Ratio** (Bailey och López de Prado 2014): samma sannolikhet, men
  tröskeln är den högsta Sharpe man kan vänta sig av ren tur bland N prövade varianter
  vars Sharpekvoter har spridningen V. Fler varianter ger en högre tröskel.
- **Minsta mätperiod** (minimum track record length): hur många dagar som behövs för
  att Sharpe ska vara över tröskeln med en viss säkerhet.

Formlerna räknar med Sharpe per dag (inte i årstakt) och kurtosis (inte överskott).
Normalfördelningen kommer ur standardbiblioteket, så inga nya beroenden behövs.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from statistics import NormalDist

import numpy as np
import pandas as pd

from quant_terminal.backtest.metrics import TRADING_DAYS

EULER_GAMMA = 0.5772156649015329
CONFIDENCE = 0.95
MIN_OBSERVATIONS = 30  # färre dagar än så ger inga säkra skattningar av skevhet och kurtosis
_NORMAL = NormalDist()
_TINY = 1e-14


@dataclass(frozen=True)
class Moments:
    """Sharpe per dag och fördelningens form för en serie med dagsavkastning."""

    observations: int
    sharpe: float  # per dag
    skewness: float
    kurtosis: float  # 3 för normalfördelning


def moments(returns: pd.Series | np.ndarray) -> Moments | None:
    """Sharpe per dag, skevhet och kurtosis. None om serien är för kort eller saknar variation."""
    r = np.asarray(returns, dtype=np.float64)
    r = r[np.isfinite(r)]
    n = len(r)
    if n < MIN_OBSERVATIONS:
        return None
    std = float(r.std(ddof=1))
    if std <= _TINY:
        return None
    centered = r - r.mean()
    m2 = float(np.mean(centered**2))
    skew = float(np.mean(centered**3)) / m2**1.5
    kurt = float(np.mean(centered**4)) / m2**2
    return Moments(observations=n, sharpe=float(r.mean()) / std, skewness=skew, kurtosis=kurt)


def _sharpe_std(sharpe: float, skewness: float, kurtosis: float) -> float:
    """Faktorn för hur osäker en uppmätt Sharpe är, givet fördelningens form."""
    value = 1.0 - skewness * sharpe + (kurtosis - 1.0) / 4.0 * sharpe**2
    return math.sqrt(max(value, _TINY))


def probabilistic_sharpe(
    sharpe: float, threshold: float, observations: int, skewness: float, kurtosis: float
) -> float:
    """Sannolikheten att den verkliga Sharpe (per dag) är över `threshold` (per dag)."""
    z = (sharpe - threshold) * math.sqrt(observations - 1) / _sharpe_std(sharpe, skewness, kurtosis)
    return _NORMAL.cdf(z)


def expected_max_sharpe(trials: int, variance: float) -> float:
    """Förväntad högsta Sharpe (per dag) bland `trials` varianter utan verklig förmåga.

    `variance` är spridningen (varians) i Sharpe per dag mellan varianterna.
    """
    if trials <= 1 or variance <= 0:
        return 0.0
    first = (1.0 - EULER_GAMMA) * _NORMAL.inv_cdf(1.0 - 1.0 / trials)
    second = EULER_GAMMA * _NORMAL.inv_cdf(1.0 - 1.0 / (trials * math.e))
    return math.sqrt(variance) * (first + second)


def min_track_record(
    sharpe: float,
    threshold: float,
    skewness: float,
    kurtosis: float,
    confidence: float = CONFIDENCE,
) -> float | None:
    """Antal dagar som behövs för att Sharpe ska vara över tröskeln med given säkerhet.

    None när den uppmätta Sharpe inte är över tröskeln: då räcker ingen längd.
    """
    if sharpe <= threshold:
        return None
    z = _NORMAL.inv_cdf(confidence)
    factor = _sharpe_std(sharpe, skewness, kurtosis) ** 2
    return 1.0 + factor * (z / (sharpe - threshold)) ** 2


@dataclass(frozen=True)
class SharpeSignificance:
    """Hur säker körningens Sharpe är, i ord och siffror.

    Sharpe-värdena är i årstakt. Sannolikheterna är mellan 0 och 1.
    """

    observations: int
    sharpe: float  # i årstakt
    skewness: float
    kurtosis: float
    psr: float  # P(verklig Sharpe > 0)
    trials: int  # antal prövade varianter av strategin
    trial_sharpe_std: float | None  # spridningen i årstakt mellan varianterna
    expected_max_sharpe: float  # högsta Sharpe av ren tur bland varianterna, i årstakt
    dsr: float  # P(verklig Sharpe > den förväntade högsta av tur)
    min_track_record_days: float | None  # dagar som behövs för PSR >= 95 %
    min_track_record_years: float | None
    verdict: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _verdict(psr: float, dsr: float, trials: int) -> str:
    if psr < CONFIDENCE:
        return (
            f"Inte säkert skild från noll: {psr * 100:.0f} % sannolikhet att den verkliga "
            "Sharpe är över 0. Serien är för kort eller för ojämn för slutsatser."
        )
    if dsr >= CONFIDENCE:
        return (
            f"Håller även efter {trials} prövade varianter: {dsr * 100:.0f} % sannolikhet att "
            "den verkliga Sharpe är över vad den bästa av dem skulle nå av ren tur."
        )
    return (
        f"Säkert över noll ({psr * 100:.0f} %), men inte efter {trials} prövade varianter: "
        f"bara {dsr * 100:.0f} % sannolikhet att den slår vad den bästa skulle nå av tur. "
        "Pröva på en period som inte har använts (testperioden eller walk-forward)."
    )


def sharpe_significance(
    returns: pd.Series | np.ndarray,
    *,
    trials: int,
    trial_sharpes: Sequence[float] = (),
) -> SharpeSignificance | None:
    """PSR, DSR och minsta mätperiod för en serie dagsavkastning.

    `trials` är antalet olika varianter av strategin som har prövats (minst 1).
    `trial_sharpes` är deras Sharpe i årstakt, för spridningen mellan varianterna.
    Med färre än två mäts spridningen i stället som osäkerheten i den egna Sharpe.
    None om serien är för kort eller saknar variation.
    """
    m = moments(returns)
    if m is None:
        return None
    notes: list[str] = []
    trials = max(int(trials), 1)
    scale = math.sqrt(TRADING_DAYS)
    finite = [s / scale for s in trial_sharpes if s is not None and math.isfinite(s)]
    if len(finite) >= 2:  # noqa: PLR2004  # minst två värden för en varians
        variance = float(np.var(finite, ddof=1))
        trial_std: float | None = math.sqrt(variance) * scale
    else:
        # Utan andra varianter: hur mycket Sharpe varierar av slumpen för denna serie.
        variance = _sharpe_std(m.sharpe, m.skewness, m.kurtosis) ** 2 / (m.observations - 1)
        trial_std = None
        if trials > 1:
            notes.append(
                "för få varianter med Sharpe för att mäta spridningen mellan dem: "
                "osäkerheten i den egna Sharpe används i stället"
            )
    if trials == 1:
        notes.append("bara en variant prövad: deflated Sharpe är samma som PSR mot 0")
    threshold = expected_max_sharpe(trials, variance)
    psr = probabilistic_sharpe(m.sharpe, 0.0, m.observations, m.skewness, m.kurtosis)
    dsr = probabilistic_sharpe(m.sharpe, threshold, m.observations, m.skewness, m.kurtosis)
    mtrl = min_track_record(m.sharpe, 0.0, m.skewness, m.kurtosis)
    if mtrl is None:
        notes.append("Sharpe är inte över 0: ingen mätperiod räcker")
    return SharpeSignificance(
        observations=m.observations,
        sharpe=m.sharpe * scale,
        skewness=m.skewness,
        kurtosis=m.kurtosis,
        psr=psr,
        trials=trials,
        trial_sharpe_std=trial_std,
        expected_max_sharpe=threshold * scale,
        dsr=dsr,
        min_track_record_days=mtrl,
        min_track_record_years=None if mtrl is None else mtrl / TRADING_DAYS,
        verdict=_verdict(psr, dsr, trials),
        notes=notes,
    )
