import unittest
from collections import Counter

from generate_aggregation_items import describe_skipped


class GenerateAggregationItemsTests(unittest.TestCase):
    def test_describe_skipped_suppresses_exact_covered_rules(self) -> None:
        units_by_ingredient = {
            "cabbage": Counter({"g": 2, "head": 1, "half": 1, "ea": 1}),
        }
        aggregation = {
            "ingredients": {
                "cabbage": {
                    "output_unit": "half",
                    "conversions": {
                        "g": 0.0033,
                        "head": 2,
                        "half": 1,
                        "ea": 2,
                    },
                },
            },
        }

        self.assertEqual(describe_skipped(units_by_ingredient, aggregation), [])

    def test_describe_skipped_suppresses_contains_covered_rules(self) -> None:
        units_by_ingredient = {
            "beef stock": Counter({"cube": 1, "cubes": 1}),
        }
        aggregation = {
            "contains": {
                "stock": {
                    "output_unit": "cube",
                    "conversions": {
                        "cube": 1,
                        "cubes": 1,
                    },
                },
            },
        }

        self.assertEqual(describe_skipped(units_by_ingredient, aggregation), [])

    def test_describe_skipped_keeps_uncovered_rules(self) -> None:
        units_by_ingredient = {
            "garlic": Counter({"clove": 1, "head": 1}),
        }
        aggregation = {
            "ingredients": {
                "garlic": {
                    "output_unit": "clove",
                    "conversions": {
                        "clove": 1,
                    },
                },
            },
        }

        self.assertEqual(
            describe_skipped(units_by_ingredient, aggregation),
            ["garlic: clove, head"],
        )


if __name__ == "__main__":
    unittest.main()
