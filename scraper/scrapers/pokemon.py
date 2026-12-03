"""Scrape the Pokemon Champions pokedex listing plus each Pokémon's detail page."""
from __future__ import annotations

import copy
import re
from typing import Any, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from ._utils import (
    BASE_URL,
    absolute_url,
    clean_text,
    fetch_html,
    make_soup,
    parse_number,
    parse_stat_range_low,
    polite_sleep,
    slug_from_href,
)

LIST_URL = "https://www.serebii.net/pokemonchampions/pokemon.shtml"

STAT_KEYS = ["hp", "attack", "defense", "sp_attack", "sp_defense", "speed"]

TYPE_COLUMN_ORDER = [
    "normal", "fire", "water", "electric", "grass", "ice",
    "fighting", "poison", "ground", "flying", "psychic", "bug",
    "rock", "ghost", "dragon", "dark", "steel", "fairy",
]

# Champions Rotom page lists one shared weakness row per appliance + base; types per row
# live in the Name table. Order here is the canonical export order for apps.
ROTOM_FORM_SPECS: tuple[tuple[str, str, str], ...] = (
    ("Rotom (Base)", "base", "479"),
    ("Heat Rotom", "heat", "479-h"),
    ("Wash Rotom", "wash", "479-w"),
    ("Frost Rotom", "frost", "479-f"),
    ("Fan Rotom", "fan", "479-s"),
    ("Mow Rotom", "mow", "479-m"),
)


def _extract_types_from_cell(cell: Optional[Tag]) -> list[str]:
    if cell is None:
        return []
    types: list[str] = []
    for img in cell.find_all("img"):
        src = img.get("src", "")
        m = re.search(r"/type/([a-zA-Z]+)\.gif", src)
        if m:
            t = m.group(1).lower()
            if t not in types and t not in {"physical", "special", "other"}:
                types.append(t)
    return types


def scrape_pokemon_list(url: str = LIST_URL) -> list[dict[str, Any]]:
    """Return compact list of every Pokémon listed on the Champions dex page.

    Each entry is either a base-form Pokémon (e.g. Venusaur) or a Mega form
    sharing the same national dex number/slug. Full details come from the
    per-Pokémon page.
    """
    html = fetch_html(url)
    soup = make_soup(html)

    target = None
    for table in soup.find_all("table", class_="tab"):
        rows = table.find_all("tr", recursive=False)
        if len(rows) < 10:
            continue
        hdr = [clean_text(c).lower() for c in rows[0].find_all(["td", "th"], recursive=False)]
        if "no." in hdr and "name" in hdr and "type" in hdr:
            target = table
            break

    if target is None:
        raise RuntimeError("Could not locate Pokémon listing table on pokemon.shtml")

    entries: list[dict[str, Any]] = []
    for row in target.find_all("tr", recursive=False)[1:]:
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) < 4:
            continue

        no_cell, pic_cell, name_cell, type_cell = cells[:4]

        name = clean_text(name_cell)
        if not name:
            continue

        dex_raw = clean_text(no_cell).lstrip("#")
        dex = int(dex_raw) if dex_raw.isdigit() else None

        anchor = name_cell.find("a")
        href = anchor.get("href") if anchor else None

        sprite_img = pic_cell.find("img")
        sprite = absolute_url(sprite_img.get("src")) if sprite_img else None

        types = _extract_types_from_cell(type_cell)

        entries.append(
            {
                "national_dex": dex,
                "name": name,
                "slug": slug_from_href(href),
                "page_url": absolute_url(href),
                "types": types,
                "sprite": sprite,
                "is_mega": name.lower().startswith("mega "),
            }
        )

    return entries


def _parse_nested_multiform_types(type_cell: Tag) -> dict[str, list[str]]:
    """Parse per-form typings from a nested table inside the Name dextable Type cell.

    Serebii stacks rows like ``Normal | Fire`` and ``Alolan | Ice Fairy`` in one cell.
    """
    inner = type_cell.find("table")
    if inner is None:
        return {}

    mapping: dict[str, list[str]] = {}
    for tr in inner.find_all("tr", recursive=False):
        tds = tr.find_all(["td", "th"], recursive=False)
        if len(tds) < 2:
            continue
        label = clean_text(tds[0]).lower()
        types = _extract_types_from_cell(tds[1])
        if label and types:
            mapping[label] = types
    return mapping


def _parse_multiform_types_from_name_table(table: Tag) -> dict[str, list[str]]:
    """Return nested per-form type rows from a Name dextable, if present."""
    rows = table.find_all("tr", recursive=False)
    if len(rows) < 2:
        return {}

    labels = [clean_text(c).lower() for c in rows[0].find_all(["td", "th"], recursive=False)]
    if "type" not in labels:
        return {}

    value_cells = rows[1].find_all(["td", "th"], recursive=False)
    type_idx = labels.index("type")
    if type_idx >= len(value_cells):
        return {}

    return _parse_nested_multiform_types(value_cells[type_idx])


def _resolve_multiform_types_for_form_name(
    form_name: Optional[str],
    multiform_types: dict[str, list[str]],
    *,
    is_base: bool = False,
) -> Optional[list[str]]:
    """Map a parsed form title onto the correct nested Type row."""
    if not multiform_types:
        return None

    fn = (form_name or "").lower()
    keyword_labels = (
        ("alolan", "alolan"),
        ("galarian", "galarian"),
        ("hisuian", "hisuian"),
        ("paldean", "paldean"),
        ("male", "male"),
        ("female", "female"),
        ("sunny form", "sunny form"),
        ("rainy form", "rainy form"),
        ("snowy form", "snowy form"),
    )
    for keyword, label in keyword_labels:
        if keyword in fn and label in multiform_types:
            return list(multiform_types[label])

    if is_base and "normal" in multiform_types:
        return list(multiform_types["normal"])

    if is_base:
        for label, types in multiform_types.items():
            if label in {"alolan", "galarian", "hisuian", "paldean"}:
                continue
            if " form" in label:
                continue
            return list(types)

    return None


def _apply_multiform_types_to_species(
    species: dict[str, Any],
    multiform_types: dict[str, list[str]],
) -> None:
    """Correct base and alternate-form typings when Serebii nests them in one table."""
    if not multiform_types:
        return

    base_types = _resolve_multiform_types_for_form_name(
        species.get("name"),
        multiform_types,
        is_base=True,
    )
    if base_types:
        species["types"] = base_types

    for entry in species.get("forms") or []:
        if entry.get("types"):
            continue
        resolved = _resolve_multiform_types_for_form_name(entry.get("name"), multiform_types)
        if resolved:
            entry["types"] = resolved


def _find_primary_name_table(groups: list[tuple[Optional[str], list[Tag]]]) -> Optional[Tag]:
    """Return the first Name dextable on a species page (usually the default form)."""
    for _, tables in groups:
        for table in tables:
            if _classify_dextable(table) == "name":
                return table
    return None


def _parse_name_table(table: Tag) -> dict[str, Any]:
    """Parse the 'Name / Other Names / No. / Gender Ratio / Type' info block."""
    info: dict[str, Any] = {}
    rows = table.find_all("tr", recursive=False)
    if not rows:
        return info

    # Row 0 has header labels like ["Name", "Other Names", "No.", "Gender Ratio", "Type"].
    labels: list[str] = []
    for cell in rows[0].find_all(["td", "th"], recursive=False):
        labels.append(clean_text(cell).lower())

    if len(rows) >= 2:
        value_cells = rows[1].find_all(["td", "th"], recursive=False)
        for label, cell in zip(labels, value_cells):
            if label == "name":
                info["name"] = clean_text(cell)
            elif label == "no.":
                txt = clean_text(cell)
                m = re.search(r"#(\d+)", txt)
                info["national_dex"] = int(m.group(1)) if m else None
            elif label == "type":
                multiform_types = _parse_nested_multiform_types(cell)
                if multiform_types:
                    info["multiform_types"] = multiform_types
                    info["types"] = _resolve_multiform_types_for_form_name(
                        info.get("name"),
                        multiform_types,
                        is_base=True,
                    ) or _extract_types_from_cell(cell)
                else:
                    info["types"] = _extract_types_from_cell(cell)
            elif label == "gender ratio":
                info["gender_ratio"] = clean_text(cell) or None
            elif label == "other names":
                info["other_names"] = clean_text(cell) or None

    if len(rows) >= 4:
        labels2 = [clean_text(c).lower() for c in rows[2].find_all(["td", "th"], recursive=False)]
        values2 = rows[3].find_all(["td", "th"], recursive=False)
        for label, cell in zip(labels2, values2):
            if label == "classification":
                info["classification"] = clean_text(cell) or None
            elif label == "height":
                info["height"] = clean_text(cell) or None
            elif label == "weight":
                info["weight"] = clean_text(cell) or None
            elif label == "capture rate":
                info["capture_rate"] = clean_text(cell) or None

    return info


_ABILITY_SECTION_HEADING = re.compile(r"(?i).+\babilities\s*$")


def _description_after_ability_link(anchor: Tag) -> Optional[str]:
    """Text after an ability link, stopping at the next ability link or form heading.

    A colon inside the sentence (``All status problems: Burn...``) stays in the
    description. A parenthetical such as ``(Male)`` lives on the link, so it
    does not glue the next ability onto this one. HTML comments are ignored.
    """
    parts: list[str] = []
    for sibling in anchor.next_siblings:
        if isinstance(sibling, Comment):
            continue
        if isinstance(sibling, Tag) and sibling.name == "a" and "abilitydex" in (sibling.get("href") or ""):
            break
        if isinstance(sibling, Tag) and sibling.name == "b" and sibling.find_parent("a") is None:
            heading = " ".join(sibling.get_text(" ", strip=True).split())
            # "Special" / "Standard" are section labels on Greninja, not description text.
            if _ABILITY_SECTION_HEADING.search(heading) or heading.lower() in {"standard", "special"}:
                break
        if isinstance(sibling, Tag) and sibling.find("a", href=re.compile(r"abilitydex")):
            break
        if isinstance(sibling, Tag):
            parts.append(sibling.get_text(" ", strip=True))
        else:
            parts.append(str(sibling))
    text = " ".join(" ".join(parts).split())
    text = re.sub(r"^:\s*", "", text).strip()
    # Serebii leaves a stray colon before the next ability block ("50%. :").
    text = re.sub(r"\s+:\s*$", "", text).strip()
    return text or None


def _parse_abilities_table(table: Tag) -> list[dict[str, Any]]:
    """Parse the abilities dextable. Returns list of {slug, name, description}."""
    abilities: list[dict[str, Any]] = []
    rows = table.find_all("tr", recursive=False)
    if len(rows) < 1:
        return abilities

    # First cell: 'Abilities : A - B - C' with <a> per ability.
    first_cells = rows[0].find_all(["td", "th"], recursive=False)
    if not first_cells:
        return abilities
    ability_links = first_cells[0].find_all("a")

    for link in ability_links:
        abilities.append(
            {
                "slug": slug_from_href(link.get("href")),
                "name": clean_text(link),
                "url": absolute_url(link.get("href")),
                "description": None,
            }
        )

    # Row 2 repeats each ability link, then its description.
    if len(rows) >= 2:
        info_cells = rows[1].find_all(["td", "th"], recursive=False)
        if info_cells:
            anchors = [
                anchor
                for anchor in info_cells[0].find_all("a")
                if "abilitydex" in (anchor.get("href") or "")
            ]
            if len(anchors) == len(abilities):
                for ability, anchor in zip(abilities, anchors):
                    ability["description"] = _description_after_ability_link(anchor)
    return abilities


def _parse_weakness_table(table: Tag) -> Optional[dict[str, float]]:
    """Parse the 18-column type-effectiveness table."""
    rows = table.find_all("tr", recursive=False)
    if len(rows) < 3:
        return None

    # Row 1: type icons, row 2: multipliers (*1, *2, *0.5, etc.)
    icon_cells = rows[1].find_all(["td", "th"], recursive=False)
    value_cells = rows[2].find_all(["td", "th"], recursive=False)
    if not icon_cells or not value_cells:
        return None

    types_order: list[str] = []
    for c in icon_cells:
        img = c.find("img")
        if img and img.get("src"):
            m = re.search(r"/type/(?:icon/)?([a-zA-Z]+)\.(?:gif|png)", img["src"])
            if m:
                types_order.append(m.group(1).lower())
                continue
        types_order.append("")

    result: dict[str, float] = {}
    for type_name, cell in zip(types_order, value_cells):
        if not type_name:
            continue
        txt = clean_text(cell).replace("*", "").strip()
        if not txt:
            continue
        try:
            result[type_name] = float(txt)
        except ValueError:
            continue

    return result or None


def _rotom_serebii_label_to_canonical(label: str) -> str:
    t = label.strip()
    if t == "Rotom":
        return "Rotom (Base)"
    return t


def _parse_rotom_multiform_type_rows(soup: BeautifulSoup) -> dict[str, list[str]]:
    """Parse the nested Type table on Rotom's Name dextable (one row per form)."""
    mapping: dict[str, list[str]] = {}
    for table in soup.find_all("table", class_="dextable"):
        rows = table.find_all("tr", recursive=False)
        if len(rows) < 2:
            continue
        hdr = [clean_text(c).lower() for c in rows[0].find_all(["td", "th"], recursive=False)]
        if "name" not in hdr or "type" not in hdr:
            continue
        value_cells = rows[1].find_all(["td", "th"], recursive=False)
        if len(value_cells) <= hdr.index("type"):
            continue
        type_cell = value_cells[hdr.index("type")]
        inner = type_cell.find("table")
        if inner is None:
            continue
        for tr in inner.find_all("tr", recursive=False):
            tds = tr.find_all(["td", "th"], recursive=False)
            if len(tds) < 2:
                continue
            raw_name = clean_text(tds[0])
            types = _extract_types_from_cell(tds[1])
            if raw_name and types:
                mapping[_rotom_serebii_label_to_canonical(raw_name)] = types
        if mapping:
            return mapping
    return mapping


def _normalize_type_slug(raw: str) -> str:
    if raw == "psychict":
        return "psychic"
    return raw


def _is_rotom_weakness_icon_row(cells: list[Tag]) -> bool:
    if len(cells) < 10:
        return False
    hits = 0
    for c in cells:
        cls = c.get("class") or []
        if "footype" not in cls:
            continue
        if c.find("img") and re.search(r"/type/(?:icon/)?([a-zA-Z]+)\.(?:gif|png)", c.get_text() + (c.find("img").get("src") or "")):
            hits += 1
    return hits >= 10


def _is_rotom_weakness_multiplier_row(cells: list[Tag]) -> bool:
    if len(cells) < 10:
        return False
    for c in cells:
        cls = c.get("class") or []
        if "footype" not in cls:
            return False
        txt = clean_text(c).replace("*", "").strip()
        if not re.fullmatch(r"\d*\.?\d+", txt):
            return False
    return True


def _parse_rotom_weakness_sections(table: Tag) -> list[tuple[str, dict[str, float]]]:
    """Parse stacked 'Damage Taken <i>…</i>' weakness blocks (base row has no subheading)."""
    rows = table.find_all("tr", recursive=False)
    types_order: list[str] = []
    sections: list[tuple[str, dict[str, float]]] = []
    pending_label: Optional[str] = None

    for row in rows:
        cells = row.find_all(["td", "th"], recursive=False)
        if not cells:
            continue

        if not types_order and _is_rotom_weakness_icon_row(cells):
            for c in cells:
                img = c.find("img")
                if not img:
                    continue
                src = img.get("src", "")
                m = re.search(r"/type/(?:icon/)?([a-zA-Z]+)\.(?:gif|png)", src)
                if m:
                    types_order.append(_normalize_type_slug(m.group(1).lower()))
            continue

        if len(cells) == 1:
            txt = clean_text(cells[0])
            if "damage taken" in txt.lower():
                italic = cells[0].find("i")
                pending_label = clean_text(italic) if italic else None
                continue

        if types_order and _is_rotom_weakness_multiplier_row(cells):
            label = pending_label or "Rotom (Base)"
            label = _rotom_serebii_label_to_canonical(label)
            eff: dict[str, float] = {}
            for type_name, cell in zip(types_order, cells):
                if not type_name:
                    continue
                raw = clean_text(cell).replace("*", "").strip()
                if not raw:
                    continue
                try:
                    eff[type_name] = float(raw)
                except ValueError:
                    continue
            if eff:
                sections.append((label, eff))
            pending_label = None

    return sections


def _find_rotom_weakness_table(soup: BeautifulSoup) -> Optional[Tag]:
    for table in soup.find_all("table", class_="dextable"):
        if not table.find(string=re.compile(r"Weakness", re.I)):
            continue
        if table.find(string=re.compile(r"Damage Taken", re.I)):
            return table
    return None


def _find_champions_stats_table(soup: BeautifulSoup, *, alternate: bool) -> Optional[Tag]:
    for table in soup.find_all("table", class_="dextable"):
        head = table.find(["td", "th"], class_="fooevo")
        if head is None:
            continue
        h2 = head.find("h2")
        raw = clean_text(h2) if h2 else clean_text(head)
        low = raw.lower().strip()
        if alternate:
            if "alternate" in low and "stats" in low:
                return table
        else:
            if re.match(r"(?i)^stats\s*$", raw.strip()):
                return table
    return None


def _parse_sprite_select_keys(soup: BeautifulSoup) -> dict[str, str]:
    """Map sprite title (e.g. 'Heat Rotom') -> data-key (e.g. '479-h')."""
    keys: dict[str, str] = {}
    for a in soup.select("a.sprite-select"):
        title = (a.get("title") or "").strip()
        dk = (a.get("data-key") or "").strip()
        if title and dk:
            keys[_rotom_serebii_label_to_canonical(title)] = dk
    return keys


def _normalize_rotom_detail(soup: BeautifulSoup, detail: dict[str, Any]) -> None:
    """Replace merged Rotom data with six explicit appliance + base variants."""
    type_by_form = _parse_rotom_multiform_type_rows(soup)
    wtable = _find_rotom_weakness_table(soup)
    if not type_by_form or wtable is None:
        return

    weak_sections = _parse_rotom_weakness_sections(wtable)
    eff_by_form = {label: eff for label, eff in weak_sections}

    base_stats_table = _find_champions_stats_table(soup, alternate=False)
    alt_stats_table = _find_champions_stats_table(soup, alternate=True)
    base_stats = _parse_stats_table(base_stats_table) if base_stats_table else detail.get("stats")
    alt_stats = _parse_stats_table(alt_stats_table) if alt_stats_table else base_stats

    sprite_keys = _parse_sprite_select_keys(soup)
    abilities = detail.get("abilities") or []

    form_entries: list[dict[str, Any]] = []
    for display_name, form_key, default_sprite_key in ROTOM_FORM_SPECS:
        types = type_by_form.get(display_name)
        if not types:
            continue
        stats = base_stats if form_key == "base" else alt_stats
        if (
            form_key != "base"
            and isinstance(stats, dict)
            and isinstance(base_stats, dict)
        ):
            bb = base_stats.get("base")
            if isinstance(bb, dict) and bb.get("hp") is not None:
                sb = stats.get("base")
                if isinstance(sb, dict):
                    sb["hp"] = bb["hp"]
                    _recalculate_champions_stat_total(stats)
        eff = eff_by_form.get(display_name)
        if eff is None:
            continue
        form_entries.append(
            {
                "name": display_name,
                "form_key": form_key,
                "sprite_key": sprite_keys.get(display_name, default_sprite_key),
                "types": types,
                "abilities": abilities,
                "stats": stats,
                "type_effectiveness": eff,
                "classification": detail.get("classification"),
                "height": detail.get("height"),
                "weight": detail.get("weight"),
                "is_mega": False,
            }
        )

    if len(form_entries) != len(ROTOM_FORM_SPECS):
        return

    base_block = form_entries[0]
    detail["types"] = base_block["types"]
    detail["stats"] = base_block["stats"]
    detail["type_effectiveness"] = base_block["type_effectiveness"]
    detail["forms"] = form_entries


def _parse_mainline_bst_row(
    label_row: Tag,
    bst_row: Tag,
) -> Optional[dict[str, Any]]:
    """Parse Serebii's classic ``Base Stats - Total: N`` row into ``{base, total}``.

    This is mainline BST (e.g. Charizard 78/84/78/109/85/100), distinct from the
    Champions combat values taken from Max Stats — Neutral Nature.
    """
    label_to_key = {
        "hp": "hp",
        "attack": "attack",
        "defense": "defense",
        "sp. attack": "sp_attack",
        "sp. defense": "sp_defense",
        "speed": "speed",
    }
    label_cells = [clean_text(c).lower() for c in label_row.find_all(["td", "th"], recursive=False)]
    bst_cells = [clean_text(c) for c in bst_row.find_all(["td", "th"], recursive=False)]
    mainline: dict[str, Optional[int]] = {k: None for k in STAT_KEYS}
    for label, value in zip(label_cells, bst_cells):
        key = label_to_key.get(label)
        if key is not None:
            mainline[key] = parse_number(value)
    if all(v is None for v in mainline.values()):
        return None
    total = sum(v for v in mainline.values() if v is not None) or None
    # Prefer the Total printed in the first cell when present and consistent.
    if bst_cells:
        m = re.search(r"total:\s*(\d+)", bst_cells[0].lower())
        if m:
            printed = int(m.group(1))
            if total is None or printed == total:
                total = printed
    return {"base": mainline, "total": total}


def _parse_stats_table(table: Tag) -> Optional[dict[str, Any]]:
    """Parse the Stats dextable for Pokémon Champions.

    In-game Champions stats match the **low** end of each range on the **Max
    Stats / Neutral Nature** row. Those remain under ``base`` / ``total`` so
    existing app clients keep working.

    The classic mainline **Base Stats** BST row is also scraped when present and
    exposed additively as ``mainline`` (same ``{base, total}`` shape). Older
    clients that only read ``base`` / ``total`` ignore the new key.
    """
    rows = table.find_all("tr", recursive=False)
    if len(rows) < 3:
        return None

    label_row = None
    serebii_bst_row = None
    neutral_max_row = None
    for row in rows:
        cells = row.find_all(["td", "th"], recursive=False)
        cell_texts = [clean_text(c) for c in cells]
        lowered = [t.lower() for t in cell_texts]
        if "hp" in lowered and "attack" in lowered and label_row is None:
            label_row = row
            continue
        if label_row is not None and cells:
            c0 = cell_texts[0].lower()
            if serebii_bst_row is None and "base stats" in c0:
                serebii_bst_row = row
                continue
            if "max stats" in c0 and "neutral" in c0:
                neutral_max_row = row
                continue

    if label_row is None:
        return None

    base_stats: dict[str, Optional[int]] = {k: None for k in STAT_KEYS}

    if neutral_max_row is not None:
        cells = [clean_text(c) for c in neutral_max_row.find_all(["td", "th"], recursive=False)]
        offset = 2 if len(cells) > 7 and cells[1].lower() == "standard" else 1
        for i, key in enumerate(STAT_KEYS):
            if offset + i < len(cells):
                base_stats[key] = parse_stat_range_low(cells[offset + i])
    elif serebii_bst_row is not None:
        # Rare fallback: no Max Stats row — keep Champions ``base`` filled from BST
        # so older clients still receive six integers under the existing keys.
        fallback = _parse_mainline_bst_row(label_row, serebii_bst_row)
        if fallback is None:
            return None
        base_stats = fallback["base"]
    else:
        return None

    total = sum(v for v in base_stats.values() if v is not None) or None

    result: dict[str, Any] = {
        "base": base_stats,
        "total": total,
    }

    if serebii_bst_row is not None:
        mainline = _parse_mainline_bst_row(label_row, serebii_bst_row)
        if mainline is not None:
            result["mainline"] = mainline

    return result


def _recalculate_champions_stat_total(stats: dict[str, Any]) -> None:
    """Recompute ``stats['total']`` from integer values in ``stats['base']``."""
    base_stats = stats.get("base")
    if not isinstance(base_stats, dict):
        return
    total = sum(v for v in base_stats.values() if isinstance(v, int))
    stats["total"] = total if total else None


def _champions_reference_hp_for_form_sync(
    default_form_stats: Optional[dict[str, Any]],
    all_form_groups: list[dict[str, Any]],
) -> Optional[int]:
    """HP value used to align non–Mega forms with the species' Champions default HP.

    Normally this comes from the first form group's stats (plain ``Stats`` table).
    Some pages (e.g. Floette) omit that table and only list variant/Mega stat blocks;
    Eternal Floette then wrongly keeps the main-series HP from its own table while
    Champions matches regular Floette. In that case we take the **maximum** HP
    seen across all parsed form stat blocks on the page, which matches the
    in-game Champions value for Floette (149 vs 134 on Serebii's Eternal table).
    """
    if default_form_stats:
        base_block = default_form_stats.get("base")
        if isinstance(base_block, dict) and base_block.get("hp") is not None:
            return base_block["hp"]

    candidates: list[int] = []
    for grp in all_form_groups:
        st = grp.get("stats")
        if not isinstance(st, dict):
            continue
        inner = st.get("base")
        if isinstance(inner, dict) and isinstance(inner.get("hp"), int):
            candidates.append(inner["hp"])
    return max(candidates) if candidates else None


def apply_champions_shared_base_hp_to_form_entries(
    default_form_stats: Optional[dict[str, Any]],
    form_entries: list[dict[str, Any]],
    *,
    all_form_groups: Optional[list[dict[str, Any]]] = None,
) -> None:
    """Align alternate-form HP with the default form for Pokémon Champions.

    In Champions, non–Mega regional and other alternate forms use the **same HP
    as the default form** on the species page; other stats come from each form's
    table. Serebii still lists main-series HP per form, so we overwrite ``hp`` for
    every form entry except Mega Evolutions, then refresh the stat total.

    When the species has no plain ``Stats`` dextable (``default_form_stats`` is
    ``None`` or lacks HP), ``all_form_groups`` must include every parsed form group
    so a fallback reference HP can be inferred (see
    :func:`_champions_reference_hp_for_form_sync`).
    """
    if not form_entries:
        return
    groups = all_form_groups if all_form_groups is not None else []
    base_hp = _champions_reference_hp_for_form_sync(default_form_stats, groups)
    if base_hp is None:
        return

    for entry in form_entries:
        if entry.get("is_mega"):
            continue
        st = entry.get("stats")
        if not isinstance(st, dict):
            continue
        inner = st.get("base")
        if not isinstance(inner, dict):
            continue
        inner["hp"] = base_hp
        _recalculate_champions_stat_total(st)


def _stats_variant_form_title(table: Tag) -> Optional[str]:
    """If this is a secondary stats block (e.g. 'Stats - Galarian Slowking'), return the subtitle."""
    for cell in table.find_all(["td", "th"], class_="fooevo", recursive=True):
        raw = clean_text(cell).strip()
        m = re.match(r"(?i)stats\s*-\s*(.+)", raw)
        if m:
            title = m.group(1).strip()
            # Serebii uses 'Stats - ' with nothing after for some Megas; do not start a new form group.
            return title or None
    return None


KNOWN_SECTION_HEADS = {
    "standard moves",
    "evolutionary chain",
    "gender differences",
    "alternate forms",
    "picture",
    "name",
    "stats",
    "other names",
    "no.",
    "gender ratio",
    "type",
    "abilities",
    "classification",
    "height",
    "weight",
    "capture rate",
}


def _is_form_caption(table: Tag) -> Optional[str]:
    """Return the form title if this dextable is a form-separator (e.g. 'Mega Venusaur')."""
    rows = table.find_all("tr", recursive=False)
    if not rows:
        return None

    first_row_cells = rows[0].find_all(["td", "th"], recursive=False)
    if not first_row_cells:
        return None

    first_cell = first_row_cells[0]
    if "fooevo" not in (first_cell.get("class") or []):
        return None
    if len(first_row_cells) != 1:
        return None

    title = clean_text(first_cell)
    if not title or title.lower() in KNOWN_SECTION_HEADS or title.lower().startswith("stats"):
        return None
    if len(rows) > 1:
        # A form-caption table may contain the form banner + picture. Other tables
        # with useful content have labelled columns; if subsequent rows contain
        # tabular info (multiple cells per row), skip classifying as caption.
        for other in rows[1:]:
            cells = other.find_all(["td", "th"], recursive=False)
            if len(cells) > 1:
                return None

    return title


def _is_regional_form_standard_moves_table(table: Tag) -> bool:
    """Serebii uses headers like *Alola Form Standard Moves* / *Galarian Form Standard Moves* for regional learnsets.

    The plain *Standard Moves* table is the default species learnset; these regional tables are a separate
    dextable and must be classified as *moves* (not *unknown*).
    """
    heads = [clean_text(h) for h in table.find_all("td", class_="fooevo", recursive=True)]
    h0 = (heads[0] or "").lower() if heads else ""
    if h0 == "standard moves":
        return False
    # "Standard Moves - <form>" is a secondary learnset, handled elsewhere.
    # Only headers like "Alola Form Standard Moves" are regional.
    if "form standard moves" in h0:
        return True
    return False


def _is_plain_base_stats_dextable(table: Tag) -> bool:
    """True for the dextable headed exactly ``Stats`` (the default form), not ``Stats - Alolan *`` style."""
    for cell in table.find_all(["td", "th"], class_="fooevo", recursive=True):
        raw = clean_text(cell)
        if re.match(r"(?i)^stats\s*$", raw):
            return True
    return False


def _moves_table_header(table: Tag) -> str:
    heads = [clean_text(h) for h in table.find_all("td", class_="fooevo", recursive=True)]
    return (heads[0] or "").strip()


def _secondary_moves_form_title(table: Tag) -> Optional[str]:
    """Form title from headers like ``Standard Moves - Female`` (not regional learnsets)."""
    hl = _moves_table_header(table).lower()
    if hl == "standard moves":
        return None
    if hl.startswith("standard moves - "):
        title = _moves_table_header(table).split(" - ", 1)[1].strip()
        if title.lower() == "male":
            return None
        return title
    return None


def _find_secondary_learnset_split(
    dextables: list[Tag],
) -> Optional[list[tuple[Optional[str], int, Optional[int]]]]:
    """Split pages with multiple non-regional learnsets (Toxtricity, Indeedee, …)."""
    move_blocks: list[tuple[int, Optional[str]]] = []
    stats_blocks: list[tuple[int, Optional[str]]] = []
    for i, table in enumerate(dextables):
        kind = _classify_dextable(table)
        if kind == "moves" and not _is_regional_form_standard_moves_table(table):
            move_blocks.append((i, _secondary_moves_form_title(table)))
        elif kind == "stats":
            stats_blocks.append((i, _stats_variant_form_title(table)))

    if len(move_blocks) < 2:
        return None

    relevant_stats = [
        (index, title)
        for index, title in stats_blocks
        if index > move_blocks[0][0]
    ]
    plain_stats = next((index for index, title in relevant_stats if title is None), None)

    blocks: list[tuple[Optional[str], int, Optional[int]]] = []
    for move_index, form_title in move_blocks:
        stats_index = plain_stats
        if form_title:
            form_low = form_title.lower()
            for stat_index, stat_title in relevant_stats:
                if stat_title and (
                    form_low in stat_title.lower() or stat_title.lower() in form_low
                ):
                    stats_index = stat_index
                    break
        blocks.append((form_title, move_index, stats_index))

    return blocks


def _groups_from_learnset_blocks(
    dextables: list[Tag],
    blocks: list[tuple[Optional[str], int, Optional[int]]],
) -> list[tuple[Optional[str], list[Tag]]]:
    prefix = dextables[: blocks[0][1]]
    groups: list[tuple[Optional[str], list[Tag]]] = []
    last_stats = max(
        (stats_index for _, _, stats_index in blocks if stats_index is not None),
        default=blocks[-1][1],
    )
    tail_start = last_stats + 1

    for form_title, move_index, stats_index in blocks:
        tables = list(prefix) + [dextables[move_index]]
        if stats_index is not None:
            tables.append(dextables[stats_index])
        groups.append((form_title, tables))

    groups.extend(_split_into_forms(dextables[tail_start:]))
    return [group for group in groups if group[1]]


def _find_regional_learnset_split(
    dextables: list[Tag],
) -> Optional[tuple[int, int, int]]:
    """If the page has a regional *Form Standard Moves* block, return (r, b, a) indices in ``dextables``.

    Serebii interleaves: ... default learnset, regional learnset, **Stats** (default), **Stats - Regional**.
    The old parser kept regional moves in the first form group, wrongfully merging learnsets. We split the
    first group at ``r`` and pull the plain **Stats** row (``b``) into the default form only.
    """
    for r, table in enumerate(dextables):
        if not _is_regional_form_standard_moves_table(table):
            continue
        if r + 2 < len(dextables):
            t_stats = dextables[r + 1]
            t_regional = dextables[r + 2]
            if _is_plain_base_stats_dextable(t_stats) and _stats_variant_form_title(t_regional):
                return (r, r + 1, r + 2)
    return None


def _resplit_forms_for_regional_learnsets(
    dextables: list[Tag],
) -> list[tuple[Optional[str], list[Tag]]]:
    """Split the default form group when Serebii gives a second learnset on the same page."""
    tri = _find_regional_learnset_split(dextables)
    if tri:
        r, b, a = tri
        variant_title = _stats_variant_form_title(dextables[a])
        kanto_tables = dextables[0:r] + [dextables[b]]
        regional_tables = [dextables[r], dextables[a]]
        tail = dextables[a + 1 :]
        groups: list[tuple[Optional[str], list[Tag]]] = [
            (None, kanto_tables),
            (variant_title, regional_tables),
        ]
        groups.extend(_split_into_forms(tail))
        return [group for group in groups if group[1]]

    secondary = _find_secondary_learnset_split(dextables)
    if secondary:
        return _groups_from_learnset_blocks(dextables, secondary)

    return _split_into_forms(dextables)


def _weakness_types_order_from_icon_row(icon_row: Tag) -> list[str]:
    """Type column order from the icon row of a Champions weakness dextable."""
    types_order: list[str] = []
    for c in icon_row.find_all(["td", "th"], recursive=False):
        img = c.find("img")
        if img and img.get("src"):
            m = re.search(r"/type/(?:icon/)?([a-zA-Z]+)\.(?:gif|png)", img["src"])
            if m:
                types_order.append(_normalize_type_slug(m.group(1).lower()))
                continue
        types_order.append("")
    return types_order


def _parse_tauros_weakness_by_form(table: Tag) -> dict[str, dict[str, float]]:
    """Tauros packs four effectiveness rows (Kantonian + three Paldean breeds) in one dextable."""
    rows = table.find_all("tr", recursive=False)
    if len(rows) < 4:
        return {}
    types_order = _weakness_types_order_from_icon_row(rows[1])
    if not any(types_order):
        return {}

    out: dict[str, dict[str, float]] = {}
    current = "kantonian"
    for row in rows[2:]:
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) == 1:
            tx = clean_text(cells[0]).lower()
            if "blaze breed" in tx:
                current = "blaze"
            elif "aqua breed" in tx:
                current = "aqua"
            elif "paldean form" in tx:
                current = "combat"
            continue
        if len(cells) >= 10:
            eff: dict[str, float] = {}
            for type_name, cell in zip(types_order, cells):
                if not type_name:
                    continue
                raw = clean_text(cell).replace("*", "").strip()
                if not raw:
                    continue
                try:
                    eff[type_name] = float(raw)
                except ValueError:
                    continue
            if eff:
                out[current] = eff
    return out


def _resplit_tauros_form_groups(dextables: list[Tag]) -> list[tuple[Optional[str], list[Tag]]]:
    """Split Tauros: Kantonian learnset + Stats, then each Paldean breed learnset sharing one Paldean stats block.

    Serebii stacks *Standard Moves*, *Paldean Form Standard Moves*, *Standard Moves - Blaze Breed*,
    *Standard Moves - Aqua Breed*, plain *Stats*, then *Stats - Paldean Tauros*. The generic
    regional split expects Paldean moves immediately before default Stats, so without this
    pass the parser merges all learnsets into Kantonian and drops Blaze/Aqua.
    """
    std_idx: Optional[int] = None
    pal_idx: Optional[int] = None
    blaze_idx: Optional[int] = None
    aqua_idx: Optional[int] = None
    stats_idx: Optional[int] = None
    pal_stats_idx: Optional[int] = None

    for i, t in enumerate(dextables):
        heads = [clean_text(h) for h in t.find_all("td", class_="fooevo", recursive=True)]
        h0 = (heads[0] or "").strip() if heads else ""
        hl = h0.lower()
        if hl == "standard moves":
            std_idx = i
        elif "paldean form standard moves" in hl:
            pal_idx = i
        elif hl.startswith("standard moves") and "blaze breed" in hl:
            blaze_idx = i
        elif hl.startswith("standard moves") and "aqua breed" in hl:
            aqua_idx = i
        elif _is_plain_base_stats_dextable(t):
            stats_idx = i
        elif hl.startswith("stats -") and "paldean" in hl:
            pal_stats_idx = i

    needed = (std_idx, pal_idx, blaze_idx, aqua_idx, stats_idx, pal_stats_idx)
    if any(v is None for v in needed):
        return _resplit_forms_for_regional_learnsets(dextables)

    if not (std_idx < pal_idx < blaze_idx < aqua_idx < stats_idx < pal_stats_idx):
        return _resplit_forms_for_regional_learnsets(dextables)

    kanto_tables = list(dextables[0:pal_idx]) + [dextables[stats_idx]]
    combat_tables = [dextables[pal_idx], dextables[pal_stats_idx]]
    blaze_tables = [dextables[blaze_idx], dextables[pal_stats_idx]]
    aqua_tables = [dextables[aqua_idx], dextables[pal_stats_idx]]

    return [
        (None, kanto_tables),
        ("Paldean Form Combat Breed", combat_tables),
        ("Paldean Form Blaze Breed", blaze_tables),
        ("Paldean Form Aqua Breed", aqua_tables),
    ]


def _apply_tauros_champions_postprocess(dextables: list[Tag], result: dict[str, Any]) -> None:
    """Fix merged types/abilities/weakness rows after the Tauros-specific dextable split."""
    wtable = None
    for t in dextables:
        if _classify_dextable(t) == "weakness":
            wtable = t
            break
    if wtable:
        wmap = _parse_tauros_weakness_by_form(wtable)
        if wmap.get("kantonian"):
            result["type_effectiveness"] = wmap["kantonian"]
        key_by_form_name = {
            "Paldean Form Combat Breed": "combat",
            "Paldean Form Blaze Breed": "blaze",
            "Paldean Form Aqua Breed": "aqua",
        }
        for entry in result.get("forms") or []:
            kn = key_by_form_name.get(entry.get("name") or "")
            if kn and wmap.get(kn):
                entry["type_effectiveness"] = wmap[kn]

    result["types"] = ["normal"]

    abs_all = result.get("abilities") or []
    if len(abs_all) >= 6:
        result["abilities"] = abs_all[:3]
        type_by_form_name = {
            "Paldean Form Combat Breed": ["fighting"],
            "Paldean Form Blaze Breed": ["fighting", "fire"],
            "Paldean Form Aqua Breed": ["fighting", "water"],
        }
        for entry in result.get("forms") or []:
            entry["abilities"] = abs_all[3:6]
            fn = entry.get("name")
            if fn in type_by_form_name:
                entry["types"] = type_by_form_name[fn]


def _classify_dextable(table: Tag) -> str:
    """Label a dextable by what content it holds."""
    heads = [clean_text(h) for h in table.find_all("td", class_="fooevo", recursive=True)]
    first_head = heads[0] if heads else ""
    head_low = first_head.lower()

    if head_low == "picture":
        return "picture"
    if head_low.startswith("stats"):
        return "stats"
    if head_low.startswith("standard moves") or _is_regional_form_standard_moves_table(table):
        return "moves"
    if head_low == "evolutionary chain":
        return "evolution"
    if head_low == "gender differences":
        return "gender_differences"
    if head_low == "alternate forms":
        return "alternate_forms"

    # Name info block
    rows = table.find_all("tr", recursive=False)
    if rows:
        hdr = [clean_text(c).lower() for c in rows[0].find_all(["td", "th"], recursive=False)]
        if "name" in hdr and any(h in hdr for h in ("no.", "type")):
            return "name"

    # Abilities / Weakness look similar (fooleft td). Use text content.
    text = table.get_text(" ", strip=True).lower()
    if text.startswith("abilities"):
        return "abilities"
    # Base forms use "Weakness". Mega sections use "Damage Taken" for the same chart.
    if text.startswith("weakness") or text.startswith("damage taken"):
        return "weakness"

    # Form caption table (single cell with form name).
    if _is_form_caption(table):
        return "form_caption"

    return "unknown"


def _parse_moves_table(table: Tag) -> list[dict[str, Any]]:
    """Parse the big Standard Moves table for a Pokémon.

    Each move spans two rows: an info row (name/type/cat/power/acc/pp/effect%) then
    a full-width effect row.
    """
    rows = table.find_all("tr", recursive=False)
    if len(rows) < 3:
        return []

    moves: list[dict[str, Any]] = []
    i = 0
    while i < len(rows):
        cells = rows[i].find_all(["td", "th"], recursive=False)
        if len(cells) == 7 and clean_text(cells[0]).lower() != "attack name":
            name = clean_text(cells[0])
            if name:
                anchor = cells[0].find("a")
                href = anchor.get("href") if anchor else None

                type_img = cells[1].find("img")
                move_type = None
                if type_img and type_img.get("src"):
                    m = re.search(r"/type/([a-zA-Z]+)\.gif", type_img["src"])
                    if m:
                        move_type = m.group(1).lower()

                cat_img = cells[2].find("img")
                category = None
                if cat_img and cat_img.get("src"):
                    m = re.search(r"/type/(physical|special|other)\.png", cat_img["src"])
                    if m:
                        raw = m.group(1).lower()
                        category = "status" if raw == "other" else raw

                power = parse_number(clean_text(cells[3]))
                if category == "status":
                    power = None

                acc_text = clean_text(cells[4])
                accuracy: Optional[int] = None
                if acc_text and acc_text != "--":
                    try:
                        acc_val = int(acc_text)
                        accuracy = None if acc_val >= 101 else acc_val
                    except ValueError:
                        accuracy = None

                pp = parse_number(clean_text(cells[5]))
                effect_pct_text = clean_text(cells[6])
                effect_pct: Optional[int] = None
                if effect_pct_text and effect_pct_text not in {"--", "-"}:
                    effect_pct = parse_number(effect_pct_text)

                # Look for effect description on the next row.
                description: Optional[str] = None
                if i + 1 < len(rows):
                    next_cells = rows[i + 1].find_all(["td", "th"], recursive=False)
                    if len(next_cells) == 1:
                        description = clean_text(next_cells[0]) or None

                moves.append(
                    {
                        "slug": slug_from_href(href),
                        "name": name,
                        "type": move_type,
                        "category": category,
                        "power": power,
                        "accuracy": accuracy,
                        "pp": pp,
                        "effect_chance": effect_pct,
                        "description": description,
                        "url": absolute_url(href),
                    }
                )
                i += 2
                continue
        i += 1

    return moves


def _split_into_forms(tables: list[Tag]) -> list[tuple[Optional[str], list[Tag]]]:
    """Split the dextables into (form_title or None, tables) groups.

    The first group covers the base Pokémon (title=None). A new group starts at
    a form-caption table (e.g. Mega) or at a ``Stats - <variant>`` dextable
    (e.g. Galarian Slowking on the same page as the standard form).
    """
    groups: list[tuple[Optional[str], list[Tag]]] = [(None, [])]
    for table in tables:
        form_title = _is_form_caption(table)
        if form_title:
            groups.append((form_title, []))
        elif _classify_dextable(table) == "stats":
            stats_variant = _stats_variant_form_title(table)
            if stats_variant:
                groups.append((stats_variant, []))
        groups[-1][1].append(table)
    # Strip empty groups.
    return [g for g in groups if g[1]]


def _form_from_group(title: Optional[str], tables: list[Tag]) -> dict[str, Any]:
    form: dict[str, Any] = {
        "name": title,
        "types": [],
        "abilities": [],
        "stats": None,
        "type_effectiveness": None,
        "info": {},
    }

    for table in tables:
        kind = _classify_dextable(table)
        if kind == "name":
            info = _parse_name_table(table)
            if not form["name"] and info.get("name"):
                form["name"] = info["name"]
            if info.get("types"):
                form["types"] = info["types"]
            # Merge selected info fields
            for key in ("classification", "height", "weight", "gender_ratio",
                         "other_names", "national_dex", "capture_rate"):
                if info.get(key) is not None:
                    form["info"][key] = info[key]
        elif kind == "abilities":
            form["abilities"] = _parse_abilities_table(table)
        elif kind == "weakness":
            form["type_effectiveness"] = _parse_weakness_table(table)
        elif kind == "stats":
            form["stats"] = _parse_stats_table(table)

    return form


def _learnset_move_slugs_in_order(moves: list[dict[str, Any]]) -> tuple[str, ...]:
    return tuple(m.get("slug") or "" for m in moves)


def _group_last_moves_table(
    title: Optional[str], tables: list[Tag]
) -> tuple[Optional[Tag], list[dict[str, Any]]]:
    """Return the last *Standard Moves* dextable in a form group and its parse (the effective learnset)."""
    move_tables: list[Tag] = [t for t in tables if _classify_dextable(t) == "moves"]
    if not move_tables:
        return None, []
    last = move_tables[-1]
    return last, _parse_moves_table(last)


def _is_mega_form_name(name: Optional[str]) -> bool:
    n = (name or "").lower().strip()
    return n.startswith("mega ")


def _pick_abilities_by_name(
    template: list[dict[str, Any]], names: list[str]
) -> list[dict[str, Any]]:
    picked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name in names:
        for ability in template:
            if ability.get("name") == name and name not in seen:
                picked.append(ability)
                seen.add(name)
                break
    return picked


def _fill_missing_form_types_from_base(result: dict[str, Any]) -> None:
    base_types = result.get("types") or []
    if not base_types:
        return
    for entry in result.get("forms") or []:
        if entry.get("is_mega"):
            continue
        if not entry.get("types"):
            entry["types"] = list(base_types)


# Sentinel for "this ability belongs to the base species", distinct from any form name.
_BASE_FORM_OWNER = object()

_ABILITY_OWNER_GENERIC_TOKENS = {
    "form",
    "forme",
    "forms",
    "abilities",
    "ability",
    "pokemon",
    "the",
    "and",
    "hidden",
}

# Serebii writes "Alola Form" / "Alolan Ninetales", "Galar" / "Galarian", and so on.
_ABILITY_REGION_STEMS = {
    "alola": "alola",
    "alolan": "alola",
    "galar": "galar",
    "galarian": "galar",
    "hisui": "hisui",
    "hisuian": "hisui",
    "paldea": "paldea",
    "paldean": "paldea",
}

_FORM_ABILITY_HEADING = _ABILITY_SECTION_HEADING


def _ability_owner_tokens(label: str) -> tuple[str, ...]:
    tokens: list[str] = []
    for raw in re.findall(r"[a-z0-9]+", label.lower()):
        token = _ABILITY_REGION_STEMS.get(raw, raw)
        if token in _ABILITY_OWNER_GENERIC_TOKENS:
            continue
        tokens.append(token)
    return tuple(tokens)


def _resolve_ability_owner_label(
    label: str,
    species_name: Optional[str],
    alt_forms: list[dict[str, Any]],
) -> Any:
    """Match a page label to the base species or one non-mega form name.

    Returns ``_BASE_FORM_OWNER``, the form's ``name``, or None when the label
    does not pick a single owner. ``Alola Form`` matches ``Alolan Ninetales``
    and an exact species name beats a form that merely contains that name.
    """
    label_tokens = _ability_owner_tokens(label)
    if not label_tokens:
        return None

    candidates: list[tuple[str, str]] = [("base", species_name or "")]
    for form in alt_forms:
        name = form.get("name") or ""
        if name:
            candidates.append((name, name))

    label_set = set(label_tokens)
    scored: list[tuple[int, str]] = []
    for key, name in candidates:
        candidate_tokens = _ability_owner_tokens(name)
        if not candidate_tokens:
            continue
        if label_tokens == candidate_tokens:
            score = 1000
        elif label_set <= set(candidate_tokens):
            score = 100 + len(label_tokens)
        else:
            continue
        scored.append((score, key))

    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    winner = scored[0][1]
    if winner == "base":
        return _BASE_FORM_OWNER
    return winner


def _plain_parenthetical_labels(node: NavigableString) -> list[str]:
    """Parentheticals that are real text, not Serebii's ``<i>`` notes.

    Champions pages put an empty ``<i></i>`` before ``(Stunfisk)``. The form
    label is the text node. Hidden-ability notes such as ``<i>(Male Hidden
    Ability)</i>`` are markup and are ignored.
    """
    parent = node.parent
    if not isinstance(parent, Tag):
        return []
    if parent.name in {"i", "a", "b"} or parent.find_parent("a") or parent.find_parent("i"):
        return []
    labels: list[str] = []
    for raw in re.findall(r"\(([^)]*)\)", str(node)):
        label = " ".join(raw.split())
        if label:
            labels.append(label)
    return labels


def _header_ability_owner_groups(
    header_cell: Tag,
) -> tuple[int, bool, list[tuple[int, int, str]]]:
    """Group ability links closed by a following parenthetical.

    ``Static - Limber - Sand Veil (Stunfisk)`` is one run: the parenthetical
    names the owner of every ability since the previous parenthetical. Returns
    the link count, whether any plain-text parenthetical was present, and the
    ``(start, end, label)`` runs.
    """
    links = header_cell.find_all("a")
    link_ids = {id(link) for link in links}
    index = 0
    run_start = 0
    groups: list[tuple[int, int, str]] = []
    saw_label = False
    for node in header_cell.descendants:
        if isinstance(node, Tag) and id(node) in link_ids:
            index += 1
            continue
        if not isinstance(node, NavigableString):
            continue
        for label in _plain_parenthetical_labels(node):
            saw_label = True
            if index > run_start:
                groups.append((run_start, index, label))
                run_start = index
    return len(links), saw_label, groups


def _description_ability_sections(
    description_cell: Optional[Tag],
    link_count: int,
) -> tuple[bool, dict[int, Optional[str]]]:
    """Map description ability links to a heading label, or '' for the base form.

    A bold heading such as ``Galarian Form Abilities`` starts that form's list.
    Links before the first heading belong to the base form. Returns no signal
    when this cell's links do not line up with the header links.
    """
    if description_cell is None:
        return False, {}
    links = description_cell.find_all("a")
    if len(links) != link_count:
        return False, {}

    link_ids = {id(link) for link in links}
    index = 0
    # '' means base. A string is an unresolved heading label. None is a heading
    # that carried no label.
    current: Optional[str] = ""
    saw_heading = False
    sections: dict[int, Optional[str]] = {}
    for node in description_cell.descendants:
        if isinstance(node, Tag) and node.name == "b" and node.find_parent("a") is None:
            text = " ".join(node.get_text(" ", strip=True).split())
            if _FORM_ABILITY_HEADING.search(text):
                saw_heading = True
                label = re.sub(r"(?i)\s*abilities\s*$", "", text).strip()
                current = label or None
            continue
        if isinstance(node, Tag) and id(node) in link_ids:
            sections[index] = current
            index += 1
    if not saw_heading:
        return False, {}
    return True, sections


def _merge_ability_owner_signals(
    link_count: int,
    *,
    header_present: bool,
    description_present: bool,
    header_owners: dict[int, Any],
    description_owners: dict[int, Any],
) -> Optional[list[Any]]:
    """Combine the two signals. A missing opinion yields to the other signal.

    Disagreement, or an ability with no resolved owner, yields None so the
    caller does not fall back to an even split.
    """
    if not header_present and not description_present:
        return None

    owners: list[Any] = []
    for index in range(link_count):
        header_has = index in header_owners
        description_has = index in description_owners
        header_owner = header_owners.get(index)
        description_owner = description_owners.get(index)
        if header_present and description_present:
            if header_has and description_has:
                if (
                    header_owner is not None
                    and description_owner is not None
                    and header_owner != description_owner
                ):
                    return None
                chosen = header_owner if header_owner is not None else description_owner
            elif header_has:
                chosen = header_owner
            else:
                chosen = description_owner if description_has else None
        elif header_present:
            chosen = header_owner if header_has else None
        else:
            chosen = description_owner if description_has else None
        if chosen is None:
            return None
        owners.append(chosen)
    return owners


def _italic_ability_notes(header_cell: Tag) -> dict[int, str]:
    """Map an ability index to a non-empty ``<i>(Label)</i>`` on that link.

    Empty ``<i></i>`` markers are not notes. ``Prankster <i>(Male Hidden
    Ability)</i>`` annotates Prankster only, not every ability before it.
    """
    links = header_cell.find_all("a")
    link_ids = {id(link) for link in links}
    index = -1
    notes: dict[int, str] = {}
    for node in header_cell.descendants:
        if isinstance(node, Tag) and id(node) in link_ids:
            index += 1
            continue
        if not isinstance(node, Tag) or node.name != "i":
            continue
        text = " ".join(node.get_text(" ", strip=True).split())
        match = re.fullmatch(r"\(([^)]+)\)", text)
        if match and index >= 0:
            notes[index] = " ".join(match.group(1).split())
    return notes


def _resolve_italic_ability_owner(
    label: str,
    species_name: Optional[str],
    alt_forms: list[dict[str, Any]],
) -> Any:
    """Resolve a per-ability italic note.

    ``Female Hidden Ability`` matches a form named Female. ``Male Hidden
    Ability`` is the base species when the page has a female form and no male
    form, which is how Serebii lists Meowstic.
    """
    resolved = _resolve_ability_owner_label(label, species_name, alt_forms)
    if resolved is not None:
        return resolved
    if _ability_owner_tokens(label) != ("male",):
        return None
    has_female = False
    has_male = False
    for form in alt_forms:
        tokens = set(_ability_owner_tokens(form.get("name") or ""))
        if "female" in tokens:
            has_female = True
        if "male" in tokens:
            has_male = True
    if has_female and not has_male:
        return _BASE_FORM_OWNER
    return None


def _owner_lists_from_italic_notes(
    link_count: int,
    notes: dict[int, str],
    species_name: Optional[str],
    alt_forms: list[dict[str, Any]],
) -> Optional[list[list[Any]]]:
    """Abilities with no italic note are shared by every noted owner.

    Returns None when a note does not resolve. The caller still treats the
    notes as a signal and does not invent an even split.
    """
    resolved: dict[int, Any] = {}
    for index, label in notes.items():
        if not 0 <= index < link_count:
            return None
        owner = _resolve_italic_ability_owner(label, species_name, alt_forms)
        if owner is None:
            return None
        resolved[index] = owner

    shared: list[Any] = []
    for owner in resolved.values():
        if owner not in shared:
            shared.append(owner)

    owner_lists: list[list[Any]] = []
    for index in range(link_count):
        if index in resolved:
            owner_lists.append([resolved[index]])
        else:
            owner_lists.append(list(shared))
    return owner_lists


def _ability_owners_from_table(
    table: Tag,
    species_name: Optional[str],
    alt_forms: list[dict[str, Any]],
) -> Optional[tuple[int, Optional[list[list[Any]]]]]:
    """Return ``(link_count, owner_lists)`` when the page marks form ownership.

    Each ability maps to one or more owners. ``owner_lists`` is None when a
    signal is present but does not assign every ability without a conflict.
    Returns None when the page does not name an owner.
    """
    rows = table.find_all("tr", recursive=False)
    if not rows:
        return None
    header_cells = rows[0].find_all(["td", "th"], recursive=False)
    if not header_cells:
        return None

    link_count, saw_header, groups = _header_ability_owner_groups(header_cells[0])
    if link_count == 0:
        return None

    italic_notes = _italic_ability_notes(header_cells[0])
    if italic_notes:
        return link_count, _owner_lists_from_italic_notes(
            link_count, italic_notes, species_name, alt_forms
        )

    header_owners: dict[int, Any] = {}
    for start, end, label in groups:
        resolved = _resolve_ability_owner_label(label, species_name, alt_forms)
        for index in range(start, end):
            header_owners[index] = resolved

    description_cell = None
    if len(rows) >= 2:
        info_cells = rows[1].find_all(["td", "th"], recursive=False)
        if info_cells:
            description_cell = info_cells[0]
    saw_description, raw_sections = _description_ability_sections(
        description_cell, link_count
    )
    description_owners: dict[int, Any] = {}
    for index, raw in raw_sections.items():
        if raw == "":
            description_owners[index] = _BASE_FORM_OWNER
        elif raw is None:
            description_owners[index] = None
        else:
            description_owners[index] = _resolve_ability_owner_label(
                raw, species_name, alt_forms
            )

    if not saw_header and not saw_description:
        return None

    owners = _merge_ability_owner_signals(
        link_count,
        header_present=saw_header,
        description_present=saw_description,
        header_owners=header_owners,
        description_owners=description_owners,
    )
    if owners is None:
        return link_count, None
    return link_count, [[owner] for owner in owners]


def _apply_ability_owners(
    result: dict[str, Any],
    abilities: list[dict[str, Any]],
    alt_forms: list[dict[str, Any]],
    owner_lists: list[list[Any]],
) -> None:
    result["abilities"] = [
        ability
        for ability, owners in zip(abilities, owner_lists)
        if any(owner is _BASE_FORM_OWNER for owner in owners)
    ]
    by_form: dict[str, list[dict[str, Any]]] = {}
    for ability, owners in zip(abilities, owner_lists):
        for owner in owners:
            if isinstance(owner, str):
                by_form.setdefault(owner, []).append(ability)
    for form in alt_forms:
        name = form.get("name") or ""
        if name in by_form:
            form["abilities"] = list(by_form[name])


def _split_default_and_alternate_abilities(
    result: dict[str, Any],
    abilities_table: Optional[Tag] = None,
) -> None:
    """Give each form the abilities the page assigns to it.

    A plain parenthetical after an ability link (``(Stunfisk)``, ``(Galarian
    Form)``) closes that run. Empty ``<i></i>`` markup is ignored. A non-empty
    italic note such as ``<i>(Female Hidden Ability)</i>`` belongs only to the
    ability before it; abilities with no note are shared. A bold description
    heading such as ``Galarian Form Abilities`` starts that form's list, and
    links before the first heading belong to the base form. An unlabeled list
    stays on the species. It is not cut into equal chunks.
    """
    abilities = result.get("abilities") or []
    alt_forms = [entry for entry in result.get("forms") or [] if not entry.get("is_mega")]
    if len(alt_forms) + 1 < 2 or not abilities or abilities_table is None:
        return

    parsed = _ability_owners_from_table(
        abilities_table, result.get("name"), alt_forms
    )
    if parsed is None:
        return
    link_count, owner_lists = parsed
    if owner_lists is not None and link_count == len(abilities):
        _apply_ability_owners(result, abilities, alt_forms, owner_lists)


def _normalize_toxtricity_detail(result: dict[str, Any]) -> None:
    abilities = result.get("abilities") or []
    if len(abilities) != 6:
        return

    result["abilities"] = abilities[:3]
    low_key = next(
        (
            entry
            for entry in result.get("forms") or []
            if "low key" in (entry.get("name") or "").lower()
        ),
        None,
    )
    if low_key is None:
        low_key = {
            "name": "Low Key Form",
            "types": list(result.get("types") or []),
            "abilities": abilities[3:],
            "stats": result.get("stats"),
            "type_effectiveness": result.get("type_effectiveness"),
            "classification": result.get("classification"),
            "height": result.get("height"),
            "weight": result.get("weight"),
            "is_mega": False,
        }
        result.setdefault("forms", []).append(low_key)
    else:
        low_key["abilities"] = _pick_abilities_by_name(
            abilities,
            [a.get("name") or "" for a in abilities[3:]],
        ) or abilities[3:]
        if not low_key.get("types"):
            low_key["types"] = list(result.get("types") or [])


def _normalize_indeedee_detail(result: dict[str, Any]) -> None:
    female = next(
        (
            entry
            for entry in result.get("forms") or []
            if (entry.get("name") or "").lower() in {"female", "indeedee (female)"}
        ),
        None,
    )

    abilities = result.get("abilities") or []
    if len(abilities) != 6 and female and len(female.get("abilities") or []) >= 6:
        abilities = female["abilities"]

    if len(abilities) != 6:
        return

    result["abilities"] = abilities[:3]
    if female is None:
        female = {
            "name": "Indeedee (Female)",
            "types": list(result.get("types") or []),
            "abilities": abilities[3:],
            "stats": None,
            "type_effectiveness": result.get("type_effectiveness"),
            "classification": result.get("classification"),
            "height": result.get("height"),
            "weight": result.get("weight"),
            "is_mega": False,
        }
        result.setdefault("forms", []).append(female)
    else:
        female["name"] = "Indeedee (Female)"
        female["abilities"] = abilities[3:]
        if not female.get("types"):
            female["types"] = list(result.get("types") or [])


def _normalize_squawkabilly_detail(result: dict[str, Any]) -> None:
    template = result.get("abilities") or []
    if len(template) < 6:
        return

    plumage_specs: tuple[tuple[str, list[str]], ...] = (
        ("Green Plumage", ["Intimidate", "Hustle", "Guts"]),
        ("Blue Plumage", ["Intimidate", "Hustle", "Guts"]),
        ("Yellow Plumage", ["Intimidate", "Hustle", "Sheer Force"]),
        ("White Plumage", ["Intimidate", "Hustle", "Sheer Force"]),
    )

    result["abilities"] = _pick_abilities_by_name(template, plumage_specs[0][1])
    form_entries: list[dict[str, Any]] = []
    for display_name, ability_names in plumage_specs[1:]:
        form_entries.append(
            {
                "name": display_name,
                "types": list(result.get("types") or []),
                "abilities": _pick_abilities_by_name(template, ability_names),
                "stats": result.get("stats"),
                "type_effectiveness": result.get("type_effectiveness"),
                "classification": result.get("classification"),
                "height": result.get("height"),
                "weight": result.get("weight"),
                "is_mega": False,
            }
        )
    result["forms"] = form_entries


def _alternate_form_labels(soup: BeautifulSoup) -> list[str]:
    """Bold labels in the first Alternate Forms card (``Greninja Battle Bond``)."""
    for table in soup.find_all("table", class_="dextable"):
        if _classify_dextable(table) != "alternate_forms":
            continue
        inner = table.find("table")
        if inner is None:
            return []
        labels: list[str] = []
        for bold in inner.find_all("b"):
            label = clean_text(bold)
            if label:
                labels.append(label)
        return labels
    return []


def _parse_alternate_form_cards(soup: BeautifulSoup) -> list[dict[str, Any]]:
    """Column cards from an Alternate Forms table: name, sprite file, short note."""
    for table in soup.find_all("table", class_="dextable"):
        if _classify_dextable(table) != "alternate_forms":
            continue
        inner = table.find("table")
        if inner is None:
            return []
        names: list[str] = []
        sprites: list[str] = []
        notes: list[str] = []
        for tr in inner.find_all("tr", recursive=False):
            cells = tr.find_all(["td", "th"], recursive=False)
            if not cells:
                continue
            has_bold = any(cell.find("b") for cell in cells)
            has_img = any(cell.find("img") for cell in cells)
            if has_bold and not has_img:
                names = [clean_text(cell) for cell in cells]
            elif has_img:
                row_sprites: list[str] = []
                for cell in cells:
                    img = cell.find("img")
                    row_sprites.append((img.get("src") or "") if img else "")
                sprites = row_sprites
            else:
                texts = [clean_text(cell) for cell in cells]
                if any(texts):
                    notes = texts
        cards: list[dict[str, Any]] = []
        for index, name in enumerate(names):
            if not name:
                continue
            src = sprites[index] if index < len(sprites) else ""
            filename = src.rsplit("/", 1)[-1] if src else ""
            note = notes[index] if index < len(notes) else None
            cards.append(
                {
                    "name": name,
                    "sprite_file": filename,
                    "form_note": note or None,
                }
            )
        return cards
    return []


def _small_home_sprite(filename: str) -> Optional[str]:
    if not filename or not re.search(r"\d.*\.png$", filename):
        return None
    return f"https://www.serebii.net/pokemonhome/pokemon/small/{filename}"


def _mega_picture_stems(soup: BeautifulSoup) -> list[str]:
    """Sprite stem (``978-md``) from each Mega caption's non-shiny picture."""
    stems: list[str] = []
    for table in soup.find_all("table", class_="dextable"):
        title = _is_form_caption(table)
        if not title or not title.lower().startswith("mega "):
            continue
        for img in table.find_all("img"):
            src = img.get("src") or ""
            if "/shiny/" in src.lower():
                continue
            match = re.search(r"/((?:\d{3,4})(?:-[a-z0-9]+)?)\.png$", src)
            if match:
                stems.append(match.group(1))
                break
    return stems


def _special_form_name(
    soup: BeautifulSoup,
    species_name: Optional[str],
    special_abilities: list[dict[str, Any]],
) -> str:
    ability_names = [ability.get("name") or "" for ability in special_abilities]
    species = (species_name or "").strip().lower()
    labels = _alternate_form_labels(soup)
    for label in labels:
        low = label.lower()
        if low == species:
            continue
        if any(name.lower() in low for name in ability_names if name):
            return label
    for label in labels:
        if label.lower() != species:
            return label
    return next((name for name in ability_names if name), "Special")


def _apply_standard_special_ability_form(
    result: dict[str, Any],
    abilities_table: Optional[Tag],
    soup: BeautifulSoup,
) -> None:
    """Split ``(Standard)`` and ``(Special)`` abilities into the base and a form.

    Greninja's page lists Torrent and Protean for the standard recruit and
    Battle Bond for the special recruit. They share stats and a learnset.
    The special recruit is not a Mega Evolution.
    """
    if abilities_table is None:
        return
    rows = abilities_table.find_all("tr", recursive=False)
    if not rows:
        return
    header_cells = rows[0].find_all(["td", "th"], recursive=False)
    if not header_cells:
        return
    link_count, saw_header, groups = _header_ability_owner_groups(header_cells[0])
    if not saw_header:
        return
    labels = {label.lower() for _, _, label in groups}
    if "standard" not in labels or "special" not in labels:
        return
    abilities = result.get("abilities") or []
    if link_count != len(abilities):
        return

    owner_by_index: dict[int, str] = {}
    for start, end, label in groups:
        for index in range(start, end):
            owner_by_index[index] = label.lower()

    standard: list[dict[str, Any]] = []
    special: list[dict[str, Any]] = []
    for index, ability in enumerate(abilities):
        if owner_by_index.get(index) == "special":
            special.append(ability)
        else:
            standard.append(ability)
    if not standard or not special:
        return

    result["abilities"] = standard
    form_name = _special_form_name(soup, result.get("name"), special)
    forms = result.setdefault("forms", [])
    existing = next(
        (form for form in forms if (form.get("name") or "").lower() == form_name.lower()),
        None,
    )
    if existing is not None:
        existing["abilities"] = special
        existing["is_mega"] = False
        return

    entry = {
        "name": form_name,
        "types": list(result.get("types") or []),
        "abilities": special,
        "stats": copy.deepcopy(result.get("stats")),
        "type_effectiveness": copy.deepcopy(result.get("type_effectiveness")),
        "classification": result.get("classification"),
        "height": result.get("height"),
        "weight": result.get("weight"),
        "is_mega": False,
    }
    dex = result.get("national_dex")
    if isinstance(dex, int):
        # Same artwork as the standard recruit. Serebii does not ship a separate file.
        entry["sprite"] = f"https://www.serebii.net/pokemonhome/pokemon/small/{dex:03d}.png"
    insert_at = next((index for index, form in enumerate(forms) if form.get("is_mega")), len(forms))
    forms.insert(insert_at, entry)


_TATSUGIRI_MEGA_SUFFIX = {
    "m": "Curly Form",
    "md": "Droopy Form",
    "ms": "Stretchy Form",
}


def _normalize_tatsugiri_detail(soup: BeautifulSoup, result: dict[str, Any]) -> None:
    """Give Curly, Droopy, and Stretchy distinct records, including their Megas.

    Serebii prints one species page. The three base forms share stats, abilities,
    and moves. The difference is the sprite and which stat Order Up raises.
    Each Mega has its own sprite (``978-m``, ``978-md``, ``978-ms``) but the
    caption text is the same ``Mega Tatsugiri``.
    """
    cards = _parse_alternate_form_cards(soup)
    curly = next((card for card in cards if card["name"].lower() == "curly form"), None)
    if curly is not None:
        result["form_name"] = curly["name"]
        if curly.get("form_note"):
            result["form_note"] = curly["form_note"]

    forms = result.setdefault("forms", [])
    existing_names = {(form.get("name") or "").lower() for form in forms}
    inserts: list[dict[str, Any]] = []
    for card in cards:
        name = card["name"]
        if name.lower() in {"curly form", "tatsugiri"} or name.lower() in existing_names:
            continue
        if name.lower().startswith("mega "):
            continue
        inserts.append(
            {
                "name": name,
                "types": list(result.get("types") or []),
                "abilities": list(result.get("abilities") or []),
                "stats": copy.deepcopy(result.get("stats")),
                "type_effectiveness": copy.deepcopy(result.get("type_effectiveness")),
                "classification": result.get("classification"),
                "height": result.get("height"),
                "weight": result.get("weight"),
                "is_mega": False,
                "form_note": card.get("form_note"),
                "sprite": _small_home_sprite(card.get("sprite_file") or ""),
            }
        )

    megas = [form for form in forms if form.get("is_mega")]
    stems = _mega_picture_stems(soup)
    if megas and len(megas) == len(stems):
        for form, stem in zip(megas, stems):
            suffix = stem.split("-", 1)[1] if "-" in stem else ""
            label = _TATSUGIRI_MEGA_SUFFIX.get(suffix)
            if label:
                form["name"] = f"Mega Tatsugiri ({label})"
            sprite = _small_home_sprite(f"{stem}.png")
            if sprite:
                form["sprite"] = sprite

    if inserts:
        insert_at = next((index for index, form in enumerate(forms) if form.get("is_mega")), len(forms))
        for offset, entry in enumerate(inserts):
            forms.insert(insert_at + offset, entry)


_TATSUGIRI_LISTING_FORM = {
    "978.png": ("Tatsugiri", "Curly Form", False),
    "978-d.png": ("Tatsugiri", "Droopy Form", False),
    "978-s.png": ("Tatsugiri", "Stretchy Form", False),
    "978-m.png": ("Mega Tatsugiri", "Curly Form", True),
    "978-md.png": ("Mega Tatsugiri", "Droopy Form", True),
    "978-ms.png": ("Mega Tatsugiri", "Stretchy Form", True),
}


def _sync_tatsugiri_listing(listing: list[dict[str, Any]], detail: dict[str, Any]) -> None:
    """Label each Tatsugiri listing row and add the base forms missing from the index.

    The Champions index has one Tatsugiri row (Curly) and three Mega rows.
    Droopy and Stretchy are separate recruits in Regulation M-D. ``name`` stays
    ``Tatsugiri`` so existing lookups keep working. ``form_name`` tells them apart.
    """
    base = next(
        (entry for entry in listing if entry.get("slug") == "tatsugiri" and not entry.get("is_mega")),
        None,
    )
    present: set[str] = set()
    for entry in listing:
        if entry.get("slug") != "tatsugiri":
            continue
        filename = (entry.get("sprite") or "").rsplit("/", 1)[-1]
        present.add(filename)
        info = _TATSUGIRI_LISTING_FORM.get(filename)
        if info:
            entry["form_name"] = info[1]

    if base is None or not base.get("sprite"):
        return
    prefix = base["sprite"].rsplit("/", 1)[0]
    for filename, (name, form_name, is_mega) in _TATSUGIRI_LISTING_FORM.items():
        if filename in present or is_mega:
            continue
        listing.append(
            {
                "national_dex": base.get("national_dex"),
                "name": name,
                "slug": "tatsugiri",
                "page_url": detail.get("page_url") or base.get("page_url"),
                "types": list(detail.get("types") or base.get("types") or []),
                "sprite": f"{prefix}/{filename}",
                "is_mega": False,
                "form_name": form_name,
            }
        )


def scrape_pokemon_details(slug: str, page_url: str) -> Optional[dict[str, Any]]:
    """Scrape a single Pokémon page: base info + every form + full learnset."""
    html = fetch_html(page_url)
    soup = make_soup(html)

    dextables = soup.find_all("table", class_="dextable")
    if not dextables:
        return None

    if slug == "tauros":
        groups = _resplit_tauros_form_groups(dextables)
    else:
        groups = _resplit_forms_for_regional_learnsets(dextables)
    if not groups:
        return None

    forms: list[dict[str, Any]] = []
    group_moves: list[list[dict[str, Any]]] = []
    for title, tables in groups:
        form = _form_from_group(title, tables)
        if form.get("name") or form.get("types") or form.get("stats"):
            forms.append(form)
            _, mlist = _group_last_moves_table(title, tables)
            group_moves.append(mlist)

    if not forms:
        return None

    base = forms[0]
    base_info = base.get("info", {})
    species_moves = group_moves[0] if group_moves else []

    form_entries: list[dict[str, Any]] = []
    for form_data, f_moves in zip(forms[1:], group_moves[1:]):
        entry: dict[str, Any] = {
            "name": form_data.get("name"),
            "types": form_data.get("types"),
            "abilities": form_data.get("abilities"),
            "stats": form_data.get("stats"),
            "type_effectiveness": form_data.get("type_effectiveness"),
            "classification": form_data.get("info", {}).get("classification"),
            "height": form_data.get("info", {}).get("height"),
            "weight": form_data.get("info", {}).get("weight"),
            "is_mega": _is_mega_form_name(form_data.get("name")),
        }
        if f_moves and _learnset_move_slugs_in_order(f_moves) != _learnset_move_slugs_in_order(
            species_moves
        ):
            entry["moves"] = f_moves
        form_entries.append(entry)

    result = {
        "slug": slug,
        "name": base.get("name"),
        "national_dex": base_info.get("national_dex"),
        "types": base.get("types"),
        "abilities": base.get("abilities"),
        "stats": base.get("stats"),
        "type_effectiveness": base.get("type_effectiveness"),
        "classification": base_info.get("classification"),
        "height": base_info.get("height"),
        "weight": base_info.get("weight"),
        "gender_ratio": base_info.get("gender_ratio"),
        "other_names": base_info.get("other_names"),
        "forms": form_entries,
        "moves": species_moves,
        "page_url": page_url,
    }

    apply_champions_shared_base_hp_to_form_entries(
        result.get("stats"),
        form_entries,
        all_form_groups=forms,
    )

    if slug == "tauros":
        _apply_tauros_champions_postprocess(dextables, result)

    if slug == "rotom":
        _normalize_rotom_detail(soup, result)
    else:
        name_table = _find_primary_name_table(groups)
        if name_table is not None:
            multiform_types = _parse_multiform_types_from_name_table(name_table)
            _apply_multiform_types_to_species(result, multiform_types)

    _fill_missing_form_types_from_base(result)

    if slug == "toxtricity":
        _normalize_toxtricity_detail(result)
    elif slug == "indeedee":
        _normalize_indeedee_detail(result)
    elif slug == "squawkabilly":
        _normalize_squawkabilly_detail(result)

    abilities_table: Optional[Tag] = None
    for table in groups[0][1]:
        if _classify_dextable(table) == "abilities":
            abilities_table = table
    _split_default_and_alternate_abilities(result, abilities_table)
    _apply_standard_special_ability_form(result, abilities_table, soup)
    if slug == "tatsugiri":
        _normalize_tatsugiri_detail(soup, result)

    return result


def scrape_pokemon(*, sleep_between: float = 1.5, limit: Optional[int] = None) -> dict[str, Any]:
    """Full Pokémon scrape: fetch the listing, then every Pokémon's detail page.

    Returns a dict with two keys: `pokedex` (detailed per-slug data) and
    `listing` (the raw listing including every mega row from the dex page).
    """
    listing = scrape_pokemon_list()

    # Group listing entries by slug so we only fetch each detail page once.
    seen_slugs: dict[str, dict[str, Any]] = {}
    for entry in listing:
        slug = entry.get("slug")
        if not slug:
            continue
        if slug not in seen_slugs:
            seen_slugs[slug] = entry

    slugs = list(seen_slugs.keys())
    if limit is not None:
        slugs = slugs[:limit]

    pokedex: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for index, slug in enumerate(slugs):
        entry = seen_slugs[slug]
        page_url = entry["page_url"]
        if not page_url:
            continue

        print(f"[pokemon] ({index + 1}/{len(slugs)}) {slug}", flush=True)

        try:
            details = scrape_pokemon_details(slug, page_url)
            if details is None:
                failures.append({"slug": slug, "url": page_url, "reason": "no dextables"})
                continue

            details["sprite"] = entry.get("sprite")
            pokedex.append(details)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[pokemon]   failed: {exc}", flush=True)
            failures.append({"slug": slug, "url": page_url, "reason": str(exc)})

        if index < len(slugs) - 1:
            polite_sleep(sleep_between)

    pokedex.sort(key=lambda p: (p.get("national_dex") or 9999, p.get("slug") or ""))

    for mon in pokedex:
        if mon.get("slug") == "tatsugiri":
            _sync_tatsugiri_listing(listing, mon)
            break

    from .manual_facts import apply_manual_pokemon_facts

    apply_manual_pokemon_facts(pokedex)

    return {
        "pokedex": pokedex,
        "listing": listing,
        "failures": failures,
    }
