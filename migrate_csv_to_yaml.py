#!/usr/bin/env python3

from __future__ import annotations

import csv
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import yaml

from food_tui import Ingredient, Meal, format_decimal, parse_decimal, slugify_meal_name


MEAL_BATCH_RE = re.compile(r"^(?P<name>.*?)(?:\s+x(?P<batch>\d+))?\s*$")


def sniff_dialect(path: Path) -> csv.Dialect:
    sample = path.read_text(encoding="utf-8")[:2048]
    return csv.Sniffer().sniff(sample, delimiters=",\t;")


def parse_meal_title(raw_name: str) -> tuple[str, int | None]:
    match = MEAL_BATCH_RE.match(raw_name.strip())
    if not match:
        return raw_name.strip(), None
    batch = match.group("batch")
    return match.group("name").strip(), int(batch) if batch else None


def normalize_meal_name(name: str) -> str:
    return name.strip().title()


def normalize_ingredient_name(name: str) -> str:
    return name.strip().lower()


def load_csv_meals(path: Path) -> list[Meal]:
    dialect = sniff_dialect(path)
    meals: list[Meal] = []
    current_name: str | None = None
    current_ingredients: list[Ingredient] = []
    seen_slugs: Counter[str] = Counter()

    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle, dialect)
        next(reader, None)

        for row in reader:
            padded = (row + ["", "", "", ""])[:4]
            meal_cell, ingredient_cell, quantity_cell, unit_cell = padded

            meal_name = meal_cell.strip()
            ingredient_name = ingredient_cell.strip()
            quantity = parse_decimal(quantity_cell)
            unit = unit_cell.strip()

            if meal_name:
                if current_name is not None:
                    name, batch_size = parse_meal_title(current_name)
                    name = normalize_meal_name(name)
                    base_slug = slugify_meal_name(name)
                    seen_slugs[base_slug] += 1
                    slug = (
                        base_slug
                        if seen_slugs[base_slug] == 1
                        else f"{base_slug}-{seen_slugs[base_slug]}"
                    )
                    meals.append(
                        Meal(
                            slug=slug,
                            name=name,
                            batch_size=batch_size,
                            ingredients=tuple(current_ingredients),
                        )
                    )
                current_name = meal_name
                current_ingredients = []

            if current_name is None or not ingredient_name:
                continue

            current_ingredients.append(
                Ingredient(
                    name=normalize_ingredient_name(ingredient_name),
                    quantity=quantity,
                    unit=unit,
                )
            )

    if current_name is not None:
        name, batch_size = parse_meal_title(current_name)
        name = normalize_meal_name(name)
        base_slug = slugify_meal_name(name)
        seen_slugs[base_slug] += 1
        slug = base_slug if seen_slugs[base_slug] == 1 else f"{base_slug}-{seen_slugs[base_slug]}"
        meals.append(
            Meal(
                slug=slug,
                name=name,
                batch_size=batch_size,
                ingredients=tuple(current_ingredients),
            )
        )

    return sorted(meals, key=lambda meal: meal.name.casefold())


def ingredient_to_payload(ingredient: Ingredient) -> dict[str, object]:
    payload: dict[str, object] = {"item": ingredient.name}
    if ingredient.quantity is not None:
        payload["quantity"] = int(ingredient.quantity) if ingredient.quantity == ingredient.quantity.to_integral() else float(ingredient.quantity)
    if ingredient.unit:
        payload["unit"] = ingredient.unit
    return payload


def meal_to_payload(meal: Meal) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": meal.name,
        "ingredients": [ingredient_to_payload(ingredient) for ingredient in meal.ingredients],
    }
    if meal.batch_size is not None:
        payload["batch_size"] = meal.batch_size
    return payload


def write_meals(meals: list[Meal], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for meal in meals:
        path = output_dir / f"{meal.slug}.yaml"
        with path.open("w", encoding="utf-8") as handle:
            yaml.safe_dump(
                meal_to_payload(meal),
                handle,
                sort_keys=False,
                allow_unicode=True,
            )


def main(argv: list[str]) -> int:
    csv_path = Path(argv[1]) if len(argv) > 1 else Path("food.csv")
    output_dir = Path(argv[2]) if len(argv) > 2 else Path("meals")
    meals = load_csv_meals(csv_path)
    write_meals(meals, output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
