#!/usr/bin/env python3
"""The amber ('Lightning', tertiary) roles of the Material 3 theme, derived from the logo amber.

Tones are CIELAB L* (the "tone" of Material's HCT is L*) at the CIELAB hue of the logo amber #F2A21B, with the
chroma reduced until the colour is inside sRGB. The logo colours themselves are used where they fit: #F2A21B is the
amber container (surface) of the light theme, #FFB938 (the logo amber on dark) the amber content colour of the dark
theme. Prints the tones, the chosen roles and their WCAG contrast with every surface role of M3Theme.qml.
No arguments, standard library only.
"""
import json
import math
import os

D65 = (0.95047, 1.0, 1.08883)
M = ((0.4124564, 0.3575761, 0.1804375), (0.2126729, 0.7151522, 0.0721750), (0.0193339, 0.1191920, 0.9503041))
MI = ((3.2404542, -1.5371385, -0.4985314), (-0.9692660, 1.8760108, 0.0415560), (0.0556434, -0.2040259, 1.0572252))

# surface roles of components_m3/M3Theme.qml (unchanged by this script): light, dark
SURFACES = {
    'surface': ('#F8F9FF', '#111418'),
    'surfaceContainerLowest': ('#FFFFFF', '#0C0E13'),
    'surfaceContainerLow': ('#F2F3FA', '#191C20'),
    'surfaceContainer': ('#ECEEF4', '#1D2024'),
    'surfaceContainerHigh': ('#E7E8EE', '#282A2F'),
    'surfaceContainerHighest': ('#E1E2E8', '#33353A'),
    'surfaceDim': ('#D8DAE0', '#111418'),
    'surfaceBright': ('#F8F9FF', '#37393E'),
    'surfaceVariant': ('#DFE2EB', '#43474E'),
}


def to_lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def from_lin(c):
    return 255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)


def rgb(h):
    h = h.lstrip('#')
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def luminance(h):
    r, g, b = (to_lin(x) for x in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _f(t):
    return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116


def _fi(t):
    return t ** 3 if t ** 3 > 216 / 24389 else (116 * t - 16) / (24389 / 27)


def lch(h):
    lin = [to_lin(x) for x in rgb(h)]
    x, y, z = (sum(M[i][j] * lin[j] for j in range(3)) for i in range(3))
    fx, fy, fz = _f(x / D65[0]), _f(y / D65[1]), _f(z / D65[2])
    a, b = 500 * (fx - fy), 200 * (fy - fz)
    return 116 * fy - 16, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def tone(l_star, chroma, hue):
    """#RRGGBB of the CIELAB colour (l_star, chroma, hue), chroma reduced in 0.1 steps until in sRGB."""
    while True:
        a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
        fy = (l_star + 16) / 116
        xyz = (_fi(fy + a / 500) * D65[0], _fi(fy) * D65[1], _fi(fy - b / 200) * D65[2])
        lin = [sum(MI[i][j] * xyz[j] for j in range(3)) for i in range(3)]
        if all(-1e-9 <= c <= 1 + 1e-9 for c in lin) or chroma <= 0:
            return '#%02X%02X%02X' % tuple(round(min(255, max(0, from_lin(min(1, max(0, c)))))) for c in lin)
        chroma -= 0.1


def main():
    palette = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'brand', 'palette.json')))
    amber, amber_dark = palette['amber'], palette['amber_on_dark']
    l0, c0, h0 = lch(amber)
    print(f'logo amber {amber}: L*={l0:.2f} C={c0:.2f} h={h0:.2f}; on dark {amber_dark}: L*={lch(amber_dark)[0]:.2f}')
    t = {n: tone(n, c0, h0) for n in (10, 20, 30, 40, 80, 90)}
    print('tones:', ', '.join(f'T{k} {v}' for k, v in t.items()))
    roles = {
        'light': {'tertiary': t[40], 'tertiaryOn': '#FFFFFF', 'tertiaryContainer': amber, 'tertiaryContainerOn': t[10]},
        'dark': {'tertiary': amber_dark, 'tertiaryOn': t[20], 'tertiaryContainer': t[30], 'tertiaryContainerOn': t[90]},
    }
    for i, mode in enumerate(('light', 'dark')):
        r = roles[mode]
        print(f'\n{mode}: ' + ', '.join(f'{k} {v}' for k, v in r.items()))
        print(f'  tertiaryContainerOn / tertiaryContainer {contrast(r["tertiaryContainerOn"], r["tertiaryContainer"]):.2f}')
        print(f'  tertiary / tertiaryContainer {contrast(r["tertiary"], r["tertiaryContainer"]):.2f}')
        print(f'  tertiaryOn / tertiary {contrast(r["tertiaryOn"], r["tertiary"]):.2f}')
        for fg in ('tertiary', 'tertiaryContainerOn'):
            cells = ', '.join(f'{s} {contrast(r[fg], v[i]):.2f}' for s, v in SURFACES.items())
            print(f'  {fg} on: {cells}')


if __name__ == '__main__':
    main()
