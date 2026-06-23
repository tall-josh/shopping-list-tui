import tempfile
import unittest
from collections import Counter
from decimal import Decimal
from pathlib import Path

from food_tui import (
    AggregationRule,
    AggregationConfig,
    ShoppingListApp,
    aggregate_ingredients,
    load_aggregation_config,
    load_meals,
    load_meal_file,
    load_preselected_counts,
    parse_cli_args,
    slugify_meal_name,
)


def make_aggregation_rule(output_unit: str, conversions: dict[str, str]) -> AggregationRule:
    return AggregationRule(
        output_unit=output_unit,
        conversions={unit: Decimal(multiplier) for unit, multiplier in conversions.items()},
    )


class FoodTuiTests(unittest.TestCase):
    def test_slugify_meal_name(self) -> None:
        self.assertEqual(slugify_meal_name("Butter Chicken"), "butter-chicken")
        self.assertEqual(slugify_meal_name("Paella "), "paella")

    def test_load_meal_file_reads_yaml_schema(self) -> None:
        content = (
            "name: Meal\n"
            "batch_size: 4\n"
            "ingredients:\n"
            "  - item: Rice\n"
            "    quantity: 2\n"
            "    unit: cup\n"
            "  - item: Beans\n"
            "    quantity: 1\n"
            "    unit: tin\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meal = load_meal_file(path)

        self.assertEqual(meal.slug, "meal")
        self.assertEqual(meal.name, "Meal")
        self.assertEqual(meal.batch_size, 4)
        self.assertEqual(len(meal.ingredients), 2)

    def test_load_meals_alphabetizes_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "z.yaml").write_text(
                "name: Zebra Pasta\ningredients:\n  - item: Pasta\n", encoding="utf-8"
            )
            (root / "a.yaml").write_text(
                "name: Apple Curry\ningredients:\n  - item: Apple\n", encoding="utf-8"
            )
            meals = load_meals(root)

        self.assertEqual([meal.name for meal in meals], ["Apple Curry", "Zebra Pasta"])

    def test_load_preselected_counts_reads_name_and_slug_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "zebra-pasta.yaml").write_text(
                "name: Zebra Pasta\ningredients:\n  - item: Pasta\n", encoding="utf-8"
            )
            (root / "apple-curry.yaml").write_text(
                "name: Apple Curry\ningredients:\n  - item: Apple\n", encoding="utf-8"
            )
            preload_path = root / "preload.txt"
            preload_path.write_text(
                "# dinner plan\n"
                "Zebra Pasta: 2\n"
                "apple-curry\n"
                "zebra pasta: 1\n",
                encoding="utf-8",
            )
            meals = load_meals(root)
            selected_counts = load_preselected_counts(preload_path, meals)

        self.assertEqual(selected_counts, Counter({"zebra-pasta": 3, "apple-curry": 1}))

    def test_load_preselected_counts_rejects_unknown_meals(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            meal_path = root / "meal.yaml"
            meal_path.write_text(
                "name: Meal\ningredients:\n  - item: Rice\n", encoding="utf-8"
            )
            preload_path = root / "preload.txt"
            preload_path.write_text("Missing Meal: 1\n", encoding="utf-8")
            meals = load_meals(meal_path)

            with self.assertRaisesRegex(ValueError, "unknown meal"):
                load_preselected_counts(preload_path, meals)

    def test_parse_cli_args_accepts_optional_preload_file(self) -> None:
        args = parse_cli_args(["food_tui.py", "plan.txt"])
        self.assertEqual(args.data_path, Path("meals"))
        self.assertEqual(args.config_path, Path("aggregation.yaml"))
        self.assertEqual(args.preload_path, Path("plan.txt"))

    def test_parse_cli_args_tolerates_leading_at_on_preload_file(self) -> None:
        args = parse_cli_args(["food_tui.py", "@plan.txt"])
        self.assertEqual(args.data_path, Path("meals"))
        self.assertEqual(args.config_path, Path("aggregation.yaml"))
        self.assertEqual(args.preload_path, Path("plan.txt"))

    def test_shopping_list_app_starts_with_preselected_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(
                "name: Meal\n"
                "ingredients:\n"
                "  - item: Rice\n"
                "    quantity: 2\n"
                "    unit: cup\n",
                encoding="utf-8",
            )
            meals = load_meals(path)

        app = ShoppingListApp(meals, selected_counts=Counter({"meal": 2}))

        self.assertEqual(
            aggregate_ingredients(meals, app.selected_counts),
            [("Rice", Decimal("4"), "cup")],
        )

    def test_aggregate_ingredients_multiplies_selected_meals(self) -> None:
        content = (
            "name: Meal\n"
            "ingredients:\n"
            "  - item: Rice\n"
            "    quantity: 2\n"
            "    unit: cup\n"
            "  - item: Beans\n"
            "    quantity: 1\n"
            "    unit: tin\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(meals, Counter({"meal": 3}))
        self.assertEqual(
            shopping,
            [
                ("Beans", Decimal("3"), "tin"),
                ("Rice", Decimal("6"), "cup"),
            ],
        )

    def test_aggregate_ingredients_subtracts_frozen_meal_portions(self) -> None:
        content = (
            "name: Spag\n"
            "batch_size: 8\n"
            "ingredients:\n"
            "  - item: Pasta\n"
            "    quantity: 4\n"
            "    unit: bag\n"
            "  - item: Tomato\n"
            "    quantity: 8\n"
            "    unit: tin\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "spag.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(
            meals,
            Counter({"spag": 2}),
            frozen_counts=Counter({"spag": 4}),
        )
        self.assertEqual(
            shopping,
            [
                ("Pasta", Decimal("6.0"), "bag"),
                ("Tomato", Decimal("12.0"), "tin"),
            ],
        )

    def test_aggregate_ingredients_omits_meal_when_frozen_portions_cover_selection(self) -> None:
        content = (
            "name: Meal\n"
            "batch_size: 4\n"
            "ingredients:\n"
            "  - item: Rice\n"
            "    quantity: 2\n"
            "    unit: cup\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(
            meals,
            Counter({"meal": 1}),
            frozen_counts=Counter({"meal": 4}),
        )
        self.assertEqual(shopping, [])

    def test_aggregate_ingredients_adds_single_batch_sized_item(self) -> None:
        content = (
            "name: Dog Food\n"
            "batch_size: 30\n"
            "ingredients:\n"
            "  - item: Chicken\n"
            "    quantity: 30\n"
            "    unit: kg\n"
            "  - item: Salt\n"
            "    quantity: 60\n"
            "    unit: g\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "dog-food.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(
            meals,
            Counter(),
            selected_item_counts=Counter({"dog-food": 1}),
        )
        self.assertEqual(
            shopping,
            [
                ("Chicken", Decimal("1"), "kg"),
                ("Salt", Decimal("2"), "g"),
            ],
        )

    def test_aggregate_ingredients_subtracts_frozen_from_single_items(self) -> None:
        content = (
            "name: Meal\n"
            "batch_size: 4\n"
            "ingredients:\n"
            "  - item: Rice\n"
            "    quantity: 4\n"
            "    unit: cup\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(
            meals,
            Counter(),
            frozen_counts=Counter({"meal": 1}),
            selected_item_counts=Counter({"meal": 2}),
        )
        self.assertEqual(shopping, [("Rice", Decimal("1.00"), "cup")])

    def test_load_aggregation_config_reads_yaml_schema(self) -> None:
        content = (
            "ingredients:\n"
            "  Carrot:\n"
            "    output_unit: kg\n"
            "    conversions:\n"
            "      kg: 1\n"
            "      g: 0.001\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "aggregation.yaml"
            path.write_text(content, encoding="utf-8")
            config = load_aggregation_config(path)

        self.assertEqual(config.ingredients["Carrot"].output_unit, "kg")
        self.assertEqual(config.ingredients["Carrot"].conversions["kg"], Decimal("1"))
        self.assertEqual(config.ingredients["Carrot"].conversions["g"], Decimal("0.001"))
        self.assertEqual(config.contains, {})

    def test_load_aggregation_config_reads_contains_rules(self) -> None:
        content = (
            "ingredients: {}\n"
            "contains:\n"
            "  oil:\n"
            "    output_unit: ml\n"
            "    conversions:\n"
            "      g: 1.05\n"
            "      ml: 1\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "aggregation.yaml"
            path.write_text(content, encoding="utf-8")
            config = load_aggregation_config(path)

        self.assertEqual(config.contains["oil"].output_unit, "ml")
        self.assertEqual(config.contains["oil"].conversions["g"], Decimal("1.05"))

    def test_load_aggregation_config_requires_output_unit(self) -> None:
        content = (
            "ingredients:\n"
            "  Carrot:\n"
            "    conversions:\n"
            "      g: 0.001\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "aggregation.yaml"
            path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_aggregation_config(path)

    def test_load_aggregation_config_requires_numeric_multiplier(self) -> None:
        content = (
            "ingredients:\n"
            "  Carrot:\n"
            "    output_unit: kg\n"
            "    conversions:\n"
            "      g: nope\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "aggregation.yaml"
            path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_aggregation_config(path)

    def test_aggregate_ingredients_converts_per_ingredient(self) -> None:
        content = (
            "name: Meal\n"
            "ingredients:\n"
            "  - item: Carrot\n"
            "    quantity: 500\n"
            "    unit: g\n"
            "  - item: Carrot\n"
            "    quantity: 0.5\n"
            "    unit: kg\n"
            "  - item: Paprika\n"
            "    quantity: 0.1\n"
            "    unit: kg\n"
            "  - item: Paprika\n"
            "    quantity: 50\n"
            "    unit: g\n"
        )
        config = AggregationConfig(
            ingredients={
                "Carrot": make_aggregation_rule("kg", {"g": "0.001", "kg": "1"}),
                "Paprika": make_aggregation_rule("g", {"kg": "1000", "g": "1"}),
            }
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(meals, Counter({"meal": 1}), config)
        self.assertEqual(
            shopping,
            [
                ("Carrot", Decimal("1.0"), "kg"),
                ("Paprika", Decimal("150"), "g"),
            ],
        )

    def test_aggregate_ingredients_converts_contains_rules(self) -> None:
        content = (
            "name: Meal\n"
            "ingredients:\n"
            "  - item: olive oil\n"
            "    quantity: 100\n"
            "    unit: g\n"
            "  - item: sesame oil\n"
            "    quantity: 2\n"
            "    unit: tbls\n"
            "  - item: rice\n"
            "    quantity: 1\n"
            "    unit: cup\n"
        )
        config = AggregationConfig(
            ingredients={},
            contains={
                "oil": make_aggregation_rule(
                    "ml",
                    {"g": "1.05", "ml": "1", "tbls": "20"},
                )
            },
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(meals, Counter({"meal": 1}), config)
        self.assertEqual(
            shopping,
            [
                ("olive oil", Decimal("105.00"), "ml"),
                ("rice", Decimal("1"), "cup"),
                ("sesame oil", Decimal("40"), "ml"),
            ],
        )

    def test_aggregate_ingredients_keeps_unmapped_units_separate(self) -> None:
        content = (
            "name: Meal\n"
            "ingredients:\n"
            "  - item: Carrot\n"
            "    quantity: 500\n"
            "    unit: g\n"
            "  - item: Carrot\n"
            "    quantity: 2\n"
            "    unit: bunch\n"
        )
        config = AggregationConfig(
            ingredients={
                "Carrot": make_aggregation_rule("kg", {"g": "0.001", "kg": "1"})
            }
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(meals, Counter({"meal": 1}), config)
        self.assertEqual(
            shopping,
            [
                ("Carrot", Decimal("2"), "bunch"),
                ("Carrot", Decimal("0.500"), "kg"),
            ],
        )

    def test_aggregate_ingredients_keeps_unknown_quantity_in_original_unit(self) -> None:
        content = (
            "name: Meal\n"
            "ingredients:\n"
            "  - item: Carrot\n"
            "    unit: g\n"
        )
        config = AggregationConfig(
            ingredients={
                "Carrot": make_aggregation_rule("kg", {"g": "0.001", "kg": "1"})
            }
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meals = load_meals(path)

        shopping = aggregate_ingredients(meals, Counter({"meal": 1}), config)
        self.assertEqual(shopping, [("Carrot", None, "g")])

    def test_load_meal_file_allows_missing_quantity_and_unit(self) -> None:
        content = (
            "name: Meal\n"
            "ingredients:\n"
            "  - item: Mystery item\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            meal = load_meal_file(path)

        self.assertIsNone(meal.ingredients[0].quantity)
        self.assertEqual(meal.ingredients[0].unit, "")

    def test_invalid_batch_size_raises(self) -> None:
        content = (
            "name: Meal\n"
            "batch_size: nope\n"
            "ingredients:\n"
            "  - item: Rice\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "meal.yaml"
            path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_meal_file(path)


if __name__ == "__main__":
    unittest.main()
