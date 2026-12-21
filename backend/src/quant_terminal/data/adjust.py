"""Justering av råpriser för splittar och utdelningar (ADR-0003).

För varje dag i beräknas en händelsefaktor som gäller alla *tidigare* dagar:

    f_i = (1 / split_i) * (1 - div_i / (close_{i-1} / split_i))

Föregående dags stängning räknas om till dag i:s aktieantal, så att en split och en
utdelning samma dag blir rätt. Den justerade kursen för dag i är råpriset gånger
produkten av alla faktorer *efter* dag i. Justeringen gäller alltså relativt den sista
dagen i datan, precis som källornas egna justerade kurser.

Exempel (den syntetiska fixturen): stängning 402 den 2 nov, utdelning 0,50 per 3 nov
och 4:1-split 5 nov ger 402 * (1 - 0,5/402) / 4 = 100,375.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


def event_factors(close: FloatArray, div_cash: FloatArray, split_factor: FloatArray) -> FloatArray:
    """Faktorn för varje dags händelser, tillämpad på alla tidigare dagar. Dag 0 får 1."""
    prev_close = np.empty_like(close)
    prev_close[0] = np.nan
    prev_close[1:] = close[:-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        dividend_part = np.where(div_cash > 0, 1.0 - div_cash / (prev_close / split_factor), 1.0)
    factors = (1.0 / split_factor) * dividend_part
    factors[0] = 1.0
    return np.asarray(factors, dtype=np.float64)


def cumulative_adjustment(factors: FloatArray) -> FloatArray:
    """Produkten av alla faktorer efter respektive dag (sista dagen får 1)."""
    after = np.ones_like(factors)
    after[:-1] = np.cumprod(factors[::-1])[::-1][1:]
    return after


def split_adjustment(split_factor: FloatArray) -> FloatArray:
    """Produkten av alla splitfaktorer efter respektive dag, för justering av volym."""
    after = np.ones_like(split_factor)
    after[:-1] = np.cumprod(split_factor[::-1])[::-1][1:]
    return after
