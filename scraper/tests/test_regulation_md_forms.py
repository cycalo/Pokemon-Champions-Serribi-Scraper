"""Regulation M-D shapes the Champions dex added on 2 December 2026.

Mega sections label the chart "Damage Taken" rather than "Weakness".
Greninja's Battle Bond recruit is a separate ability set, not a third
standard ability. Tatsugiri has three base forms and three Mega sprites.
"""

from __future__ import annotations

import pytest

from scrapers.images import _resolve_form_sprite_path
from scrapers.pokemon import _sync_tatsugiri_listing, scrape_pokemon_details


def _scrape(monkeypatch: pytest.MonkeyPatch, slug: str, html: str) -> dict:
    monkeypatch.setattr("scrapers.pokemon.fetch_html", lambda url: html)
    result = scrape_pokemon_details(slug, f"https://www.serebii.net/pokedex-champions/{slug}/")
    assert result is not None
    return result


def _move_row() -> str:
    return """
    <tr>
      <td><a href="/attackdex-champions/tackle.shtml">Tackle</a></td>
      <td><img src="/pokedex-bw/type/normal.gif" alt="Normal"></td>
      <td><img src="/pokedex-bw/type/physical.png" alt="Physical"></td>
      <td>40</td><td>100</td><td>35</td><td>--</td>
    </tr>
    <tr><td colspan="7">A physical attack.</td></tr>
    """


def _stats(header: str) -> str:
    return f"""
    <table class="dextable">
      <tr><td class="fooevo" colspan="8"><h2>{header}</h2></td></tr>
      <tr>
        <td></td><td></td>
        <td>HP</td><td>Attack</td><td>Defense</td>
        <td>Sp. Attack</td><td>Sp. Defense</td><td>Speed</td>
      </tr>
      <tr>
        <td>Base Stats - Total: 100</td><td></td>
        <td>10</td><td>10</td><td>10</td><td>10</td><td>10</td><td>50</td>
      </tr>
      <tr>
        <td>Max Stats<br><i>Neutral Nature</i></td><td>Standard</td>
        <td>140 - 160</td><td>80</td><td>80</td><td>80</td><td>80</td><td>90</td>
      </tr>
    </table>
    """


def _chart(title: str, fire: str) -> str:
    return f"""
    <table class="dextable">
      <tr><td class="foo" colspan="2">{title}</td></tr>
      <tr>
        <td class="footype"><img src="/pokedex-sv/type/icon/normal.png" alt="Normal"></td>
        <td class="footype"><img src="/pokedex-sv/type/icon/fire.png" alt="Fire"></td>
      </tr>
      <tr>
        <td>*1</td>
        <td>*{fire}</td>
      </tr>
    </table>
    """


def test_mega_damage_taken_chart_is_type_effectiveness(monkeypatch: pytest.MonkeyPatch):
    html = f"""
    <html><body>
      <table class="dextable">
        <tr><td>Name</td><td>No.</td><td>Type</td></tr>
        <tr>
          <td>Charizard</td><td>#006</td>
          <td><img src="/pokedex-bw/type/fire.gif"><img src="/pokedex-bw/type/flying.gif"></td>
        </tr>
      </table>
      {_chart("Weakness", "2")}
      <table class="dextable"><tr><td class="fooevo" colspan="7">Standard Moves</td></tr>{_move_row()}</table>
      {_stats("Stats")}
      <table class="dextable"><tr><td class="fooevo"><h3>Mega Charizard X</h3></td></tr></table>
      <table class="dextable">
        <tr><td>Name</td><td>No.</td><td>Type</td></tr>
        <tr>
          <td>Mega Charizard X</td><td>#006</td>
          <td><img src="/pokedex-bw/type/fire.gif"><img src="/pokedex-bw/type/dragon.gif"></td>
        </tr>
      </table>
      {_chart("Damage Taken", "0.5")}
      {_stats("Stats -")}
    </body></html>
    """
    result = _scrape(monkeypatch, "charizard", html)
    assert result["type_effectiveness"]["fire"] == 2.0
    mega = next(form for form in result["forms"] if form["name"] == "Mega Charizard X")
    assert mega["type_effectiveness"]["fire"] == 0.5
    assert mega["type_effectiveness"]["normal"] == 1.0


def test_battle_bond_greninja_is_separate_from_standard_abilities(
    monkeypatch: pytest.MonkeyPatch,
):
    html = """
    <html><body>
      <table class="dextable">
        <tr><td>Name</td><td>No.</td><td>Type</td></tr>
        <tr>
          <td>Greninja</td><td>#658</td>
          <td><img src="/pokedex-bw/type/water.gif"><img src="/pokedex-bw/type/dark.gif"></td>
        </tr>
      </table>
      <table class="dextable">
        <tr><td class="fooleft"><b>Abilities</b>:
          <a href="/abilitydex/torrent.shtml"><b>Torrent</b></a> -
          <a href="/abilitydex/protean.shtml"><b>Protean</b></a> (Standard) -
          <a href="/abilitydex/battlebond.shtml"><b>Battle Bond</b></a> (Special)
        </td></tr>
        <tr><td class="fooinfo">
          <a href="/abilitydex/torrent.shtml"><b>Torrent</b></a>: When HP is below 1/3rd, power of Water-type moves is increased by 50%. :<br>
          <a href="/abilitydex/protean.shtml"><b>Protean</b></a>: Before the Pokémon uses a move, it becomes a pure Pokémon of that type. <br><br><b>Special</b><br>
          <a href="/abilitydex/battlebond.shtml"><b>Battle Bond</b></a>: When the user knocks out a target, its Attack, Sp. Attack and Speed stats are boosted by 1 stage once per battle
        </td></tr>
      </table>
      <table class="dextable">
        <tr><td class="fooevo">Alternate Forms</td></tr>
        <tr><td><table>
          <tr><td><b>Greninja</b></td><td><b>Greninja<br>Battle Bond</b></td></tr>
        </table></td></tr>
      </table>
      <table class="dextable"><tr><td class="fooevo" colspan="7">Standard Moves</td></tr>
        """ + _move_row() + """
      </table>
      """ + _stats("Stats") + """
      <table class="dextable"><tr><td class="fooevo"><h3>Mega Greninja</h3></td></tr></table>
      <table class="dextable">
        <tr><td>Name</td><td>No.</td><td>Type</td></tr>
        <tr>
          <td>Mega Greninja</td><td>#658</td>
          <td><img src="/pokedex-bw/type/water.gif"><img src="/pokedex-bw/type/dark.gif"></td>
        </tr>
      </table>
      <table class="dextable">
        <tr><td><b>Abilities</b>: <a href="/abilitydex/protean.shtml"><b>Protean</b></a></td></tr>
        <tr><td><a href="/abilitydex/protean.shtml"><b>Protean</b></a>: Mega ability text.</td></tr>
      </table>
      """ + _stats("Stats -") + """
    </body></html>
    """
    result = _scrape(monkeypatch, "greninja", html)
    base_names = [ability["name"] for ability in result["abilities"]]
    assert base_names == ["Torrent", "Protean"]
    torrent = result["abilities"][0]["description"]
    protean = result["abilities"][1]["description"]
    assert torrent.endswith("50%.")
    assert "Special" not in protean

    bond = next(form for form in result["forms"] if form["name"] == "Greninja Battle Bond")
    assert bond["is_mega"] is False
    assert bond["sprite"].endswith("/658.png")
    assert [ability["name"] for ability in bond["abilities"]] == ["Battle Bond"]
    assert "once per battle" in bond["abilities"][0]["description"]
    assert bond["stats"]["base"]["hp"] == result["stats"]["base"]["hp"]
    assert "moves" not in bond

    mega = next(form for form in result["forms"] if form["name"] == "Mega Greninja")
    assert [ability["name"] for ability in mega["abilities"]] == ["Protean"]


def test_tatsugiri_forms_keep_distinct_names_notes_and_sprites(
    monkeypatch: pytest.MonkeyPatch,
):
    def picture(stem: str) -> str:
        return f"""
        <table class="dextable">
          <tr><td class="fooevo" colspan="2"><h3>Mega Tatsugiri</h3></td></tr>
          <tr><td class="fooevo">Picture</td></tr>
          <tr><td class="fooinfo">
            <img src="/legendsz-a/pokemon/{stem}.png">
            <img src="/Shiny/ZA/{stem}.png">
          </td></tr>
        </table>
        """

    def mega_block(stem: str) -> str:
        return picture(stem) + """
        <table class="dextable">
          <tr><td>Name</td><td>No.</td><td>Type</td></tr>
          <tr>
            <td>Mega Tatsugiri</td><td>#978</td>
            <td><img src="/pokedex-bw/type/dragon.gif"><img src="/pokedex-bw/type/water.gif"></td>
          </tr>
        </table>
        <table class="dextable">
          <tr><td><b>Abilities</b>: <a href="/abilitydex/specialorder.shtml"><b>Special Order</b></a></td></tr>
          <tr><td><a href="/abilitydex/specialorder.shtml"><b>Special Order</b></a>: Sp. Atk rises by 1 stage on entry.</td></tr>
        </table>
        """ + _chart("Damage Taken", "0.25") + _stats("Stats -")

    html = f"""
    <html><body>
      <table class="dextable">
        <tr><td>Name</td><td>No.</td><td>Type</td></tr>
        <tr>
          <td>Tatsugiri</td><td>#978</td>
          <td><img src="/pokedex-bw/type/dragon.gif"><img src="/pokedex-bw/type/water.gif"></td>
        </tr>
      </table>
      <table class="dextable">
        <tr><td><b>Abilities</b>: <a href="/abilitydex/commander.shtml"><b>Commander</b></a></td></tr>
        <tr><td><a href="/abilitydex/commander.shtml"><b>Commander</b></a>: Joins with Dondozo.</td></tr>
      </table>
      {_chart("Weakness", "0.25")}
      <table class="dextable">
        <tr><td class="fooevo">Alternate Forms</td></tr>
        <tr><td><table>
          <tr>
            <td><b>Curly Form</b></td><td><b>Droopy Form</b></td><td><b>Stretchy Form</b></td>
          </tr>
          <tr>
            <td><img alt="Curly Form" src="/pokemonhome/pokemon/978.png"></td>
            <td><img alt="Droopy Form" src="/pokemonhome/pokemon/978-d.png"></td>
            <td><img alt="Stretchy Form" src="/pokemonhome/pokemon/978-s.png"></td>
          </tr>
          <tr>
            <td>Attack raises</td><td>Defense raises</td><td>Speed raises</td>
          </tr>
        </table></td></tr>
      </table>
      <table class="dextable"><tr><td class="fooevo" colspan="7">Standard Moves</td></tr>{_move_row()}</table>
      {_stats("Stats")}
      {mega_block("978-m")}
      {mega_block("978-md")}
      {mega_block("978-ms")}
    </body></html>
    """
    result = _scrape(monkeypatch, "tatsugiri", html)
    assert result["form_name"] == "Curly Form"
    assert result["form_note"] == "Attack raises"
    assert [ability["name"] for ability in result["abilities"]] == ["Commander"]

    droopy = next(form for form in result["forms"] if form["name"] == "Droopy Form")
    stretchy = next(form for form in result["forms"] if form["name"] == "Stretchy Form")
    assert droopy["form_note"] == "Defense raises"
    assert stretchy["form_note"] == "Speed raises"
    assert droopy["sprite"].endswith("/978-d.png")
    assert stretchy["sprite"].endswith("/978-s.png")
    assert droopy["is_mega"] is False
    assert droopy["stats"]["base"]["hp"] == result["stats"]["base"]["hp"]
    assert "moves" not in droopy

    megas = [form["name"] for form in result["forms"] if form["is_mega"]]
    assert megas == [
        "Mega Tatsugiri (Curly Form)",
        "Mega Tatsugiri (Droopy Form)",
        "Mega Tatsugiri (Stretchy Form)",
    ]
    sprites = [form["sprite"] for form in result["forms"] if form["is_mega"]]
    assert [sprite.rsplit("/", 1)[-1] for sprite in sprites] == [
        "978-m.png",
        "978-md.png",
        "978-ms.png",
    ]
    for form in result["forms"]:
        if form["is_mega"]:
            assert form["type_effectiveness"]["fire"] == 0.25
            assert [ability["name"] for ability in form["abilities"]] == ["Special Order"]


def test_tatsugiri_listing_adds_the_base_forms_serebii_index_omits():
    listing = [
        {
            "national_dex": 978,
            "name": "Tatsugiri",
            "slug": "tatsugiri",
            "page_url": "https://www.serebii.net/pokedex-champions/tatsugiri/",
            "types": ["dragon", "water"],
            "sprite": "https://www.serebii.net/pokemonhome/pokemon/small/978.png",
            "is_mega": False,
        },
        {
            "national_dex": 978,
            "name": "Mega Tatsugiri",
            "slug": "tatsugiri",
            "page_url": "https://www.serebii.net/pokedex-champions/tatsugiri/",
            "types": ["dragon", "water"],
            "sprite": "https://www.serebii.net/pokemonhome/pokemon/small/978-m.png",
            "is_mega": True,
        },
        {
            "national_dex": 978,
            "name": "Mega Tatsugiri",
            "slug": "tatsugiri",
            "page_url": "https://www.serebii.net/pokedex-champions/tatsugiri/",
            "types": ["dragon", "water"],
            "sprite": "https://www.serebii.net/pokemonhome/pokemon/small/978-md.png",
            "is_mega": True,
        },
        {
            "national_dex": 978,
            "name": "Mega Tatsugiri",
            "slug": "tatsugiri",
            "page_url": "https://www.serebii.net/pokedex-champions/tatsugiri/",
            "types": ["dragon", "water"],
            "sprite": "https://www.serebii.net/pokemonhome/pokemon/small/978-ms.png",
            "is_mega": True,
        },
    ]
    _sync_tatsugiri_listing(
        listing,
        {
            "slug": "tatsugiri",
            "page_url": "https://www.serebii.net/pokedex-champions/tatsugiri/",
            "types": ["dragon", "water"],
        },
    )
    by_file = {entry["sprite"].rsplit("/", 1)[-1]: entry for entry in listing}
    assert by_file["978.png"]["name"] == "Tatsugiri"
    assert by_file["978.png"]["form_name"] == "Curly Form"
    assert by_file["978-m.png"]["form_name"] == "Curly Form"
    assert by_file["978-md.png"]["form_name"] == "Droopy Form"
    assert by_file["978-ms.png"]["form_name"] == "Stretchy Form"
    assert by_file["978-d.png"]["name"] == "Tatsugiri"
    assert by_file["978-d.png"]["form_name"] == "Droopy Form"
    assert by_file["978-d.png"]["is_mega"] is False
    assert by_file["978-s.png"]["form_name"] == "Stretchy Form"
    assert by_file["978-m.png"]["name"] == "Mega Tatsugiri"


def test_form_sprite_url_wins_when_mega_names_share_one_suffix():
    path, index = _resolve_form_sprite_path(
        {
            "name": "Mega Tatsugiri (Droopy Form)",
            "is_mega": True,
            "sprite": "https://www.serebii.net/pokemonhome/pokemon/small/978-md.png",
        },
        exact_by_name={"mega tatsugiri": "images/pokemon/978-ms.png"},
        suffix_paths={
            "m": "images/pokemon/978-m.png",
            "md": "images/pokemon/978-md.png",
            "ms": "images/pokemon/978-ms.png",
        },
        fallback_paths=["images/pokemon/978-ms.png"],
        fallback_index=0,
        url_to_local={
            "https://www.serebii.net/pokemonhome/pokemon/small/978-md.png": "images/pokemon/978-md.png",
        },
    )
    assert path == "images/pokemon/978-md.png"
    assert index == 0


def test_non_mega_form_does_not_take_the_mega_sprite():
    path, index = _resolve_form_sprite_path(
        {"name": "Greninja Battle Bond", "is_mega": False},
        exact_by_name={"mega greninja": "images/pokemon/658-m.png"},
        suffix_paths={"m": "images/pokemon/658-m.png"},
        fallback_paths=["images/pokemon/658-m.png"],
        fallback_index=0,
        mega_paths={"images/pokemon/658-m.png"},
    )
    assert path is None
    assert index == 0
