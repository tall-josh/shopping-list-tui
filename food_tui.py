#!/usr/bin/env python3

from __future__ import annotations

import curses
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Ingredient:
    name: str
    quantity: Decimal | None
    unit: str


@dataclass(frozen=True)
class Meal:
    slug: str
    name: str
    batch_size: int | None
    ingredients: tuple[Ingredient, ...]


@dataclass(frozen=True)
class AggregationRule:
    output_unit: str
    conversions: dict[str, Decimal]


@dataclass(frozen=True)
class AggregationConfig:
    ingredients: dict[str, AggregationRule]
    contains: dict[str, AggregationRule] = field(default_factory=dict)


@dataclass(frozen=True)
class CliArgs:
    data_path: Path
    config_path: Path
    preload_path: Path | None


def parse_decimal(raw: object) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid quantity: {raw!r}") from exc


def slugify_meal_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")
    return slug or "meal"


def load_meal_file(path: Path) -> Meal:
    with path.open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)

    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a top-level mapping")

    name = str(payload.get("name", "")).strip()
    if not name:
        raise ValueError(f"{path} is missing a valid 'name'")

    batch_size_raw = payload.get("batch_size")
    if batch_size_raw is None:
        batch_size = None
    elif isinstance(batch_size_raw, int) and batch_size_raw > 0:
        batch_size = batch_size_raw
    else:
        raise ValueError(f"{path} has an invalid 'batch_size'")

    ingredients_raw = payload.get("ingredients")
    if not isinstance(ingredients_raw, list) or not ingredients_raw:
        raise ValueError(f"{path} must contain a non-empty 'ingredients' list")

    ingredients: list[Ingredient] = []
    for index, item in enumerate(ingredients_raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"{path} ingredient #{index} must be a mapping")
        ingredient_name = str(item.get("item", "")).strip()
        if not ingredient_name:
            raise ValueError(f"{path} ingredient #{index} is missing 'item'")
        quantity = parse_decimal(item.get("quantity"))
        unit = str(item.get("unit", "")).strip()
        ingredients.append(Ingredient(name=ingredient_name, quantity=quantity, unit=unit))

    return Meal(
        slug=path.stem,
        name=name,
        batch_size=batch_size,
        ingredients=tuple(ingredients),
    )


def load_meals(path: Path) -> list[Meal]:
    if path.is_file():
        candidates = [path]
    else:
        candidates = sorted(path.glob("*.yaml"))

    meals = [load_meal_file(candidate) for candidate in candidates]
    if not meals:
        raise ValueError(f"No meal files found in {path}")
    return sorted(meals, key=lambda meal: meal.name.casefold())


def load_preselected_counts(path: Path, meals: list[Meal]) -> Counter[str]:
    meals_by_name = {meal.name.casefold(): meal for meal in meals}
    meals_by_slug = {meal.slug.casefold(): meal for meal in meals}
    selected_counts: Counter[str] = Counter()

    with path.open(encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue

            if ":" in line:
                raw_meal, raw_count = line.rsplit(":", 1)
                meal_key = raw_meal.strip()
                count_text = raw_count.strip()
            else:
                meal_key = line
                count_text = "1"

            if not meal_key:
                raise ValueError(f"{path}:{line_number} is missing a meal name")

            try:
                count = int(count_text)
            except ValueError as exc:
                raise ValueError(
                    f"{path}:{line_number} has an invalid meal count: {count_text!r}"
                ) from exc
            if count <= 0:
                raise ValueError(f"{path}:{line_number} meal count must be positive")

            meal = meals_by_name.get(meal_key.casefold()) or meals_by_slug.get(
                meal_key.casefold()
            )
            if meal is None:
                raise ValueError(f"{path}:{line_number} unknown meal: {meal_key!r}")

            selected_counts[meal.slug] += count

    return selected_counts


def parse_aggregation_rules(
    path: Path,
    section_name: str,
    rules_raw: object,
) -> dict[str, AggregationRule]:
    if not isinstance(rules_raw, dict):
        raise ValueError(f"{path} must contain a '{section_name}' mapping")

    rules: dict[str, AggregationRule] = {}
    for raw_name, raw_rule in rules_raw.items():
        rule_name = str(raw_name).strip()
        if not rule_name:
            raise ValueError(f"{path} contains a {section_name} rule with an empty name")
        if not isinstance(raw_rule, dict):
            raise ValueError(f"{path} rule for {rule_name!r} must be a mapping")

        output_unit = str(raw_rule.get("output_unit", "")).strip()
        if not output_unit:
            raise ValueError(f"{path} rule for {rule_name!r} is missing 'output_unit'")

        conversions_raw = raw_rule.get("conversions")
        if not isinstance(conversions_raw, dict) or not conversions_raw:
            raise ValueError(
                f"{path} rule for {rule_name!r} must contain a non-empty 'conversions' mapping"
            )

        conversions: dict[str, Decimal] = {}
        for raw_unit, raw_multiplier in conversions_raw.items():
            source_unit = str(raw_unit).strip()
            if not source_unit:
                raise ValueError(
                    f"{path} rule for {rule_name!r} contains an empty source unit"
                )
            multiplier = parse_decimal(raw_multiplier)
            if multiplier is None:
                raise ValueError(
                    f"{path} rule for {rule_name!r} source unit {source_unit!r} has an empty multiplier"
                )
            conversions[source_unit] = multiplier

        rules[rule_name] = AggregationRule(
            output_unit=output_unit,
            conversions=conversions,
        )

    return rules


def load_aggregation_config(path: Path) -> AggregationConfig:
    with path.open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)

    if payload is None:
        return AggregationConfig(ingredients={})
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a top-level mapping")

    ingredients = parse_aggregation_rules(path, "ingredients", payload.get("ingredients", {}))
    contains = parse_aggregation_rules(path, "contains", payload.get("contains", {}))

    return AggregationConfig(ingredients=ingredients, contains=contains)


def find_aggregation_rule(
    ingredient_name: str,
    aggregation_config: AggregationConfig,
) -> AggregationRule | None:
    exact_rule = aggregation_config.ingredients.get(ingredient_name)
    if exact_rule is not None:
        return exact_rule

    normalized_name = ingredient_name.casefold()
    for needle, rule in aggregation_config.contains.items():
        if needle.casefold() in normalized_name:
            return rule
    return None


def format_decimal(value: Decimal) -> str:
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def aggregate_ingredients(
    meals: list[Meal],
    selected_counts: Counter[str],
    aggregation_config: AggregationConfig | None = None,
    frozen_counts: Counter[str] | None = None,
    selected_item_counts: Counter[str] | None = None,
) -> list[tuple[str, Decimal | None, str]]:
    aggregation_config = aggregation_config or AggregationConfig(ingredients={})
    frozen_counts = frozen_counts or Counter()
    selected_item_counts = selected_item_counts or Counter()
    merged: dict[tuple[str, str], Decimal | None] = {}

    for meal in meals:
        multiplier = meal_batch_multiplier(
            meal, selected_counts, frozen_counts, selected_item_counts
        )
        if multiplier <= 0:
            continue
        for ingredient in meal.ingredients:
            rule = find_aggregation_rule(ingredient.name, aggregation_config)
            unit = ingredient.unit
            if rule is not None and ingredient.quantity is not None:
                conversion = rule.conversions.get(ingredient.unit)
                if conversion is not None:
                    unit = rule.output_unit
            key = (ingredient.name, unit)
            existing = merged.get(key)
            if ingredient.quantity is None:
                if existing is None:
                    merged[key] = None
                continue
            total = (
                ingredient.quantity
                * Decimal(multiplier.numerator)
                / Decimal(multiplier.denominator)
            )
            if rule is not None:
                conversion = rule.conversions.get(ingredient.unit)
                if conversion is not None:
                    total *= conversion
            if existing is None:
                merged[key] = total
            else:
                merged[key] = existing + total

    return sorted(
        ((name, quantity, unit) for (name, unit), quantity in merged.items()),
        key=lambda item: (item[0].casefold(), item[2].casefold()),
    )


def meal_batch_multiplier(
    meal: Meal,
    selected_counts: Counter[str],
    frozen_counts: Counter[str],
    selected_item_counts: Counter[str] | None = None,
) -> Fraction:
    selected_item_counts = selected_item_counts or Counter()
    selected_batches = Fraction(selected_counts.get(meal.slug, 0), 1)
    batch_size = meal.batch_size or 1
    selected_items = Fraction(selected_item_counts.get(meal.slug, 0), batch_size)
    selected_total = selected_batches + selected_items
    if selected_total <= 0:
        return Fraction(0, 1)

    frozen_meals = frozen_counts.get(meal.slug, 0)
    if frozen_meals <= 0:
        return selected_total

    needed_batches = selected_total - Fraction(frozen_meals, batch_size)
    return max(needed_batches, Fraction(0, 1))


class ShoppingListApp:
    def __init__(
        self,
        meals: list[Meal],
        aggregation_config: AggregationConfig | None = None,
        selected_counts: Counter[str] | None = None,
        frozen_counts: Counter[str] | None = None,
        selected_item_counts: Counter[str] | None = None,
    ) -> None:
        self.meals = meals
        self.aggregation_config = aggregation_config or AggregationConfig(ingredients={})
        self.selected_counts: Counter[str] = Counter(selected_counts or {})
        self.frozen_counts: Counter[str] = Counter(frozen_counts or {})
        self.selected_item_counts: Counter[str] = Counter(selected_item_counts or {})
        self.cursor = 0
        self.meal_scroll = 0
        self.selected_scroll = 0
        self.frozen_scroll = 0
        self.shopping_scroll = 0
        self.last_selected_change: tuple[str, str] | None = None

    def run(self) -> None:
        curses.wrapper(self._main)
        self.print_summary()

    def _main(self, stdscr: curses.window) -> None:
        curses.curs_set(0)
        stdscr.keypad(True)
        self._init_colors()

        while True:
            self._draw(stdscr)
            key = stdscr.getch()

            if key in (ord("q"), 27):
                return
            if key in (curses.KEY_UP, ord("k")):
                self.cursor = max(0, self.cursor - 1)
            elif key in (curses.KEY_DOWN, ord("j")):
                self.cursor = min(len(self.meals) - 1, self.cursor + 1)
            elif key in (curses.KEY_NPAGE,):
                self.cursor = min(len(self.meals) - 1, self.cursor + 10)
            elif key in (curses.KEY_PPAGE,):
                self.cursor = max(0, self.cursor - 10)
            elif key in (ord(" "), ord("\n"), curses.KEY_ENTER, ord("+")):
                slug = self.meals[self.cursor].slug
                previous = self.selected_counts.get(slug, 0)
                self.selected_counts[slug] = previous + 1
                self.last_selected_change = (slug, "new" if previous == 0 else "increment")
            elif key == ord("1"):
                slug = self.meals[self.cursor].slug
                previous = self.selected_item_counts.get(slug, 0)
                self.selected_item_counts[slug] = previous + 1
                self.last_selected_change = (slug, "new" if previous == 0 else "increment")
            elif key == ord("-"):
                slug = self.meals[self.cursor].slug
                if self.selected_counts[slug] > 1:
                    self.selected_counts[slug] -= 1
                    self.last_selected_change = (slug, "decrement")
                elif self.selected_counts[slug] == 1:
                    self.selected_counts.pop(slug, None)
                    self.last_selected_change = (slug, "decrement")
                elif self.selected_item_counts[slug] > 1:
                    self.selected_item_counts[slug] -= 1
                    self.last_selected_change = (slug, "decrement")
                elif self.selected_item_counts[slug] == 1:
                    self.selected_item_counts.pop(slug, None)
                    self.last_selected_change = (slug, "decrement")
                else:
                    self.last_selected_change = None
            elif key == ord("c"):
                self.selected_counts.clear()
                self.selected_item_counts.clear()
                self.last_selected_change = None
            elif key == ord("f"):
                slug = self.meals[self.cursor].slug
                self.frozen_counts[slug] += 1
            elif key == ord("F"):
                slug = self.meals[self.cursor].slug
                if self.frozen_counts[slug] > 1:
                    self.frozen_counts[slug] -= 1
                else:
                    self.frozen_counts.pop(slug, None)

    def _init_colors(self) -> None:
        self.increment_color = 0
        self.decrement_color = 0
        self.new_color = 0
        if not curses.has_colors():
            return

        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_RED, -1)
        curses.init_pair(3, curses.COLOR_BLUE, -1)
        self.increment_color = curses.color_pair(1)
        self.decrement_color = curses.color_pair(2)
        self.new_color = curses.color_pair(3)

    def _draw(self, stdscr: curses.window) -> None:
        stdscr.erase()
        height, width = stdscr.getmaxyx()

        if height < 12 or width < 60:
            stdscr.addstr(0, 0, "Window too small. Resize to at least 60x12.")
            stdscr.refresh()
            return

        title = "Meal Shopping List"
        help_text = "Up/Down move  Space/Enter/+ batch  1 item  - remove  f/F freeze/unfreeze  c clear  q quit"
        stdscr.addstr(0, 2, title, curses.A_BOLD)
        stdscr.addnstr(1, 2, help_text, max(1, width - 4))

        divider_x = max(24, width // 2)
        list_height = height - 4

        self._draw_meals(stdscr, 3, 0, list_height, divider_x)
        self._draw_selected(
            stdscr, 3, divider_x + 1, list_height // 4, width - divider_x - 1
        )
        self._draw_frozen(
            stdscr,
            3 + list_height // 4 + 1,
            divider_x + 1,
            list_height // 4,
            width - divider_x - 1,
        )
        self._draw_shopping(
            stdscr,
            3 + (list_height // 4) * 2 + 2,
            divider_x + 1,
            list_height - ((list_height // 4) * 2) - 2,
            width - divider_x - 1,
        )

        stdscr.vline(2, divider_x, curses.ACS_VLINE, height - 2)
        stdscr.refresh()

    def _draw_meals(
        self, stdscr: curses.window, top: int, left: int, height: int, width: int
    ) -> None:
        stdscr.addstr(top - 1, left + 2, "Meals", curses.A_UNDERLINE)

        visible_height = max(1, height - 1)
        self.meal_scroll = clamp_scroll(self.cursor, self.meal_scroll, visible_height)

        for row in range(visible_height):
            meal_index = self.meal_scroll + row
            if meal_index >= len(self.meals):
                break
            meal = self.meals[meal_index]
            count = self.selected_counts.get(meal.slug, 0)
            item_count = self.selected_item_counts.get(meal.slug, 0)
            frozen = self.frozen_counts.get(meal.slug, 0)
            batch = f" [{meal.batch_size}]" if meal.batch_size else ""
            label = f"{meal.name}{batch}"
            if count:
                label = f"{label} x{count}"
            if item_count:
                label = f"{label} i{item_count}"
            if frozen:
                label = f"{label} f{frozen}"

            attrs = curses.A_REVERSE if meal_index == self.cursor else curses.A_NORMAL
            stdscr.addnstr(top + row, left + 1, label, max(1, width - 2), attrs)

    def _draw_selected(
        self, stdscr: curses.window, top: int, left: int, height: int, width: int
    ) -> None:
        stdscr.addstr(top - 1, left + 1, "Selected Meals", curses.A_UNDERLINE)

        selected = [
            meal
            for meal in self.meals
            if self.selected_counts.get(meal.slug, 0) > 0
            or self.selected_item_counts.get(meal.slug, 0) > 0
        ]
        if selected:
            lines = [
                (meal.slug, self._selected_meal_text(meal))
                for meal in selected
            ]
        else:
            lines = [(None, "No meals selected")]

        visible_height = max(1, height - 1)
        max_scroll = max(0, len(lines) - visible_height)
        self.selected_scroll = min(self.selected_scroll, max_scroll)

        for row in range(visible_height):
            line_index = self.selected_scroll + row
            if line_index >= len(lines):
                break
            slug, text = lines[line_index]
            attrs = self._selected_meal_attrs(slug)
            stdscr.addnstr(top + row, left + 1, text, max(1, width - 2), attrs)

    def _draw_frozen(
        self, stdscr: curses.window, top: int, left: int, height: int, width: int
    ) -> None:
        stdscr.addstr(top - 1, left + 1, "Frozen Meals", curses.A_UNDERLINE)

        frozen = [meal for meal in self.meals if self.frozen_counts.get(meal.slug, 0) > 0]
        if frozen:
            lines = [
                f"{meal.name}: {self.frozen_counts[meal.slug]}"
                for meal in frozen
            ]
        else:
            lines = ["No frozen meals"]

        visible_height = max(1, height - 1)
        max_scroll = max(0, len(lines) - visible_height)
        self.frozen_scroll = min(self.frozen_scroll, max_scroll)

        for row in range(visible_height):
            line_index = self.frozen_scroll + row
            if line_index >= len(lines):
                break
            stdscr.addnstr(top + row, left + 1, lines[line_index], max(1, width - 2))

    def _selected_meal_text(self, meal: Meal) -> str:
        parts = []
        batch_count = self.selected_counts.get(meal.slug, 0)
        item_count = self.selected_item_counts.get(meal.slug, 0)
        if batch_count:
            batch_label = "batch" if batch_count == 1 else "batches"
            parts.append(f"{batch_count} {batch_label}")
        if item_count:
            item_label = "item" if item_count == 1 else "items"
            parts.append(f"{item_count} {item_label}")
        return f"{meal.name}: {', '.join(parts)}"

    def _selected_meal_attrs(self, slug: str | None) -> int:
        if slug is None or self.last_selected_change is None:
            return curses.A_NORMAL

        changed_slug, change_type = self.last_selected_change
        if slug != changed_slug:
            return curses.A_NORMAL
        if change_type == "increment":
            return self.increment_color
        if change_type == "decrement":
            return self.decrement_color
        if change_type == "new":
            return self.new_color
        return curses.A_NORMAL

    def _draw_shopping(
        self, stdscr: curses.window, top: int, left: int, height: int, width: int
    ) -> None:
        stdscr.addstr(top - 1, left + 1, "Shopping List", curses.A_UNDERLINE)
        shopping = aggregate_ingredients(
            self.meals,
            self.selected_counts,
            self.aggregation_config,
            self.frozen_counts,
            self.selected_item_counts,
        )

        if not shopping:
            stdscr.addnstr(top, left + 1, "No ingredients yet", max(1, width - 2))
            return

        lines = []
        for name, quantity, unit in shopping:
            amount = "?" if quantity is None else format_decimal(quantity)
            suffix = f" {unit}" if unit else ""
            lines.append(f"{name}: {amount}{suffix}")

        visible_height = max(1, height - 1)
        max_scroll = max(0, len(lines) - visible_height)
        self.shopping_scroll = min(self.shopping_scroll, max_scroll)

        for row in range(visible_height):
            line_index = self.shopping_scroll + row
            if line_index >= len(lines):
                break
            stdscr.addnstr(top + row, left + 1, lines[line_index], max(1, width - 2))

    def print_summary(self) -> None:
        shopping = aggregate_ingredients(
            self.meals,
            self.selected_counts,
            self.aggregation_config,
            self.frozen_counts,
            self.selected_item_counts,
        )
        if not shopping:
            has_selected = bool(self.selected_counts or self.selected_item_counts)
            print("No ingredients needed." if has_selected else "No meals selected.")
            return

        print("Shopping list:")
        for name, quantity, unit in shopping:
            amount = "?" if quantity is None else format_decimal(quantity)
            suffix = f" {unit}" if unit else ""
            print(f"- {name}: {amount}{suffix}")


def clamp_scroll(cursor: int, scroll: int, visible_height: int) -> int:
    if cursor < scroll:
        return cursor
    if cursor >= scroll + visible_height:
        return cursor - visible_height + 1
    return scroll


def parse_cli_args(argv: list[str]) -> CliArgs:
    args = argv[1:]

    if len(args) > 1:
        raise ValueError("Usage: food_tui.py [preload_file]")

    preload_path = None
    if args:
        preload_arg = args[0]
        if preload_arg == "@":
            raise ValueError("Preload argument must include a file path after '@'")
        preload_path = Path(preload_arg[1:] if preload_arg.startswith("@") else preload_arg)

    return CliArgs(
        data_path=Path("meals"),
        config_path=Path("aggregation.yaml"),
        preload_path=preload_path,
    )


def main(argv: list[str]) -> int:
    try:
        args = parse_cli_args(argv)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    data_path = args.data_path
    if not data_path.exists():
        print(f"Meal data path not found: {data_path}", file=sys.stderr)
        return 1

    config_path = args.config_path
    try:
        meals = load_meals(data_path)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    selected_counts: Counter[str] = Counter()
    if args.preload_path is not None:
        if not args.preload_path.exists():
            print(f"Preload path not found: {args.preload_path}", file=sys.stderr)
            return 1
        try:
            selected_counts = load_preselected_counts(args.preload_path, meals)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    try:
        aggregation_config = (
            load_aggregation_config(config_path)
            if config_path.exists()
            else AggregationConfig(ingredients={})
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    ShoppingListApp(meals, aggregation_config, selected_counts).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
