import re
import xml.etree.ElementTree as ET

from cfb_reports.render.charts import PALETTE, bar_chart, scatter_map


def test_bar_chart_is_well_formed_svg():
    ET.fromstring(bar_chart([("MI", 33), ("CA", 10)], title="Home states"))


def test_bar_chart_renders_one_rect_per_datum():
    svg = bar_chart([("MI", 33), ("CA", 10), ("IL", 9)], title="t")
    assert svg.count("<rect") >= 3


def test_bar_chart_includes_labels_and_title():
    svg = bar_chart([("MI", 33)], title="Home states")
    assert "Home states" in svg
    assert ">MI<" in svg


def test_bar_chart_escapes_markup_in_labels():
    svg = bar_chart([("<script>", 1)], title="t")
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_bar_chart_handles_empty_data():
    svg = bar_chart([], title="Nothing")
    ET.fromstring(svg)
    assert "No data" in svg


def test_bar_chart_handles_all_zero_values_without_dividing_by_zero():
    svg = bar_chart([("A", 0), ("B", 0)], title="t")
    ET.fromstring(svg)


def test_bar_chart_uses_currentcolor_so_it_themes():
    # Charts must read correctly in both light and dark artifact themes.
    assert "currentColor" in bar_chart([("A", 1)], title="t")


def test_scatter_map_is_well_formed_and_plots_points():
    svg = scatter_map(
        [{"lat": 42.3, "lon": -83.0, "city": "Detroit"}, {"lat": 34.0, "lon": -118.2}],
        title="Hometowns",
    )
    ET.fromstring(svg)
    assert len(re.findall(r"<circle", svg)) == 2


def test_scatter_map_skips_points_missing_coordinates():
    svg = scatter_map([{"lat": 42.3, "lon": -83.0}, {"lat": None, "lon": None}], title="t")
    assert len(re.findall(r"<circle", svg)) == 1


def test_scatter_map_handles_empty_input():
    ET.fromstring(scatter_map([], title="t"))


def test_scatter_map_handles_a_single_point_without_dividing_by_zero():
    ET.fromstring(scatter_map([{"lat": 42.3, "lon": -83.0}], title="t"))


def test_palette_has_distinct_colors():
    assert len(set(PALETTE)) == len(PALETTE)


# -- negative values are real: any margin or differential goes both ways ----


def test_bar_chart_never_emits_a_negative_rect_height():
    # A negative height is invalid SVG and renders as nothing.
    svg = bar_chart([("W1", -20.0), ("W2", 3.5), ("W3", -6.0)], title="Point differential")
    ET.fromstring(svg)
    heights = [float(h) for h in re.findall(r'height="(-?[\d.]+)"', svg)]
    assert heights, "expected bars"
    assert all(h >= 0 for h in heights)


def test_bar_chart_places_the_baseline_between_positive_and_negative_bars():
    svg = bar_chart([("up", 10.0), ("down", -10.0)], title="t")
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    baseline = float(root.find(f"{ns}line").get("y1"))
    rects = root.findall(f"{ns}rect")
    up, down = (float(r.get("y")) for r in rects)
    # The positive bar sits above the baseline, the negative one below it.
    assert up < baseline <= down


def test_bar_chart_all_negative_values_still_render():
    svg = bar_chart([("a", -3.0), ("b", -9.0)], title="t")
    ET.fromstring(svg)
    assert all(float(h) >= 0 for h in re.findall(r'height="(-?[\d.]+)"', svg))


def test_bar_chart_positive_only_data_is_unchanged_in_spirit():
    # The common case still draws bars rising from a bottom baseline.
    svg = bar_chart([("a", 5.0), ("b", 10.0)], title="t")
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    baseline = float(root.find(f"{ns}line").get("y1"))
    assert all(float(r.get("y")) <= baseline for r in root.findall(f"{ns}rect"))
