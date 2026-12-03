"""Facts the Champions pages still omit, filled from the game and the M-D patch notes.

These run after each scrape so a later Serebii refresh does not wipe them.
Each fill is skipped once Serebii publishes the same information.
"""

from __future__ import annotations

import re
from typing import Any

_FLASH_FIRE_NOTE = (
    " When the Ability Flash Fire is activated, the Pokémon gains the Fire Boost status."
    " The Fire Boost status will persist even if the Pokémon Mega Evolves."
)

_COMMANDER_NOTE = (
    " While Commander is active, Tatsugiri is no longer on the field."
    " Spread moves then hit Dondozo as a single target, and moves aimed at Tatsugiri"
    " are redirected to Dondozo."
)

_MIRROR_HERB_EFFECT = (
    "When an opponent's stats are boosted, this item allows the holder to boost its own"
    " stats in the exact same way. Disappears for the duration of the battle after a single use."
)

_LEVITATE = {
    "slug": "levitate",
    "name": "Levitate",
    "url": "https://www.serebii.net/abilitydex/levitate.shtml",
}

_MANUAL_MEGA_ABILITIES = (
    {
        "national_dex": 380,
        "pokemon": "Mega Latias",
        "pokemon_slug": "latias",
        "types": ["dragon", "psychic"],
        "abilities": [dict(_LEVITATE)],
    },
    {
        "national_dex": 381,
        "pokemon": "Mega Latios",
        "pokemon_slug": "latios",
        "types": ["dragon", "psychic"],
        "abilities": [dict(_LEVITATE)],
    },
)


def _append_once(description: str | None, note: str, marker: str) -> str | None:
    if not description or marker.lower() in description.lower():
        return description
    return description.rstrip() + note


def _patch_ability_list(abilities: list[dict[str, Any]] | None) -> None:
    for ability in abilities or []:
        name = ability.get("name")
        if name == "Flash Fire":
            ability["description"] = _append_once(
                ability.get("description"), _FLASH_FIRE_NOTE, "Fire Boost"
            )
        elif name == "Commander":
            ability["description"] = _append_once(
                ability.get("description"), _COMMANDER_NOTE, "no longer on the field"
            )


def apply_manual_pokemon_facts(pokedex: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add the M-D Flash Fire and Commander rules Serebii's blurbs still omit."""
    for species in pokedex:
        _patch_ability_list(species.get("abilities"))
        for form in species.get("forms") or []:
            _patch_ability_list(form.get("abilities"))
    return pokedex


def apply_manual_item_facts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop Mirror Herb's picnic sentence. Champions has no picnics."""
    for item in items:
        if item.get("slug") != "mirror-herb":
            continue
        effect = item.get("effect") or ""
        if re.search(r"picnic", effect, re.IGNORECASE):
            item["effect"] = _MIRROR_HERB_EFFECT
    return items


def apply_manual_mega_abilities(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add Mega Latias and Mega Latios while the summary page omits them."""
    present = {(entry.get("national_dex"), entry.get("pokemon")) for entry in entries}
    for entry in _MANUAL_MEGA_ABILITIES:
        key = (entry["national_dex"], entry["pokemon"])
        if key not in present:
            entries.append({**entry, "abilities": [dict(ability) for ability in entry["abilities"]]})
            present.add(key)
    entries.sort(key=lambda entry: (entry.get("national_dex") or 0, entry.get("pokemon") or ""))
    return entries
