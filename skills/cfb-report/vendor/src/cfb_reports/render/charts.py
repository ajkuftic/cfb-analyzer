"""SVG chart components.

Charts are emitted as self-contained SVG strings so a published artifact needs
no external libraries. Text and axes use `currentColor` so charts invert
correctly with the viewer's light or dark theme; only data marks carry explicit
colors.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape

#: Colorblind-safe categorical palette.
PALETTE: tuple[str, ...] = (
    "#3b7dd8", "#e07a3f", "#3fa46a", "#c2504a",
    "#8a6bbf", "#b5793f", "#d06fa8", "#6f8fa8",
)


def _empty(width: int, height: int, title: str, message: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(title)}">'
        f'<text x="{width // 2}" y="{height // 2}" text-anchor="middle" '
        f'fill="currentColor" font-size="14" opacity="0.6">{escape(message)}</text>'
        "</svg>"
    )


def bar_chart(
    data: Sequence[tuple[str, float]],
    *,
    title: str,
    width: int = 640,
    height: int = 320,
) -> str:
    if not data:
        return _empty(width, height, title, "No data")

    pad_left, pad_top, pad_bottom, pad_right = 48, 36, 40, 16
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom
    slot = plot_w / len(data)
    bar_w = max(slot * 0.7, 1)

    # Negative values are real for any margin or differential — point
    # differential, rating gaps, year-over-year change — so the baseline sits
    # at zero and bars grow either way. A bottom-anchored baseline would emit
    # a negative rect height, which is invalid SVG and renders as nothing.
    values = [value for _, value in data]
    low = min(0.0, min(values))
    high = max(0.0, max(values))
    span = (high - low) or 1.0
    zero_y = pad_top + plot_h * (high / span)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(title)}">',
        f'<text x="{pad_left}" y="20" fill="currentColor" font-size="14" '
        f'font-weight="600">{escape(title)}</text>',
        f'<line x1="{pad_left}" y1="{zero_y:.1f}" x2="{width - pad_right}" '
        f'y2="{zero_y:.1f}" stroke="currentColor" opacity="0.3"/>',
    ]
    for index, (label, value) in enumerate(data):
        value_y = pad_top + plot_h * ((high - value) / span)
        top = min(value_y, zero_y)
        bar_h = abs(value_y - zero_y)
        x = pad_left + index * slot + (slot - bar_w) / 2
        color = PALETTE[index % len(PALETTE)]
        parts.append(
            f'<rect x="{x:.1f}" y="{top:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
            f'fill="{color}" rx="2"><title>{escape(str(label))}: {value}</title></rect>'
        )
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{pad_top + plot_h + 16}" text-anchor="middle" '
            f'fill="currentColor" font-size="11">{escape(str(label))}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def scatter_map(
    points: Sequence[Mapping[str, object]],
    *,
    title: str,
    width: int = 640,
    height: int = 400,
) -> str:
    usable = [
        p for p in points if p.get("lat") is not None and p.get("lon") is not None
    ]
    if not usable:
        return _empty(width, height, title, "No geocoded locations")

    lats = [float(p["lat"]) for p in usable]
    lons = [float(p["lon"]) for p in usable]
    # A single point, or a perfectly aligned set, would give a zero span.
    lat_span = (max(lats) - min(lats)) or 1.0
    lon_span = (max(lons) - min(lons)) or 1.0
    pad = 40

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(title)}">',
        f'<text x="{pad}" y="20" fill="currentColor" font-size="14" '
        f'font-weight="600">{escape(title)}</text>',
    ]
    for point in usable:
        x = pad + (float(point["lon"]) - min(lons)) / lon_span * (width - 2 * pad)
        y = height - pad - (float(point["lat"]) - min(lats)) / lat_span * (height - 2 * pad)
        label = escape(str(point.get("city") or ""))
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{PALETTE[0]}" '
            f'opacity="0.75"><title>{label}</title></circle>'
        )
    parts.append("</svg>")
    return "".join(parts)
