---
name: ww2-military-map-maker
description: >-
  Use when drawing publication-grade historical military maps, WWII or Anti-Japanese War campaign maps,
  faction control-zone maps, NATO APP-6D / FM 1-02.2 tactical maps, or overlaying CHGIS historical rivers
  and pre-1945 railroads onto modern or georeferenced ROC 1:50,000 topographic basemaps with authentic
  WWII vector insignia and zero-overlap layout enforcement.
  当用户需要绘制抗战/二战历史军事地图、战役态势图、势力控制范围染色图、北约制式军标图（NATO APP-6D）、
  叠加权威实测历史水系与老铁路、在地图上标注县城分月实控 logo 与确切部队驻地、或批量出图并保证绝对零重叠时触发。
---

# 出版级历史军事双底图与任意指定底图制图技能（WW2 Military Map Maker · v7.5）

本技能封装了经过 125 张现代/民国双底地图实战检验的出版级制图引擎（`scripts/nato_map_engine.py`）、**严苛北约 FM 1-02.2 / APP-6(E) 战术曲线求解器**（FLOT 防御线、箭尖正交锁定 `TacticalBlock·B` 阻击线、`Contain·C` 反包围口袋、跨江 `ObstacleLine` 封锁线）、**任意本地图片底图 1:1 零拉伸直绘入口（`TacticalMap.from_image` + `scripts/basemap_grid_helper.py` 视觉网格闭环）**、57 枚二战/抗战历史真品纯矢量图标库、CHGIS 实测历史水系与 1937–1945 老铁路叠加模块，以及出图前交叉检测门禁。

## 不可妥协的制图红线（动手前必守）

完整版细则见 [references/MAP_GENERATION_PRINCIPLES.md](references/MAP_GENERATION_PRINCIPLES.md)。核心硬红线如下：

1. **黄金双栏纯净制图（解说一律移出地图）**：
   - 地图画布内**绝不堆砌解说词或长方框文字**，仅保留：确切驻地北约兵标 + 精简短番号 + 纯矢量 logo、县城短名 + 当期实控 1 面旗、战斗点两行铭牌（`[1] 地名/战斗名` + `日期`）与 `旗帜 vs. 旗帜`（**注：空袭/轰炸/布雷点绝不用 `vs.`，直接标明轰炸方即可；严禁盟友之间或国旗与自身队徽互 `vs.`！**）、舒展实心主线箭头（大号单位 logo + 简洁日期）。
   - 所有具体战事经过、指挥官、伤亡与势力分区文字说明，按时间严格升序以**纯文字**排布于主图右侧独立栏（绝不遮挡地图一像素）。
2. **像素级零重叠与真地理比例**：
   - 终审硬断言：`OVERLAP_AUDIT: total=0 (hard=0, label=0, oob=0)` 且 `DISTORTION < 0.5%`；地图编号统一用无缺字 `[1]`..`[25]`（杜绝微软雅黑 `⑪`–`⑳` 缺字方块）。
3. **严苛北约 FM 1-02.2 战术曲线（方案 A）+ 视觉网格闭环定点**：
   - `defense`（防御战线）：先以离心 Catmull-Rom 样条光滑拟合，再按真实画布像素分辨率调用 `@zaes/tactical-graphics` 绘标准 `FLOT` 波浪防线（或 `LineOfContact` / `FortifiedLine`）+ 守方纵深侧柔和淡晕；
   - `block`（阻击线）：在箭头分道结束后直接读取真实箭尖坐标与切线（`lock_arrow_idx`），正交绘制标准 T 形 + `'B'` 断口阻击线精准顶住箭尖，杜绝穿模与错位；
   - `encircle`（遏制/反包围圈）：开口口袋绘标准北约 `Contain` 实弧 + 等距向心直齿 + 合拢箭头 + 圆标 `'C'`；全闭合包围传 `Polygon` 调官方 `Encirclement`；
   - `barrier`（封锁障碍线）：真实像素分辨率连续三角锯齿 + 高对比白护晕；
   - **视觉闭环铁律**：凡使用用户指定底图，必须先运行 `scripts/basemap_grid_helper.py` 生成 0..100 UV 定位网格图并 `read_file` 亲眼读图沿河岸/公路/山脊描点，成图后必须再次 `read_file` 目视复查防穿河/防压城/防错位！
   - 默认省略过短拥堵碎箭头（局部战例关键短箭传 `force=True` 显式保留），被省略行动史实自动收入右侧纯文字时间轴栏。
4. **只在确切的部队驻地画北约兵标，绝不臆造浮空兵标**：
   - 仅史料确切记载常驻司令部/城防驻地或显式精确海空作战/坠机点（`target_pt`）才在地图上画北约兵标并以细虚线指回真实驻地；无确切独立驻地之机动分队、连排班小单位统一设为 `sidebar_only=True`，完整番号与指挥官收入右侧纯文字【参战部队与指挥】栏。
5. **100% 历史真品纯矢量图标与精确年代分界（绝不穿越）**：
   - 严禁混入战后现代空/海军徽或手绘假臂章；可用图标清单见 [references/icons_registry.json](references/icons_registry.json) 与总览图 [references/ww2_icons_master_catalog.png](references/ww2_icons_master_catalog.png)。
   - **伪政权分界**：`<=1940.03` 严禁称「和平军」或用汪伪旗，只准用五色旗 `rng_wuse`；`1940.04–1943.01` 用 `rng_pre43`（带黄三角）；`>=1943.02` 用 `rng_post43`（废黄三角）。
   - **新四军 / 八路军**：按年份严配 `patch_n4a_1938` / `1939` / `1940` / `41bw` / `1941` / `cn_1945`、`patch_balu_1939` / `1940` / `patch_18ga`。
   - **联抗**：`1940.10–1943.11` 用 `aff="liankang"`（蓝红双框 + 国军旗 + 火炬臂章）；`1943.12–1944.10.10` 决裂后用 `aff="liankang_post"`（去国军旗仅红框 + 火炬臂章）；`>1944.10` 撤销后不再出现。
   - **空海军与无旗势力**：空军徽标一律居中置兵种 icon **正下方**；FS/BS 无独立徽自动继承上一级 FG/BG/AF；ROCAF 单动仅用 `rocaf_roundel`，CACW 带中美国旗；日陆航 `["ija","jp_roundel"]`、海航 `["ijn","jp_roundel"]`；中国海军用 `["rocn_jack","patch_rocn_ww2"]`；无专属旗帜的中国地方/民间武装（`third`）统一用 `roc_nat` 中华民国国旗。
6. **全视口实存县城全标注 + 势力染色图纯净法则**：
   - 视口内全部历史实存老县城自动补标并挂当期分月实控方 logo。
   - **势力染色图**（`map_id` 以 `map_ctrl_` 开头）：采用民国 1:5万地形图 + CHGIS 水系老铁路复合底板；单政权实心涂色、国共并存蓝红交叉斜线（`dual_nra_ccp`）、日军占领呈现**当年全部日占县城据点 + 实控交通线点线走廊**；**绝不画战斗圆徽与战斗铭牌，所有分区解说词自动移入右侧纯文字专栏**。

---

## 标准 5 步出图工作流

### Step 1：按底图形态选轨（指定任意本地图片 vs 地理坐标/历史配准底图）
- **轨道 A（用户提供任意本地底图 PNG/JPG/TIFF + 战例，最常用）**：
  1. 先运行 `python scripts/basemap_grid_helper.py <底图路径> <临时网格图.png>` 生成带 `0..100` UV 百分比刻度的网格图；
  2. 用 `read_file` 亲眼读取网格图，沿真实河道、桥梁、公路、高地与村镇记录精确的 `(u, v)` 坐标；
  3. 用 `m = TacticalMap.from_image("<底图路径>", title=..., subtitle=..., scale_width_km=...)` 零拉伸创建画布，所有点位/箭头/防线直接传 `m.uv(u, v)`（无需经纬度配准，`DISTORTION=0.000%`）。
- **轨道 B（地理经纬度 / 现代瓦片 / 民国 1:5万配准底图）**：
  - 先收集经地方志/战史/实测地形图核验的城池/战场坐标 JSON，以及精确到 `YYYYMM` 的县城分月实控表（参考 `scripts/subei_county_control.py` 的 `COUNTY_SEATS` 结构）。
  - 严禁跨镇乱拼斜杠地名（两点距离 >4 km 的独立镇圩必须分点标注）。

### Step 2：加载引擎与按需配置环境变量
将本技能 `scripts/` 加入 `sys.path` 即可直接调用，支持通过环境变量无缝对接外部图标库、水系与项目数据库（默认指向技能相对目录 `<skill>/assets/` 与 `<skill>/references/`）：

| 环境变量 | 作用 | 默认回落 |
|---|---|---|
| `WW2_INSIGNIA_DIR` | 二战纯矢量图标 PNG/SVG 目录 | `<skill>/assets/historical_insignia` |
| `WW2_ICONS_REG_PATH` | 图标注册表 JSON | `<skill>/references/icons_registry.json` |
| `WW2_MILSYMBOL_PKG` | Node.js `@zaes/tactical-graphics` 包根目录 | `<skill>`（运行 `npm install` 后生效） |
| `WW2_MILSYMBOL_DIR` | NATO `milsymbol` 缓存目录 | `<skill>/assets/milsymbol_cache` |
| `WW2_TILE_CACHE` | 现代底图瓦片与地理边界缓存 | `<skill>/.cache/map_tiles` |
| `WW2_MAP_DB_PATH` | 项目专属 SQLite `place_garrisons` 库（可选） | 不设则自动跳过，仅走分月实控表 |
| `WW2_GEOREF_PATH` | 历史/民国地形图 TPS 配准 GCP JSON | `./georef.json`（可传给 `RocBasemapLoader(georef_path=...)`） |
| `WW2_HYDRO_JSON` | CHGIS 水系与 NE 老铁路 JSON | `<skill>/assets/hydrology/chgis_hydro_wgs84.json` |

### Step 3：编写单图或批量渲染脚本
完整可运行双例范本见 [scripts/quickstart_demo.py](scripts/quickstart_demo.py)。最小调用骨架：

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path("/path/to/ww2-military-map-maker/scripts")))

from nato_map_engine import TacticalMap, fit_bbox_for_aspect
from roc_hydro_rail_overlay import apply_roc_hydro_rail_overlay  # 民国底图叠水系铁路时调用

lon_min, lon_max, lat_min, lat_max, _ = fit_bbox_for_aspect(119.35, 120.75, 32.02, 32.82)
m = TacticalMap(
    title="图01  1940年6—9月 示例战役态势图（现代底图对照版）",
    subtitle="副标题精要 · 关键节点与日期",
    lon_min=lon_min, lon_max=lon_max, lat_min=lat_min, lat_max=lat_max,
    zoom=10, map_year=1940, map_month=8, map_id="map_demo_01",
)
# 1. 普通县城 / 战斗点 / 自动补标县城
m.add_city(119.9181, 32.4580, "泰州", kind="major", control_flag="nra")
m.add_city(120.1482, 32.5112, "姜堰(9.12攻/9.30让)", kind="battle")
m.add_city(119.4295, 32.7861, "高邮", kind="auto_county", control_flag="ija")
# 2. 舒展实心主攻箭头（过短碎箭将自动转入右侧纯文字纪要栏）
m.add_arrow([(119.65, 32.16), (120.23, 32.25)], color="#B91C1C", kind="main",
            label="7月 主力北渡东进", flag="patch_n4a_1940")
# 3. 确切驻地北约兵标（无确切驻地机动分队传 sidebar_only=True！）
m.add_nato_unit(119.90, 32.64, "nra", "XXXX", "infantry",
                "鲁苏皖游击总部(二李)", "李明扬/李长江驻泰州",
                hq=True, target_pt=(119.9181, 32.4580), sidebar_only=False)
# 4. 严苛北约 FM 1-02.2 战术曲线（防御战线 FLOT + 箭尖锁定阻击线 B + 反包围口袋 Contain C）
m.add_tactical_line([(119.58, 33.81), (119.74, 33.62), (119.86, 33.14)],
                    kind="defense", color="#0B4F8A", side=1, label="水网防御战线")
m.add_tactical_line([(120.26, 32.34), (120.42, 32.30)],
                    kind="block", color="#B91C1C", side=1, lock_arrow_idx=0, tip_gap_frac=0.011)
m.add_tactical_line([(120.258, 32.248), (0.072, 0.056)],
                    kind="encircle", color="#B91C1C", deg_start=76.0, deg_end=354.0)
m.add_footer_legend("史源示例", "注记示例")
m.save(Path("demo_battle.png"))
```

任意本地图片底图最小调用骨架（配合 `basemap_grid_helper.py` 读图）：
```python
m = TacticalMap.from_image("./custom_basemap.jpg",
                           title="示例战例态势图", subtitle="副标题", scale_width_km=40)
m.add_city(*m.uv(52, 64), "守备要镇(10.3-6激战)", kind="battle")
m.add_arrow([m.uv(68, 22), m.uv(60, 42), m.uv(55, 56)], color="#0B4F8A", kind="main",
            label="10.1 主力南下强攻", force=True)
m.add_tactical_line([m.uv(48, 58), m.uv(62, 56)], kind="block", color="#B91C1C",
                    lock_arrow_idx=0, tip_gap_frac=0.012)
m.add_tactical_line([m.uv(28, 35), m.uv(45, 38), m.uv(66, 34)], kind="defense",
                    color="#0B4F8A", side=-1)
m.add_footer_legend("战史出处", "自定义底图比例尺约 40 km 宽")
m.save(Path("custom_basemap_result.png"))
```

### Step 4：出图前三遍独立交叉检测门禁（必须 `0 ERRORS`）
参照 [scripts/triple_cross_audit_template.py](scripts/triple_cross_audit_template.py) 为当前项目运行三遍交叉审计：
- **Pass 1**：史实纪年、联抗/伪军/新四军/八路军/空海军 icon 合法性、建制符 `echelon` 核验；
- **Pass 2**：地名真实性、斜杠跨镇距（>4 km 报错）、坐标范围、病句叠字；
- **Pass 3**：引擎不变量、箭头阵营色与挂旗一致性、县城分月实控无穿越。

### Step 5：渲染与目视验收（防 OOM 铁律）
- 现代底图批量渲染可用 `--workers 2`；**高分辨率民国/历史配准底图批量渲染务必限制 `--workers 1`** 并在单张后 `gc.collect()` 防内存溢出。
- 批量跑完检查日志确认全部 `OVERLAP_AUDIT: total=0`、`DISTORTION < 0.5%` 后，**必须用 `read_file` 亲眼目视抽检代表成图**（核查零缺字、零错旗、零浮空臆造兵标、零拥堵碎箭、河湖铁路清晰），全部确认无误再向用户交付！

---

## 高频二战纯矢量 `icon_id` 速查

| 阵营 / 军种 | 常用 `icon_id` | 适用年代与规范 |
|---|---|---|
| 国军陆军 / 地方保安 | `nra` | 1937–1945 国民革命军陆军旗 |
| 中华民国国旗 / 民间武装 | `roc_nat` | CACW 中方旗；无专属旗帜之民间/道门武装（`third`） |
| 中国空军 ROCAF（单动） | `rocaf_roundel` | 仅用青天白日机徽，不带中美国旗 |
| 中美混合团 CACW | `["roc_nat","us_ww2","patch_cacw"]` | 可细化至 `patch_cacw_1bg` / `3fg` / `5fg` / `3fg_32fs` 等 |
| 中国海军 ROCN | `["rocn_jack","patch_rocn_ww2"]` | 1941 二战双锚真品，严禁现代海军徽 |
| 美军陆航 USAAF | `["us_ww2","patch_14af"]` / `patch_20af` / `patch_5af` | 48 星二战美旗 + 精确航空队/大队/中队真品徽（`patch_308bg`, `patch_63bs`） |
| 新四军 N4A | `patch_n4a_1938` / `1939` / `1940` / `41bw` / `1941` / `cn_1945` | 严格按作战年份选用 |
| 八路军 18GA | `patch_balu_1939` / `patch_balu_1940` / `patch_18ga` | 严格区分八路军与新四军，不混用 |
| 联抗 | `["nra","patch_liankang"]` / `["patch_liankang"]` | 1943.11 前双旗蓝红框；1943.12–1944.10.10 去国军旗单红框 |
| 日军陆 / 海 / 陆航 / 海航 | `ija` / `ijn` / `["ija","jp_roundel"]` / `["ijn","jp_roundel"]` | 陆航配陆军旗、海航配海军旗 + 白边日之丸 |
| 亲日伪军分期 | `rng_wuse` / `rng_pre43` / `rng_post43` | `<=40.03` 五色旗；`40.04–43.01` 黄三角；`>=43.02` 废黄三角 |
