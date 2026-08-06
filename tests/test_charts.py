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
