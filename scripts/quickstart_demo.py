# -*- coding: utf-8 -*-
"""
ww2-military-map-maker Skill 独立自检与 10 秒快速范例（脱离任何具体业务项目目录可独立运行！）
生成两张标准示范图并执行硬断言（OVERLAP_AUDIT: total=0 & DISTORTION < 0.5%）：
  1. demo_battle_modern.png  : 黄金双栏战役态势图（确切驻地兵标 + 实心大箭头 + 全县城实控 logo + 右侧纯文字时间轴）
  2. demo_ctrl_roc_hydro.png : 纯净势力染色图（CHGIS 历史水系老铁路 + 单/双政权及日占据点染色 + 零地图内解说框/零战斗标）
"""
import argparse
import sys
from pathlib import Path
from shapely.geometry import Polygon

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from nato_map_engine import TacticalMap, fit_bbox_for_aspect
from roc_hydro_rail_overlay import apply_roc_hydro_rail_overlay


def run_demo(out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---------- 范例 1：黄金双栏战役态势图（现代底图） ----------
    lo0, lo1, la0, la1, _ = fit_bbox_for_aspect(119.35, 120.75, 32.02, 32.82)
    m1 = TacticalMap(
        title="示范图01  1940年6—9月 战役态势图（现代底图对照版）",
        subtitle="展示黄金双栏无解说、确切驻地兵标、实心大箭头、战斗双旗 vs. 与县城分月实控 logo",
        lon_min=lo0, lon_max=lo1, lat_min=la0, lat_max=la1,
        zoom=10, map_year=1940, map_month=8, map_id="map_demo_01",
    )
    m1.add_city(119.9181, 32.4580, "泰州", kind="major", control_flag="nra")
    m1.add_city(120.2320, 32.2540, "黄桥(7月进驻重心)", kind="major", control_flag="patch_n4a_1940")
    m1.add_city(120.1482, 32.5112, "姜堰(9.12攻/9.30让)", kind="battle")
    m1.add_city(120.2810, 32.3560, "营溪/古溪(9.3-5战)", kind="battle")
    m1.add_city(119.4078, 32.3969, "扬州", kind="auto_county", control_flag="ija")
    m1.add_city(120.0165, 32.1685, "泰兴", kind="auto_county", control_flag="ija")
    m1.add_city(120.5698, 32.3735, "如皋", kind="auto_county", control_flag="ija")
    m1.add_arrow([(119.65, 32.16), (119.79, 32.47), (120.2320, 32.2540)],
                 color="#B91C1C", kind="main", label="7月 主力北渡东进黄桥", flag="patch_n4a_1940")
    m1.add_arrow([(120.2320, 32.2540), (120.2810, 32.3560), (120.1482, 32.5112)],
                 color="#B91C1C", kind="support", label="9.3营溪/9.12破姜堰", flag="patch_n4a_1940")
    # 严苛北约 FM 1-02.2 战术曲线回归验证：FLOT 防线 + 箭尖锁定 T 形 B 阻击线 + Contain C 遏制弧
    m1.add_tactical_line([(120.24, 32.54), (120.40, 32.54), (120.56, 32.56)],
                         kind="defense", color="#0B4F8A", side=-1, label="姜堰—海安北翼防线")
    m1.add_tactical_line([(120.10, 32.52), (120.20, 32.52)],
                         kind="block", color="#0B4F8A", lock_arrow_idx=1, tip_gap_frac=0.015)
    m1.add_tactical_line([(120.2320, 32.2540), (0.068, 0.052)],
                         kind="encircle", color="#B91C1C", deg_start=72.0, deg_end=350.0)
    m1.add_nato_unit(119.92, 32.64, "nra", "XXXX", "infantry",
                     "鲁苏皖游击总部(二李)", "李明扬/李长江驻泰州",
                     hq=True, target_pt=(119.9181, 32.4580), sidebar_only=False)
    m1.add_nato_unit(120.14, 32.12, "ccp", "XXX", "infantry",
                     "N4A 苏北指挥部", "陈毅/粟裕驻黄桥",
                     hq=True, flag="patch_n4a_1940", target_pt=(120.2320, 32.2540), sidebar_only=False)
    m1.add_nato_unit(120.50, 32.25, "jp", "II", "infantry",
                     "IJA 15D 67i(泰兴/如皋)", "沿江据点观望",
                     flag="ija", target_pt=(120.0165, 32.1685), sidebar_only=False)
    # 无确切常驻地机动分队 -> sidebar_only=True，不臆造旷野兵标，自动入右侧栏
    m1.add_nato_unit(120.38, 32.52, "nra", "X", "infantry",
                     "江苏省保9B(机动部)", "海安方向外围策应",
                     sidebar_only=True)
    m1.add_footer_legend("ww2-military-map-maker Skill 示范校验", "验证零重叠、零缺字、零浮空臆造兵标")
    p1 = out_dir / "demo_battle_modern.png"
    m1.save(p1)
    tot1 = sum(m1.last_overlap_stats.values())
    assert tot1 == 0 and m1.last_distortion_pct < 0.5, f"Demo1 failed audit: {m1.last_overlap_stats}, dist={m1.last_distortion_pct}"

    # ---------- 范例 2：纯净势力染色图（含 CHGIS 历史水系与老铁路 + 零地图内解说框） ----------
    lo0, lo1, la0, la1, _ = fit_bbox_for_aspect(117.60, 121.10, 32.00, 34.65)
    m2 = TacticalMap(
        title="示范图02  纯净势力控制范围示范图（水系老铁路叠绘版）",
        subtitle="验证势力染色图无地图内解说长框、无战斗杂标、全视口县城实控 logo 与 CHGIS 河湖老铁路叠加",
        lon_min=lo0, lon_max=lo1, lat_min=la0, lat_max=la1,
        zoom=8, map_year=1941, map_month=12, map_id="map_ctrl_demo",
    )
    z_ccp = Polygon([(119.3, 33.2), (120.8, 33.2), (120.8, 34.4), (119.3, 34.4)])
    z_dual = Polygon([(117.8, 33.6), (119.3, 33.6), (119.3, 34.5), (117.8, 34.5)])
    z_jp = Polygon([(118.9, 32.3), (119.6, 32.3), (119.6, 33.8), (118.9, 33.8)])
    m2.add_zone([], aff="ccp", geom=z_ccp, label="中共单一实控示范片区（自动移入右侧纯文字专栏）")
    m2.add_zone([], aff="dual_nra_ccp", geom=z_dual, label="国共双政权交叉斜线示范片区")
    m2.add_zone([], aff="jp", geom=z_jp, label="日伪运河点线与据点示范走廊")
    apply_roc_hydro_rail_overlay(m2, existing_waters=[], zorder_offset=2.2)
    m2.add_city(119.0210, 33.5538, "淮阴", kind="major", control_flag="ija")
    m2.add_city(119.7969, 33.7603, "阜宁", kind="auto_county", control_flag="patch_n4a_41bw")
    m2.add_city(120.1350, 33.3850, "盐城", kind="auto_county", control_flag="ija")
    m2.add_city(119.9181, 32.4580, "泰州", kind="auto_county", control_flag="rng_pre43")
    m2.add_nato_unit(119.7969, 33.92, "ccp", "XXXX", "infantry",
                     "N4A 军部", "1941年底驻盐阜区",
                     hq=True, flag="patch_n4a_41bw", target_pt=(119.7969, 33.7603), sidebar_only=False)
    m2.add_footer_legend("ww2-military-map-maker Skill 势力染色示范", "验证解说移出画布与 CHGIS 水系铁路浮层")
    p2 = out_dir / "demo_ctrl_roc_hydro.png"
    m2.save(p2)
    tot2 = sum(m2.last_overlap_stats.values())
    assert tot2 == 0 and m2.last_distortion_pct < 0.5, f"Demo2 failed audit: {m2.last_overlap_stats}, dist={m2.last_distortion_pct}"

    print(f"[SKILL SELF-TEST PASSED] Both demo maps saved & verified with 0 overlaps: {p1.name}, {p2.name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path.cwd() / "ww2_map_demo_out"))
    args = ap.parse_args()
    run_demo(Path(args.out))
