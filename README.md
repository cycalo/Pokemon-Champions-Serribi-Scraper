# Pokémon Champions — Serebii data scraper

Scrapes **Pokémon Champions** data from [Serebii.net](https://www.serebii.net/pokemonchampions/) into [`data/`](./data) and downloads sprites and icons into [`images/`](./images), for use as bundled assets (e.g. in a Flutter app). A [GitHub Action](.github/workflows/scrape.yml) refreshes data **every Monday at 06:00 UTC** (and can be run manually).

## Outputs

| Step | Files | Contents |
| --- | --- | --- |
| `pokemon` | `pokemon.json`, `pokemon_listing.json` | Full dex (types, abilities, stats, matchups, forms, learnsets) plus a flat listing (one row per form). Failures → `pokemon_failures.json`. |
| `moves` | `moves.json` | All moves: type, category, power, accuracy, PP, effect. |
| `items` | `items.json` | Hold items, Mega Stones, Berries, misc. Effects for hold items and berries come from each item’s ItemDex **In-Depth Effect** (list-page text for Mega Stones and misc.). Sprites prefer the ItemDex **Sprites** image when a detail page exists. |
| `abilities` | `abilities.json` | Champions-only abilities and Mega ability mappings. |
| `images` | `images/**`, `images.json` | Local sprites/icons and a manifest; adds `sprite_path` to Pokémon and item JSON when present. |

Sources are the Champions section on Serebii (dex listing, per-species pages, moves/items/abilities pages, and asset URLs referenced from those pages).

**Conventions:** N/A numeric fields (e.g. status move power, never-miss accuracy) are `null`, not `0` or `100`. Most top-level JSON includes `scraped_at` (ISO-8601) and `count` where it helps consumers check freshness. In `pokemon.json`, each `stats` object has:

| Key | Meaning |
| --- | --- |
| **`base`** / **`total`** | Champions combat stats: the **low** end of each range on Serebii’s **Max Stats — Neutral Nature** row. Existing app clients should keep reading these. |
| **`mainline`** (optional) | Mainline BST from Serebii’s **Base Stats** row, same shape `{ "base": { hp, attack, … }, "total": N }`. Added so apps can toggle Champions vs classic base stats without breaking older builds that ignore unknown keys. |

Example (Charizard): Champions `base` stays the in-game values; `mainline` is `{ total: 534, base: { hp: 78, attack: 84, defense: 78, sp_attack: 109, sp_defense: 85, speed: 100 } }`.

Mega Evolution sections on Serebii title the matchup chart **Damage Taken**. Those charts are stored on each Mega in `forms[].type_effectiveness` (18 types). Older data left that field empty.

Some species need an extra label so repeated names stay distinct:

| Key | Where | Meaning |
| --- | --- | --- |
| `form_name` | Species, and repeated `pokemon_listing.json` rows | The default or row-specific form when `name` stays the species name. Tatsugiri's index row is still `Tatsugiri`; `form_name` is `Curly Form`. Droopy and Stretchy are extra listing rows because the index page only shows Curly. |
| `form_note` | Species or a `forms[]` entry | Short note from Serebii's Alternate Forms table, such as `Attack raises` for Curly Tatsugiri when Dondozo uses Order Up. |
| `sprite` | A `forms[]` entry | Remote sprite for a form the index does not name on its own. `sprite_path` is added when that file has been downloaded. |

Greninja's standard abilities stay on the species (`Torrent`, `Protean`). `Greninja Battle Bond` is a non-Mega form with only `Battle Bond`, the same stats, and the same learnset. The three Mega Tatsugiri forms are `Mega Tatsugiri (Curly Form)`, `Mega Tatsugiri (Droopy Form)`, and `Mega Tatsugiri (Stretchy Form)`.

**Images:** Layout under `images/` is `pokemon/`, `types/` (+ `types/icons/`), `move-categories/`, `items/`. Downloads are **idempotent** (existing files skipped); use `--force-images` to re-fetch all. The `images` step needs existing `pokemon_listing.json` and `items.json` (run `pokemon` and `items` first, or a full run).

## Running locally

Python **3.12+** recommended.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r scraper/requirements.txt

python scraper/main.py
```

Useful flags:

| Flag | Purpose |
| --- | --- |
| `--only pokemon moves …` | Subset of: `pokemon`, `moves`, `items`, `abilities`, `images` |
| `--pokemon-limit N` | Only fetch N Pokémon detail pages (quick parser tests) |
| `--pokemon-sleep SEC` | Delay between dex detail requests (default `1.5` s + jitter) |
| `--image-sleep SEC` | Delay between image downloads (default `0.25` s) |
| `--force-images` | Re-download images even if already on disk |

Full runs are slow on a cold tree (many HTTP requests + first-time images); later runs reuse `images/` and are faster.

**Politeness:** Requests use Serebii’s expected User-Agent. Default Pokémon pacing is conservative (~1.5–2 s between detail pages including jitter); lowering delays risks rate limits or blocks. Per-species errors are recorded in `pokemon_failures.json` without stopping the whole run.

## GitHub Actions

[`.github/workflows/scrape.yml`](.github/workflows/scrape.yml): schedule **Monday 06:00 UTC**, `workflow_dispatch`, Python 3.12, `pip install -r scraper/requirements.txt`, `python scraper/main.py`, then commit/push only if `data/` or `images/` changed (`contents: write`).

## Layout

```
├── .github/workflows/scrape.yml
├── scraper/           # main.py, requirements.txt, scrapers/
├── data/              # *.json outputs
├── images/            # downloaded assets
└── README.md
```

For field-level structure, open the JSON under `data/` or read the scrapers under `scraper/scrapers/`.
