import importlib.util
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_docs_charts", REPO / "docs" / "site" / "build_docs.py")
bd = importlib.util.module_from_spec(spec)
sys.modules["build_docs_charts"] = bd
spec.loader.exec_module(bd)

RECORD = (REPO / bd.BUILD_TIMING).read_text()
DATA = bd.parse_build_timing(RECORD)


def with_samples(side: str, samples: str, summary: tuple[str, str, str]) -> str:
    row = re.search(rf"^\| {side} \| [0-9., ]+ \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \|$", RECORD, re.M).group(0)
    return RECORD.replace(row, f"| {side} | {samples} | {summary[0]} | {summary[1]} | {summary[2]} |")


class Parsing(unittest.TestCase):
    def test_every_recorded_sample_is_read_exactly(self):
        self.assertEqual(DATA["sides"]["baseline"]["samples"], [0.396, 0.365, 0.393, 0.511, 0.450, 0.505, 0.434])
        self.assertEqual(DATA["sides"]["candidate"]["samples"], [0.338, 0.341, 0.405, 0.388, 0.391, 0.424, 0.424])
        self.assertEqual((DATA["verdict"], DATA["reason"]), ("INCONCLUSIVE", "ranges_overlap_or_touch"))

    def test_a_summary_that_does_not_match_its_samples_fails_the_build(self):
        with self.assertRaises(SystemExit):
            bd.parse_build_timing(with_samples("baseline", "0.396, 0.365, 0.393", ("0.365", "0.434", "0.511")))

    def test_a_missing_row_fails_the_build(self):
        with self.assertRaises(SystemExit):
            bd.parse_build_timing(RECORD.replace("| candidate |", "| other |"))


class Chart(unittest.TestCase):
    def test_one_marker_per_sample_and_a_text_alternative(self):
        svg = bd.timing_svg(DATA["sides"])
        self.assertEqual(svg.count("<circle"), 7)
        self.assertEqual(svg.count("<path"), 7)
        self.assertIn('role="img"', svg)
        self.assertIn("<title", svg)
        self.assertIn("<desc", svg)
        self.assertIn("The two ranges overlap", svg)

    def test_the_description_follows_the_data_not_a_fixed_sentence(self):
        far = {"baseline": {"samples": [1.0, 1.1], "min": 1.0, "median": 1.05, "max": 1.1},
               "candidate": {"samples": [0.5, 0.6], "min": 0.5, "median": 0.55, "max": 0.6}}
        self.assertFalse(bd.ranges_overlap(far))
        self.assertIn("do not overlap", bd.timing_svg(far))

    def test_every_marker_sits_inside_the_plot_area(self):
        svg = bd.timing_svg(DATA["sides"])
        for cx in re.findall(r'<circle cx="([0-9.]+)"', svg):
            self.assertTrue(110 <= float(cx) <= 610, cx)


class Page(unittest.TestCase):
    page = bd.build_timing_page(RECORD, "abc1234")

    def test_the_page_carries_table_method_environment_revision_and_limits(self):
        for part in ("## Data", "## Method", "## Environment and revision", "## Limits", "abc1234", "0.396, 0.365", "INCONCLUSIVE"):
            self.assertIn(part, self.page)

    def test_the_revision_is_not_invented_without_history(self):
        self.assertIn("not available in this build", bd.build_timing_page(RECORD, None))

    def test_it_does_not_claim_an_improvement_and_says_the_arev_is_unverified(self):
        self.assertIn("No improvement is claimed", self.page)
        self.assertIn("NOT_VERIFIED", self.page)

    def test_the_page_is_staged_and_has_a_zh_tw_pointer(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            old, bd.OUT = bd.OUT, Path(d) / "out"
            try:
                written = set(bd.stage())
            finally:
                bd.OUT = old
        self.assertIn("benchmarks/build-timing.md", written)
        self.assertIn("zh-TW/benchmarks/build-timing.md", written)


if __name__ == "__main__":
    unittest.main()
