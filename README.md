# ww2-military-map-maker

Reusable AI Agent Skill for drawing **publication-grade historical military maps** and **NATO APP-6(E) / MIL-STD-2525E / FM 1-02.2 tactical maps** on **user-specified basemaps** (arbitrary local PNG/JPG/TIFF images, georeferenced historical topographic maps, or modern web tiles) with strict zero-overlap layout enforcement.

## Key Capabilities

- **Strict NATO FM 1-02.2 / APP-6(E) Tactical Curve Engine** (`scripts/nato_map_engine.py` + `scripts/fm1022_tactical_bridge.js`):
  - Powered by `@zaes/tactical-graphics` over a persistent Node.js JSONL bridge with real canvas pixel-resolution scaling (eliminating oversized/aliased scallops and teeth).
  - **Defense lines (`defense`)**: Centripetal Catmull-Rom spline smoothing + official `ForwardLineOfOwnTroops` (FLOT) / `LineOfContact` / `FortifiedLine` + soft defender-side depth shading.
  - **Blocking lines (`block`)**: Official `TacticalBlock` (orthogonal `T` with centered `B` gap) supporting `lock_arrow_idx` — automatically locks orthogonally right in front of the post-routing arrowhead tip without overlap or misalignment.
  - **Containment / Encirclement (`encircle`)**: Official `Contain` arc (inward teeth, pincer tips, `C` badge) for open pockets and `Polygon` `Encirclement` for closed rings.
  - **Obstacle / Barrier lines (`barrier`)**: Smooth `ObstacleLine` continuous triangular sawtooth with high-contrast white halo.
- **Arbitrary Custom Basemap Direct Drawing + UV Visual Grid Workflow**:
  - `TacticalMap.from_image(image_path, ...)` maps any non-georeferenced PNG/JPG/TIFF image 1:1 with `DISTORTION=0.000%` (virtual equatorial Web Mercator plane), preserving native aspect ratio while reusing all NATO tactical graphics and overlap solvers.
  - `scripts/basemap_grid_helper.py` overlays a `0..100` UV coordinate grid so human or multimodal AI cartographers can trace rivers, ridges, roads, and towns accurately before rendering (`m.uv(u, v)`).
- **Golden Two-Column Publication Layout & Zero-Overlap Audit**:
  - Clean map canvas (no giant narration boxes covering terrain) + right-hand chronological pure-text narrative sidebar + synchronized bottom faction/tactical-curve legends.
  - Enforces hard assertions before delivery: `OVERLAP_AUDIT: total=0 (hard=0, label=0, oob=0)` and `DISTORTION < 0.5%`.
- **Historical Vector Insignia Registry & Georeferenced Historical Basemap Support**:
  - Includes `references/icons_registry.json` (57 WWII/Anti-Japanese War authentic vector insignia definitions with strict era rules) and `references/ww2_icons_master_catalog.png`.
  - Includes TPS thin-plate spline historical map loader (`scripts/roc_basemap_loader.py`) and CHGIS historical hydrology/railroad overlay (`scripts/roc_hydro_rail_overlay.py`).

## Quick Setup

```bash
# 1. Python dependencies
pip install -r requirements.txt

# 2. Node.js NATO tactical graphics & milsymbol packages
npm install
```

## Environment Variables (Optional)

All external asset caches are decoupled via environment variables:

| Variable | Purpose | Default |
|---|---|---|
| `WW2_INSIGNIA_DIR` | Rendered WWII vector PNG/SVG directory | `<skill>/assets/historical_insignia` |
| `WW2_ICONS_REG_PATH` | Path to `icons_registry.json` | `<skill>/references/icons_registry.json` |
| `WW2_MILSYMBOL_PKG` | Root directory containing `node_modules/@zaes/tactical-graphics` | `<skill>` |
| `WW2_MILSYMBOL_DIR` | Pre-rendered `milsymbol` PNG cache directory | `<skill>/assets/milsymbol_cache` |
| `WW2_TILE_CACHE` | Web basemap tile cache directory | `<skill>/.cache/map_tiles` |
| `WW2_MAP_DB_PATH` | Optional SQLite `place_garrisons` database | Unset (skipped) |
| `WW2_GEOREF_PATH` | Historical basemap TPS GCP JSON | `./georef.json` |
| `WW2_HYDRO_JSON` | CHGIS hydrology & pre-1945 rail GeoJSON/JSON | `<skill>/assets/hydrology/chgis_hydro_wgs84.json` |

## Minimal Custom-Basemap Example

```bash
# Step 1: Generate 0..100 UV coordinate grid to read terrain points visually
python scripts/basemap_grid_helper.py ./my_map.jpg ./my_map_uv_grid.png
```

```python
import sys
from pathlib import Path
sys.path.insert(0, "./scripts")
from nato_map_engine import TacticalMap

m = TacticalMap.from_image(
    "./my_map.jpg",
    title="Sample Campaign Tactical Map (NATO APP-6E)",
    subtitle="Custom Basemap 1:1 Direct Rendering with FM 1-02.2 Tactical Curves",
    scale_width_km=60,
)
m.add_city(*m.uv(47, 78), "Key Town(10.3-6 Battle)", kind="battle")
m.add_arrow([m.uv(71, 27), m.uv(64, 42), m.uv(57, 57)],
            color="#0B4F8A", kind="main", label="9.30 Main Advance", force=True)
m.add_tactical_line([m.uv(49, 60), m.uv(63, 59)],
                    kind="block", color="#B91C1C", lock_arrow_idx=0, tip_gap_frac=0.015)
m.add_tactical_line([m.uv(30, 22), m.uv(52, 23), m.uv(76, 21)],
                    kind="defense", color="#0B4F8A", side=-1)
m.add_tactical_line([m.uv(47, 78), (0.09, 0.08)],
                    kind="encircle", color="#B91C1C", deg_start=65.0, deg_end=345.0)
m.add_footer_legend("Historical Source", "Notes")
m.save(Path("./output_map.png"))
```

See [SKILL.md](SKILL.md) and [references/MAP_GENERATION_PRINCIPLES.md](references/MAP_GENERATION_PRINCIPLES.md) for the complete Agent Skill specification, era rules, and three-pass pre-render audit workflow.

## License

MIT
