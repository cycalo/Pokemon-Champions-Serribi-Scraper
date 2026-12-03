"""Manual fills for facts the Champions pages still omit."""

from scrapers.manual_facts import (
    apply_manual_item_facts,
    apply_manual_mega_abilities,
    apply_manual_pokemon_facts,
)


def test_flash_fire_and_commander_notes_are_appended_once():
    pokedex = [
        {
            "slug": "heatran",
            "abilities": [
                {
                    "name": "Flash Fire",
                    "description": "User's Fire-type moves deal 1.5 times damage.",
                }
            ],
            "forms": [],
        },
        {
            "slug": "tatsugiri",
            "abilities": [
                {
                    "name": "Commander",
                    "description": "Tatsugiri goes into Dondozo's mouth.",
                }
            ],
            "forms": [{"name": "Droopy Form", "abilities": [
                {"name": "Commander", "description": "Tatsugiri goes into Dondozo's mouth."}
            ]}],
        },
    ]

    apply_manual_pokemon_facts(pokedex)
    flash = pokedex[0]["abilities"][0]["description"]
    commander = pokedex[1]["abilities"][0]["description"]
    assert "Fire Boost" in flash
    assert "Mega Evolves" in flash
    assert "no longer on the field" in commander
    assert "redirected to Dondozo" in commander

    apply_manual_pokemon_facts(pokedex)
    assert pokedex[0]["abilities"][0]["description"].count("Mega Evolves") == 1
    assert pokedex[1]["forms"][0]["abilities"][0]["description"].count("no longer on the field") == 1


def test_mirror_herb_drops_the_picnic_sentence():
    items = [
        {
            "slug": "mirror-herb",
            "effect": "Stats are copied once.In Picnics, the holder learns an Egg Move.",
        }
    ]
    apply_manual_item_facts(items)
    assert "Picnic" not in items[0]["effect"]
    assert "Disappears for the duration of the battle" in items[0]["effect"]


def test_mega_latias_and_latios_are_inserted_in_dex_order():
    entries = [
        {"national_dex": 359, "pokemon": "Mega Absol", "abilities": []},
        {"national_dex": 485, "pokemon": "Mega Heatran", "abilities": []},
    ]
    result = apply_manual_mega_abilities(entries)
    names = [entry["pokemon"] for entry in result]
    assert names == ["Mega Absol", "Mega Latias", "Mega Latios", "Mega Heatran"]
    latias = next(entry for entry in result if entry["pokemon"] == "Mega Latias")
    assert latias["abilities"][0]["name"] == "Levitate"
    again = apply_manual_mega_abilities(result)
    assert [entry["pokemon"] for entry in again] == names
