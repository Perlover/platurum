"""The sat display rule of BR-31 (owner, 19.11.2026), typed here from the board item, never taken from the app:

    [whole BTC together, no spaces] space [exactly 8 sat digits grouped 2-3-3]
    below 1 BTC: only the sat part, without leading zeros

BR-31's own examples: 23 BTC -> `23 00 000 000`; 1234.56789012 BTC -> `1234 56 789 012`; 1.5 BTC -> `1 50 000 000`;
0.2 BTC -> `20 000 000`; 20 000 sat -> `20 000`.
"""
import re
from decimal import Decimal

SATS_PER_BTC = 100_000_000
_SPACES = re.compile('[ \u00a0\u202f\u2009]+')


def btc_to_sat(btc) -> int:
    """an amount in BTC as bitcoind's RPC gives it (a JSON number or string) -> integer sat, exactly"""
    d = Decimal(str(btc)) * SATS_PER_BTC
    if d != d.to_integral_value():
        raise ValueError(f'not a whole number of sat: {btc}')
    return int(d)


def _group(digits: str) -> str:
    """groups of three from the right"""
    out = []
    while len(digits) > 3:
        out.insert(0, digits[-3:])
        digits = digits[:-3]
    out.insert(0, digits)
    return ' '.join(out)


def format_sat(sat: int) -> str:
    if sat < 0:
        raise ValueError('negative amount')
    whole, part = divmod(sat, SATS_PER_BTC)
    if whole == 0:
        return _group(str(part))
    p = f'{part:08d}'
    return f'{whole} {p[:2]} {p[2:5]} {p[5:]}'


def normalize(text: str) -> str:
    """spaces of every kind (space, U+00A0, U+202F, U+2009) become one space; the ends trimmed"""
    return _SPACES.sub(' ', text).strip()
