"""In-game shop prices for items Serebii still lists as ??? VP."""

from scrapers.items import apply_ingame_shop_facts


def test_shop_prices_and_missing_mega_stones_are_filled():
    items = [
        {
            "slug": "choice-band",
            "name": "Choice Band",
            "category": "Hold Items",
            "effect": "Boosts Attack.",
            "location": "Shop ??? VP",
        },
        {
            "slug": "adrenaline-orb",
            "name": "Adrenaline Orb",
            "category": "Miscellaneous Items",
            "effect": "Boosts Speed after Intimidate.",
            "location": "Shop ??? VP",
        },
        {
            "slug": "venusaurite",
            "name": "Venusaurite",
            "category": "Mega Stone",
            "effect": "A held item that allows Venusaur to Mega Evolve.",
            "location": "Shop 2000 VP",
        },
    ]

    result = apply_ingame_shop_facts(items)
    by_slug = {item["slug"]: item for item in result}

    assert by_slug["choice-band"]["location"] == "Shop 1000 VP"
    assert by_slug["adrenaline-orb"]["location"] == "Shop 700 VP"
    assert by_slug["adrenaline-orb"]["category"] == "Hold Items"
    assert by_slug["venusaurite"]["location"] == "Shop 2000 VP"
    assert by_slug["latiasite"]["location"] == "Shop 2000 VP"
    assert by_slug["latiasite"]["effect"] == "A held item that allows Latias to Mega Evolve."
    assert by_slug["tatsugirinite"]["sprite"].endswith("/tatsugirinite.png")
    assert [item["name"] for item in result] == [
        "Adrenaline Orb",
        "Choice Band",
        "Heatranite",
        "Latiasite",
        "Latiosite",
        "Tatsugirinite",
        "Venusaurite",
    ]


def test_existing_stone_is_not_duplicated():
    items = [
        {
            "slug": "latiasite",
            "name": "Latiasite",
            "category": "Mega Stone",
            "effect": "Already listed.",
            "location": "Shop ??? VP",
        }
    ]
    result = apply_ingame_shop_facts(items)
    latiasite = next(item for item in result if item["slug"] == "latiasite")
    assert [item["slug"] for item in result].count("latiasite") == 1
    assert latiasite["location"] == "Shop 2000 VP"
    assert latiasite["effect"] == "Already listed."
