#!/usr/bin/env python3
"""Run: python3 -m unittest _build/test_calculator.py

Checks the calculator against the published tables themselves, summed the slow
way here, so a wrong total cannot agree with itself.
"""
import json
import unittest
from pathlib import Path

import calculator

DATA = Path(__file__).resolve().parent / "data"
FOLDERS = {"buildings": "wiki/buildings", "traps": "wiki/traps", "heroes": "wiki/heroes",
           "troops": "wiki/troops", "spells": "wiki/spells", "townhalls": "wiki/town-hall",
           "pets": "wiki/pets", "equipment": "wiki/equipment"}


def load(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def entry(name, slug):
    return next(e for e in load(name)["entries"] if e["slug"] == slug)


def number(cell):
    return int(str(cell).split()[0].replace(",", ""))


class Parsing(unittest.TestCase):
    def test_cost(self):
        self.assertEqual(calculator.parse_cost("1,000 Gold"), ("Gold", 1000))
        self.assertEqual(calculator.parse_cost("520,000 Dark Elixir"), ("Dark Elixir", 520000))
        self.assertEqual(calculator.parse_cost("—"), ("", 0))

    def test_cost_without_a_resource_is_not_guessed(self):
        self.assertIsNone(calculator.parse_cost("3,400,000"))
        self.assertIsNone(calculator.parse_cost("0 Gems"))
        self.assertIsNone(calculator.parse_cost("TODO"))

    def test_ores(self):
        self.assertEqual(calculator.parse_ores("240 Shiny Ore + 20 Glowy Ore"),
                         {"Shiny Ore": 240, "Glowy Ore": 20})
        self.assertEqual(calculator.parse_ores("3,600 Shiny Ore + 600 Glowy Ore + 150 Starry Ore"),
                         {"Shiny Ore": 3600, "Glowy Ore": 600, "Starry Ore": 150})
        self.assertEqual(calculator.parse_ores("—"), {})
        self.assertIsNone(calculator.parse_ores("120 Gold"))
        self.assertIsNone(calculator.parse_ores("TODO"))

    def test_seconds(self):
        self.assertEqual(calculator.parse_seconds("1 d 12 h"), 129600)
        self.assertEqual(calculator.parse_seconds("15 s"), 15)
        self.assertEqual(calculator.parse_seconds("Instant"), 0)

    def test_days(self):
        self.assertEqual(calculator.fmt_days(129600), "1 d 12 h")
        self.assertEqual(calculator.fmt_days(86400 * 3), "3 d")
        self.assertEqual(calculator.fmt_days(86400 * 2 - 60), "2 d")
        self.assertEqual(calculator.fmt_days(0), "—")


class AgainstThePublishedTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = calculator.build(
            {name: {"data": load(name), "folder": folder} for name, folder in FOLDERS.items()})
        cls.items = {i["n"]: i for i in cls.payload["items"]}

    def test_reaches_the_newest_town_hall(self):
        self.assertEqual(self.payload["max_th"], len(load("townhalls")["entries"]))

    def test_archer_tower_at_town_hall_2(self):
        tower = entry("buildings", "archer-tower")
        rows = [r for r in tower["tables"][0]["rows"] if r[5] == "2"]
        each = sum(number(r[3]) for r in rows)
        placed = int(dict(tower["tables"][1]["rows"])["TH2"])
        self.assertEqual(self.items["Archer Tower"]["c"][1][0], each * placed)
        self.assertEqual(self.items["Archer Tower"]["c"][0], [0, 0, 0, 0], "not placeable at TH1")

    def test_every_archer_tower_level_times_every_tower(self):
        tower = entry("buildings", "archer-tower")
        each = sum(number(r[3]) for r in tower["tables"][0]["rows"])
        placed = int(tower["tables"][1]["rows"][-1][1])
        self.assertEqual(self.items["Archer Tower"]["c"][-1][0], each * placed)

    def test_walls_are_their_own_group(self):
        wall = entry("buildings", "wall")
        each = sum(number(r[3]) for r in wall["tables"][0]["rows"])
        placed = int(wall["tables"][1]["rows"][-1][1])
        self.assertEqual(self.items["Wall"]["g"], "walls")
        self.assertEqual(self.items["Wall"]["c"][-1][0], each * placed)

    def test_a_hero_is_billed_once_in_dark_elixir(self):
        king = entry("heroes", "barbarian-king")
        rows = [r for r in king["tables"][0]["rows"] if r[3] != "—" and int(r[5]) <= 9]
        self.assertEqual(self.items["Barbarian King"]["c"][8][2], sum(number(r[3]) for r in rows))
        self.assertEqual(self.items["Barbarian King"]["c"][8][0], 0)

    def test_research_time_lands_in_the_laboratory_queue(self):
        only = calculator.bill(self.payload, self.payload["max_th"], ["troops"], from_scratch=True)
        self.assertGreater(only["lab"], 0)
        self.assertEqual(only["builder"], 0)

    def test_town_hall_upgrade_is_counted_once(self):
        th3 = entry("townhalls", "town-hall-3")
        got = calculator.bill(self.payload, 3, ["townhall"])
        self.assertEqual(got["Gold"], number(th3["quick"]["Upgrade cost"]))

    def test_the_levels_add_up_to_the_whole(self):
        top = self.payload["max_th"]
        whole = calculator.bill(self.payload, top, from_scratch=True)
        parts = [calculator.bill(self.payload, th) for th in range(1, top + 1)]
        for key in whole:
            self.assertEqual(sum(p[key] for p in parts), whole[key], key)

    def test_totals_never_go_down(self):
        for item in self.payload["items"]:
            for before, after in zip(item["c"], item["c"][1:]):
                for a, b in zip(before, after):
                    self.assertLessEqual(a, b, item["n"])

    def test_super_troops_cost_nothing_and_are_left_out(self):
        self.assertNotIn("Super Barbarian", self.items)
        self.assertFalse([s for s in self.payload["skipped"] if s.startswith("Super ")])

    def test_a_cost_with_no_resource_is_reported_not_summed(self):
        nameless = {"name": "Thing", "slug": "thing", "tables": [{
            "columns": ["Level", "Build cost", "Build time", "Town Hall"],
            "rows": [["1", "1,000 Gold", "1 h", "1"], ["2", "3,400,000", "2 d", "2"]]}]}
        skipped = []
        item = calculator._item(nameless, "buildings", "x.html", 3, skipped)
        self.assertEqual(item["c"][-1][0], 1000)
        self.assertEqual(skipped, ["Thing: 1 level with no usable cost or Town Hall"])

    def test_builders_hut_upgrades_are_gold_and_its_gem_price_is_left_alone(self):
        hut = entry("buildings", "builders-hut")
        rows = hut["tables"][0]["rows"]
        self.assertEqual(rows[0][3], "0 Gems")
        each = sum(number(r[3]) for r in rows[1:])
        self.assertTrue(all(r[3].endswith(" Gold") for r in rows[1:]), "every upgrade names Gold")
        placed = int(hut["tables"][1]["rows"][-1][1])
        self.assertEqual(self.items["Builder's Hut"]["c"][-1][0], each * placed)
        self.assertFalse([s for s in self.payload["skipped"] if s.startswith("Builder's Hut")])

    def test_a_pet_level_is_billed_at_the_town_hall_its_pet_house_needs(self):
        pet = next(e for e in load("pets")["entries"] if e["name"] == "L.A.S.S.I")
        rows = pet["tables"][0]["rows"]
        self.assertTrue(all(r[5].isdigit() for r in rows), "every pet level names a Town Hall")
        first = min(int(r[5]) for r in rows)
        at_first = sum(number(r[3]) for r in rows if r[3] != "—" and int(r[5]) == first)
        item = self.items["L.A.S.S.I"]
        self.assertEqual(item["g"], "pets")
        self.assertEqual(item["c"][first - 1][2], at_first)
        self.assertEqual(item["c"][first - 2][2], 0)
        self.assertEqual(item["c"][-1][2], sum(number(r[3]) for r in rows if r[3] != "—"))

    def test_pet_time_is_its_own_queue(self):
        only = calculator.bill(self.payload, self.payload["max_th"], ["pets"], from_scratch=True)
        self.assertGreater(only["pets"], 0)
        self.assertEqual((only["builder"], only["lab"], only["Gold"]), (0, 0, 0))

    def test_equipment_is_billed_in_ore_through_the_blacksmith(self):
        smith = {int(r[0]): int(r[5]) for r in entry("buildings", "blacksmith")["tables"][0]["rows"]}
        piece = entry("equipment", "action-figure")
        want = {th: [0, 0, 0] for th in range(1, self.payload["max_th"] + 1)}
        for row in piece["tables"][0]["rows"]:
            for part in ([] if row[3] == "—" else row[3].split(" + ")):
                amount, kind = part.split(" ", 1)
                for th in want:
                    if smith[int(row[4])] <= th:
                        want[th][calculator.ORES.index(kind)] += int(amount.replace(",", ""))
        item = self.items["Action Figure"]
        self.assertEqual(item["g"], "equipment")
        for th, ores in want.items():
            self.assertEqual(item["c"][th - 1][4:], ores, th)
            self.assertEqual(item["c"][th - 1][:4], [0, 0, 0, 0])

    def test_equipment_costs_no_loot_and_no_time(self):
        only = calculator.bill(self.payload, self.payload["max_th"], ["equipment"], from_scratch=True)
        self.assertGreater(only["Shiny Ore"], only["Glowy Ore"])
        self.assertGreater(only["Glowy Ore"], only["Starry Ore"])
        self.assertEqual([only[k] for k in ("Gold", "Elixir", "Dark Elixir", "builder", "lab", "pets")],
                         [0] * 6)

    def test_levels_beyond_the_blacksmith_are_reported(self):
        smith_top = len(entry("buildings", "blacksmith")["tables"][0]["rows"])
        beyond = [e["name"] for e in load("equipment")["entries"]
                  if any(r[4].isdigit() and int(r[4]) > smith_top for r in e["tables"][0]["rows"])]
        for name in beyond:
            self.assertTrue([s for s in self.payload["skipped"] if s.startswith(name + ":")], name)

    def test_only_groups_with_something_in_them_are_offered(self):
        keys = [g["key"] for g in self.payload["groups"]]
        self.assertIn("pets", keys)
        self.assertIn("equipment", keys)
        self.assertNotIn("guardians", keys, "not published yet on this branch")

    def test_guardians_and_squads_are_billed_once_they_are_published(self):
        table = {"columns": ["Level", "Hitpoints", "DPS", "Upgrade cost", "Upgrade time", "Town Hall"],
                 "rows": [["1", "7,000", "330", "—", "—", "18"],
                          ["2", "8,000", "360", "18,000,000 Elixir", "7 d", "18"]]}
        with_new = {name: {"data": load(name), "folder": folder} for name, folder in FOLDERS.items()}
        with_new["guardians"] = {"folder": "wiki/guardians", "data": {"entries": [
            {"name": "Longshot", "slug": "longshot", "tables": [table]}]}}
        payload = calculator.build(with_new)
        got = calculator.bill(payload, 18, ["guardians"])
        self.assertEqual((got["Elixir"], got["builder"]), (18000000, 7 * 86400))

    def test_every_item_links_to_a_page_that_exists(self):
        root = DATA.parent.parent
        for item in self.payload["items"]:
            target = root / item["u"]
            self.assertTrue((target / "index.html").exists() if item["u"].endswith("/")
                            else target.exists(), item["u"])


if __name__ == "__main__":
    unittest.main()
