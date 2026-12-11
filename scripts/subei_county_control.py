# -*- coding: utf-8 -*-
"""
苏北及周边 41 座抗战时期民国实存县城坐标与精确分月实控方权威库 (1937.7—1945.9)
=============================================================================
设计原则：
  1. 严守 1937—1945 抗战时期民国实存老县治（如东海县治在海州城，不穿越 1950 年代后新设县名）；
  2. 涵盖江苏省长江以北全部 32 座老县城 + 紧邻苏北边缘高频入镜的 9 座皖苏/沿江老县城（共 41 座）；
  3. 每一座县城严格按 YYYYMM 精确记录沦陷、拉锯、克复与 1945.8—9 受降接收变迁（100% 源自全书 7 卷与 SQLite 史料库核验）；
  4. 实控方 logo 严格按历史年代映射：
       - nra  : nra（国民革命军陆军旗）
       - ija  : ija（侵华日军旭日旗）
       - rng  : <=1940.03 用 rng_wuse（维新五色旗）；1940.04–1943.01 用 rng_pre43；>=1943.02 用 rng_post43
       - n4a  : 1938->patch_n4a_1938, 1939->patch_n4a_1939, 1940->patch_n4a_1940, >=1941->patch_n4a_1941
       - balu : <=1939->patch_balu_1939, 1940->patch_balu_1940, >=1941->patch_18ga
"""
import math
import re

# 格式：
# {
#   "name": 地图显示简洁县名,
#   "lon": 经度(WGS-84), "lat": 纬度(WGS-84),
#   "aliases": 用于与手工配置地名去重及查找的别名集合,
#   "timeline": [(start_ym, end_ym, faction_code), ...]  # 闭区间 YYYYMM
# }
COUNTY_SEATS = [
    # ==================== 一、徐海片（12 县） ====================
    {
        "name": "徐州",
        "lon": 117.1810, "lat": 34.2665,
        "aliases": {"徐州", "铜山", "徐州机场", "徐州南站"},
        "timeline": [(193707, 193805, "nra"), (193806, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "丰县",
        "lon": 116.5929, "lat": 34.6969,
        "aliases": {"丰县", "丰城"},
        "timeline": [(193707, 193805, "nra"), (193806, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "沛县",
        "lon": 116.9372, "lat": 34.7290,
        "aliases": {"沛县", "沛城"},
        "timeline": [(193707, 193805, "nra"), (193806, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "萧县",
        "lon": 116.9454, "lat": 34.1833,
        "aliases": {"萧县"},
        "timeline": [(193707, 193805, "nra"), (193806, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "砀山",
        "lon": 116.3511, "lat": 34.4262,
        "aliases": {"砀山"},
        "timeline": [(193707, 193805, "nra"), (193806, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "邳县",
        "lon": 118.0068, "lat": 34.3403,
        "aliases": {"邳县", "邳州", "运河站"},
        "timeline": [(193707, 193805, "nra"), (193806, 194508, "ija"), (194509, 194512, "balu")],
    },
    {
        "name": "睢宁",
        "lon": 117.9359, "lat": 33.9152,
        "aliases": {"睢宁"},
        "timeline": [(193707, 193805, "nra"), (193806, 194506, "ija"), (194507, 194512, "n4a")],
    },
    {
        "name": "宿迁",
        "lon": 118.2697, "lat": 33.9645,
        "aliases": {"宿迁"},
        "timeline": [(193707, 193810, "nra"), (193811, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "沭阳",
        "lon": 118.7601, "lat": 34.1298,
        "aliases": {"沭阳"},
        "timeline": [(193707, 193902, "nra"), (193903, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "海州",
        "lon": 119.1600, "lat": 34.5700,
        "aliases": {"海州", "东海", "连云港", "新浦", "海州锦屏山"},
        "timeline": [(193707, 193902, "nra"), (193903, 194508, "ija"), (194509, 194512, "rng")],
    },
    {
        "name": "赣榆",
        "lon": 119.1322, "lat": 34.8232,
        "aliases": {"赣榆", "青口"},
        "timeline": [(193707, 193902, "nra"), (193903, 194504, "ija"), (194505, 194512, "balu")],
    },
    {
        "name": "灌云",
        "lon": 119.2066, "lat": 34.2976,
        "aliases": {"灌云", "大伊山", "板浦"},
        "timeline": [(193707, 193902, "nra"), (193903, 194003, "ija"), (194004, 194508, "rng"), (194509, 194512, "n4a")],
    },

    # ==================== 二、淮扬片（13 县） ====================
    {
        "name": "淮阴",
        "lon": 119.0210, "lat": 33.5538,
        "aliases": {"淮阴", "清江浦", "两淮"},
        "timeline": [(193707, 193902, "nra"), (193903, 194508, "ija"), (194509, 194512, "n4a")],
    },
    {
        "name": "淮安",
        "lon": 119.1393, "lat": 33.5072,
        "aliases": {"淮安"},
        "timeline": [(193707, 193902, "nra"), (193903, 194508, "ija"), (194509, 194512, "n4a")],
    },
    {
        "name": "涟水",
        "lon": 119.2552, "lat": 33.7835,
        "aliases": {"涟水", "涟水北"},
        "timeline": [(193707, 194009, "nra"), (194010, 194101, "balu"), (194102, 194508, "ija"), (194509, 194512, "n4a")],
    },
    {
        "name": "泗阳",
        "lon": 118.6982, "lat": 33.7248,
        "aliases": {"泗阳", "众兴"},
        "timeline": [(193707, 193902, "nra"), (193903, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "宝应",
        "lon": 119.3130, "lat": 33.2350,
        "aliases": {"宝应", "宝应古城"},
        "timeline": [(193707, 193909, "nra"), (193910, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "高邮",
        "lon": 119.4295, "lat": 32.7861,
        "aliases": {"高邮"},
        "timeline": [(193707, 193909, "nra"), (193910, 194512, "ija")],
    },
    {
        "name": "兴化",
        "lon": 119.8476, "lat": 32.9139,
        "aliases": {"兴化"},
        "timeline": [(193707, 194102, "nra"), (194103, 194508, "ija"), (194509, 194512, "n4a")],
    },
    {
        "name": "阜宁",
        "lon": 119.7969, "lat": 33.7603,
        "aliases": {"阜宁"},
        "timeline": [
            (193707, 194009, "nra"),
            (194010, 194012, "balu"),
            (194101, 194106, "n4a"),
            (194107, 194109, "ija"),
            (194110, 194301, "n4a"),
            (194302, 194504, "ija"),
            (194505, 194512, "n4a"),
        ],
    },
    {
        "name": "盐城",
        "lon": 120.1350, "lat": 33.3850,
        "aliases": {"盐城", "盐城老城"},
        "timeline": [
            (193707, 194009, "nra"),
            (194010, 194012, "balu"),
            (194101, 194106, "n4a"),
            (194107, 194412, "ija"),
            (194501, 194512, "rng"),
        ],
    },
    {
        "name": "东台",
        "lon": 120.3154, "lat": 32.8520,
        "aliases": {"东台", "东台老城"},
        "timeline": [
            (193707, 194009, "nra"),
            (194010, 194101, "n4a"),
            (194102, 194508, "ija"),
            (194509, 194512, "n4a"),
        ],
    },
    {
        "name": "扬州",
        "lon": 119.4078, "lat": 32.3969,
        "aliases": {"扬州", "江都", "扬州机场", "扬州蜀冈机场"},
        "timeline": [(193707, 193711, "nra"), (193712, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "仪征",
        "lon": 119.1824, "lat": 32.2720,
        "aliases": {"仪征"},
        "timeline": [(193707, 193711, "nra"), (193712, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "六合",
        "lon": 118.8400, "lat": 32.3400,
        "aliases": {"六合"},
        "timeline": [(193707, 193711, "nra"), (193712, 194507, "ija"), (194508, 194512, "n4a")],
    },

    # ==================== 三、通泰江海片（7 县） ====================
    {
        "name": "泰州",
        "lon": 119.9181, "lat": 32.4580,
        "aliases": {"泰州", "泰县"},
        "timeline": [(193707, 194101, "nra"), (194102, 194508, "rng"), (194509, 194512, "nra")],
    },
    {
        "name": "泰兴",
        "lon": 120.0165, "lat": 32.1685,
        "aliases": {"泰兴"},
        "timeline": [(193707, 193912, "nra"), (194001, 194508, "ija"), (194509, 194512, "n4a")],
    },
    {
        "name": "靖江",
        "lon": 120.2750, "lat": 32.0180,
        "aliases": {"靖江"},
        "timeline": [(193707, 193712, "nra"), (193801, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "如皋",
        "lon": 120.5698, "lat": 32.3735,
        "aliases": {"如皋"},
        "timeline": [(193707, 193802, "nra"), (193803, 194508, "ija"), (194509, 194512, "n4a")],
    },
    {
        "name": "南通",
        "lon": 120.8530, "lat": 32.0127,
        "aliases": {"南通", "通州"},
        "timeline": [(193707, 193802, "nra"), (193803, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "海门",
        "lon": 121.1766, "lat": 31.8935,
        "aliases": {"海门"},
        "timeline": [
            (193707, 193802, "nra"),
            (193803, 193809, "ija"),
            (193810, 193812, "nra"),
            (193901, 194508, "ija"),
            (194509, 194512, "n4a"),
        ],
    },
    {
        "name": "启东",
        "lon": 121.6597, "lat": 31.8102,
        "aliases": {"启东", "汇龙"},
        "timeline": [
            (193707, 193802, "nra"),
            (193803, 193803, "ija"),
            (193804, 193912, "nra"),
            (194001, 194508, "ija"),
            (194509, 194512, "n4a"),
        ],
    },

    # ==================== 四、紧邻苏北边缘入镜老县城（9 县） ====================
    {
        "name": "天长",
        "lon": 119.0112, "lat": 32.6815,
        "aliases": {"天长"},
        "timeline": [(193707, 193801, "nra"), (193802, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "盱眙",
        "lon": 118.4938, "lat": 33.0044,
        "aliases": {"盱眙"},
        "timeline": [(193707, 193805, "nra"), (193806, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "泗县",
        "lon": 117.8608, "lat": 33.5511,
        "aliases": {"泗县"},
        "timeline": [(193707, 193805, "nra"), (193806, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "灵璧",
        "lon": 117.5530, "lat": 33.5429,
        "aliases": {"灵璧"},
        "timeline": [(193707, 193805, "nra"), (193806, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "宿县",
        "lon": 116.9833, "lat": 33.6339,
        "aliases": {"宿县", "宿州"},
        "timeline": [(193707, 193804, "nra"), (193805, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "来安",
        "lon": 118.4333, "lat": 32.4502,
        "aliases": {"来安"},
        "timeline": [(193707, 193711, "nra"), (193712, 194507, "ija"), (194508, 194512, "n4a")],
    },
    {
        "name": "镇江",
        "lon": 119.4500, "lat": 32.2000,
        "aliases": {"镇江"},
        "timeline": [(193707, 193711, "nra"), (193712, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "江阴",
        "lon": 120.2650, "lat": 31.9110,
        "aliases": {"江阴"},
        "timeline": [(193707, 193711, "nra"), (193712, 194508, "ija"), (194509, 194512, "nra")],
    },
    {
        "name": "南京",
        "lon": 118.7861, "lat": 32.0440,
        "aliases": {"南京"},
        "timeline": [(193707, 193711, "nra"), (193712, 194508, "ija"), (194509, 194512, "nra")],
    },
]

_ALIAS_TO_COUNTY = {}
for _c in COUNTY_SEATS:
    for _al in _c["aliases"]:
        _ALIAS_TO_COUNTY[_al] = _c

# 精确到 (year, month) 的全部 65 张图主作战时间断面特例表（确保同一年上下半年县城易手绝不出错！）
_MAP_YM_OVERRIDES = {
    "map_01_1937_1938_jiangbei_first": (1938, 4),
    "map_02_1938_xuzhou_suining_suqian": (1938, 8),
    "map_03_1939_huaiyin_baoying": (1939, 3),
    "map_04_1939_lianshui_huaian": (1939, 7),
    "map_05_1939_canal_yancheng": (1939, 10),
    "map_05b_1939_1940_multifaction_clashes": (1940, 6),
    "map_06_1940_firsthalf_multifaction": (1940, 5),
    "map_07_1940_guocun_jiangyan": (1940, 8),
    "map_08_1940_huangqiao_baizju": (1940, 10),
    "map_09_1940_caodian_shibao": (1940, 12),
    "map_10_1941_taoli_xinghua_huduo": (1941, 2),
    "map_10b_1941_guowei_daomen_jiaofei": (1941, 6),
    "map_11_1941_shitang_jinwuzhuang": (1941, 4),
    "map_12_1941_yanfu_first_antisweep": (1941, 8),
    "map_13_1941_chengdaokou_sancang": (1941, 11),
    "map_14_1942_isolated_island_xiejiadu": (1942, 7),
    "map_14b_1942_1943_liankang_weineihong": (1942, 10),
    "map_15_1943_huaidong_33days": (1943, 3),
    "map_16_1943_liulaozhuang_batan": (1943, 3),
    "map_17_1943_shanzitou_fuyang": (1943, 4),
    "map_18_1943_suzhong_antiqingxiang": (1943, 7),
    "map_19_1943_huaihai_xujitai": (1943, 8),
    "map_20_1944_cheqiao_micro": (1944, 3),
    "map_21_1944_gaogou_chenjiagang_hede": (1944, 6),
    "map_22_1944_qizaohe_lingongdu_dasitao": (1944, 10),
    "map_22b_1944_1945_multifaction_endgame": (1945, 5),
    "map_23_1945_yeyu_funing": (1945, 4),
    "map_24_1945_sanduo_qiligou": (1945, 7),
    "map_25_1945_lianghuai_guanhe": (1945, 9),
    "map_26_1945_victory_endgame": (1945, 9),
    "map_ctrl_01_1938_control_zones": (1938, 12),
    "map_ctrl_02_1939_control_zones": (1939, 12),
    "map_ctrl_03_1940_control_zones": (1940, 12),
    "map_ctrl_04_1941_control_zones": (1941, 12),
    "map_ctrl_05_1943spring_control_zones": (1943, 4),
    "map_ctrl_06_1944_control_zones": (1944, 12),
    "map_ctrl_07_1945sep_control_zones": (1945, 9),
    "map_air_01_1937_1941": (1940, 6),
    "map_air_02_1942_1945": (1944, 8),
}


def infer_map_year_month(cfg: dict) -> tuple:
    """从地图配置精确解析主作战 (year, month)。"""
    cid = str(cfg.get("id", ""))
    if cid in _MAP_YM_OVERRIDES:
        return _MAP_YM_OVERRIDES[cid]
    # 解析 map_mXX_YYYY_MM_MM_...
    m = re.search(r"(193[789]|194[0-5])_(\d{2})(?:_(\d{2}))?", cid)
    if m:
        yr = int(m.group(1))
        m1 = int(m.group(2))
        m2 = int(m.group(3)) if m.group(3) else m1
        return (yr, (m1 + m2) // 2)
    title = str(cfg.get("title", ""))
    m_t = re.search(r"(193[789]|194[0-5])年(\d{1,2})(?:[—–\-](\d{1,2}))?月", title)
    if m_t:
        yr = int(m_t.group(1))
        m1 = int(m_t.group(2))
        m2 = int(m_t.group(3)) if m_t.group(3) else m1
        return (yr, (m1 + m2) // 2)
    yrs = [int(y) for y in re.findall(r"(193[789]|194[0-5])", cid + " " + title)]
    if yrs:
        return (yrs[-1], 6)
    return (1941, 6)


def faction_to_flag_id(faction: str, year: int, month: int = 6,
                       present_ccp_flags=None, present_rng_flags=None) -> str:
    """按精确年月将实控阵营码映射为 100% 符合历史年代的纯矢量 logo ID。"""
    ym = int(year) * 100 + int(month or 6)
    ccp_list = list(present_ccp_flags or [])
    if faction == "nra":
        return "nra"
    if faction == "ija":
        return "ija"
    if faction == "rng":
        if ym <= 194003:
            return "rng_wuse"
        if ym <= 194301:
            return "rng_pre43"
        return "rng_post43"
    if faction == "balu":
        for cf in ccp_list:
            if any(k in cf for k in ("balu", "18ga", "shanzong")):
                return cf
        if year <= 1939:
            return "patch_balu_1939"
        if year == 1940:
            return "patch_balu_1940"
        return "patch_18ga"
    if faction == "n4a":
        for cf in ccp_list:
            if "n4a" in cf:
                return cf
        if year <= 1938:
            return "patch_n4a_1938"
        if year == 1939:
            return "patch_n4a_1939"
        if year == 1940:
            return "patch_n4a_1940"
        return "patch_n4a_1941"
    return ""


def lookup_county_control(label: str, year: int, month: int = 6,
                          present_ccp_flags=None, present_rng_flags=None):
    """
    若地名命中 41 座民国实存县城之一，按精确 YYYYMM 返回 (flag_id, faction_code)；
    否则返回 ("", "") 供调用方回落 SQLite place_garrisons。
    """
    if not label or not year:
        return "", ""
    base = re.split(r"[（(\n]", str(label))[0].strip()
    tokens = [t.strip() for t in re.split(r"[/、·—\-\s]+", base) if t.strip()]
    matched = None
    for tok in tokens:
        if tok in _ALIAS_TO_COUNTY:
            matched = _ALIAS_TO_COUNTY[tok]
            break
        st = tok.rstrip("县城市镇")
        if st in _ALIAS_TO_COUNTY:
            matched = _ALIAS_TO_COUNTY[st]
            break
    if matched is None:
        return "", ""
    ym = int(year) * 100 + int(month or 6)
    fac = ""
    for (s_ym, e_ym, f_code) in matched["timeline"]:
        if s_ym <= ym <= e_ym:
            fac = f_code
            break
    if not fac and matched["timeline"]:
        fac = matched["timeline"][-1][2] if ym > matched["timeline"][-1][1] else matched["timeline"][0][2]
    fl = faction_to_flag_id(fac, year, month, present_ccp_flags, present_rng_flags)
    return fl, fac


def get_missing_viewport_counties(lon_min: float, lon_max: float, lat_min: float, lat_max: float,
                                  existing_cities: list, year: int, month: int = 6,
                                  present_ccp_flags=None, present_rng_flags=None) -> list:
    """
    返回当前地图视口安全内框中所有尚未在 existing_cities 里标注的民国老县城清单：
    每项为 {"name", "lon", "lat", "flag", "faction"}。
    """
    span_lon = lon_max - lon_min
    span_lat = lat_max - lat_min
    # 留足四边安全内边距，绝不把县城切在边框锯齿上
    x0 = lon_min + span_lon * 0.032
    x1 = lon_max - span_lon * 0.032
    y0 = lat_min + span_lat * 0.038
    y1 = lat_max - span_lat * 0.038

    # 收集已有地名（含别名）与坐标做双重去重
    existing_names = set()
    existing_pts = []
    for ct in (existing_cities or []):
        pt = ct.get("pt")
        if pt is not None:
            existing_pts.append((float(pt[0]), float(pt[1])))
        lbl = str(ct.get("label", ""))
        base = re.split(r"[（(\n]", lbl)[0].strip()
        for tok in re.split(r"[/、·—\-\s]+", base):
            t = tok.strip()
            if not t:
                continue
            existing_names.add(t)
            st = t.rstrip("县城市镇")
            if st:
                existing_names.add(st)

    # 空间去重阈值随图幅跨度温和缩放（微距图不误杀，全苏北大图避免极近点打架）
    dup_deg = min(0.065, max(0.032, span_lon * 0.018))
    out = []
    for c in COUNTY_SEATS:
        lo, la = c["lon"], c["lat"]
        if not (x0 <= lo <= x1 and y0 <= la <= y1):
            continue
        # 避开左下角比例尺禁区（西 26% × 南 11%）与右上角指北针禁区（东 11% × 北 16%）
        if lo < (lon_min + span_lon * 0.24) and la < (lat_min + span_lat * 0.11):
            continue
        if lo > (lon_max - span_lon * 0.11) and la > (lat_max - span_lat * 0.16):
            continue
        # 1) 别名去重
        if c["aliases"] & existing_names:
            continue
        # 2) 空间近距去重（避免与现有城池/战斗点叠在同一像素点）
        if any(math.hypot(lo - ex, la - ey) < dup_deg for (ex, ey) in existing_pts):
            continue
        fl, fac = lookup_county_control(c["name"], year, month, present_ccp_flags, present_rng_flags)
        if not fl:
            continue
        out.append({
            "name": c["name"],
            "lon": lo,
            "lat": la,
            "flag": fl,
            "faction": fac,
        })
    return out


# =====================================================================
# 部队确切历史驻地核验引擎（「只在确切的部队驻地才有北约兵标，不然绝不臆造！」）
# =====================================================================
def resolve_verified_unit_garrison(unit: dict, map_id: str, year: int, month: int,
                                   lon_min: float, lon_max: float, lat_min: float, lat_max: float,
                                   coords: dict):
    """
    严格按史料核验部队是否在本图视口内拥有「确切的历史驻地/司令部/精确作战目标点」：
      - 若有确切驻地或显式 target_pt（空海军精确作战/坠机点），返回 (g_lon, g_lat) 作为真实锚点；
      - 若无确切驻地记载（如野外遭遇战临时机动分队、小排小连、无固定驻地武装），返回 None，
        引擎将绝不在旷野上臆造浮空兵标，而将其完整番号与指挥官收录至右侧纯文字【参战部队与指挥】栏！
    """
    # 1) 显式指定了精确作战/坠机/沉舰 target_pt 的海空军单位：直接放行并锚定该精确点
    if unit.get("target_pt") is not None:
        tp = unit["target_pt"]
        return (float(tp[0]), float(tp[1]))

    lbl = str(unit.get("label", ""))
    sub = str(unit.get("sub", ""))
    txt = lbl + " " + sub
    ym = int(year) * 100 + int(month or 6)
    ech = str(unit.get("echelon", ""))

    # 连/排/班级微战术分队及临时分遣队无独立常驻司令部驻地，绝不在旷野臆造兵标
    if ech in ("I", "•••", "...") or any(k in lbl for k in ("Co", "Pl", "排", "班", "小队", "分遣队")):
        return None

    def _pt_of(name: str):
        if name in _ALIAS_TO_COUNTY:
            c = _ALIAS_TO_COUNTY[name]
            return (c["lon"], c["lat"])
        if name in coords:
            v = coords[name]
            return (float(v["lon"]), float(v["lat"]))
        return None

    def _in_view(pt):
        if pt is None:
            return False
        lo, la = pt
        return (lon_min <= lo <= lon_max) and (lat_min <= la <= lat_max)

    def _pick_first_in_view(names):
        for n in names:
            p = _pt_of(n)
            if _in_view(p):
                return p
        return None

    aff = str(unit.get("aff", ""))

    # 2) 经全书七卷核验的苏北核心指挥机关 / 主力师旅团 / 常驻警备部队确切历史驻地表（全部受 aff 阵营硬护栏保护，绝不跨阵营撞番号！）
    # (a) 鲁苏皖边区游击总指挥部（二李） / 长江下游挺进军（李明扬/陈泰运）：必须先于 89A 判断，防副标提及“89A西撤”误锚曹甸！
    if aff == "nra" and any(k in lbl for k in ("鲁苏皖", "二李", "李明扬", "长江下游挺进军", "陈泰运")):
        if ym <= 194101:
            p = _pick_first_in_view(["泰州"])
        else:
            p = _pick_first_in_view(["唐家甸", "泰州", "溱潼"])
        if p:
            return p

    # (b) 国民政府江苏省府 / NRA 89A 军部 / 鲁苏战区副总司令部（仅军部/主力师级或明确 hq=True；单个团级分队如 698R 不误锚曹甸！）
    is_single_reg = bool(re.search(r"(193R|194R|197R|198R|351B|697R|698R|701R|702R|6Bs)$", lbl)) and not unit.get("hq")
    if aff == "nra" and (not is_single_reg) and any(k in lbl for k in ("NRA89A", "89A", "韩德勤", "省府")):
        if ym <= 193902:
            p = _pick_first_in_view(["淮阴", "兴化"])
        elif ym <= 194010:
            p = _pick_first_in_view(["兴化", "海安", "东台"])
        elif ym <= 194302:
            p = _pick_first_in_view(["曹甸", "车桥", "兴化"])
        else:
            p = _pick_first_in_view(["阜阳", "曹甸"])
        if p:
            return p

    # (c) 联抗部队（黄逸峰）：1940.10—1944.10 确切驻曲塘
    if aff in ("liankang", "liankang_post") or "联抗" in lbl:
        p = _pick_first_in_view(["曲塘", "海安"])
        if p:
            return p

    # (d) 中共华中局 / 新四军军部 / 苏北指挥部 / 18GA 5纵 / N4A 1D / 3D / 挺进纵队
    if aff == "ccp":
        if any(k in txt for k in ("华中局", "华中总指", "N4A军部", "新四军军部", "重建军部")):
            if ym <= 194107:
                p = _pick_first_in_view(["盐城", "阜宁"])
            elif ym <= 194508:
                p = _pick_first_in_view(["阜宁", "淮阴"])
            else:
                p = _pick_first_in_view(["淮阴"])
            if p:
                return p
        if "苏北指挥部" in txt or "苏北指" in txt:
            p = _pick_first_in_view(["黄桥", "盐城", "海安"])
            if p:
                return p
        if "半塔集" in txt and any(k in txt for k in ("5支", "罗炳辉", "江北", "挺进纵队")):
            p = _pick_first_in_view(["半塔集"])
            if p:
                return p
        if "挺进纵队" in lbl or ("挺纵" in lbl and "郭村" in txt):
            p = _pick_first_in_view(["郭村", "半塔集"])
            if p:
                return p
        if any(k in lbl for k in ("18GA 5纵", "5纵")) and any(k in txt for k in ("黄克诚", "盐城", "阜宁", "曹甸")):
            p = _pick_first_in_view(["盐城", "阜宁"])
            if p:
                return p
        if any(k in lbl for k in ("N4A3D", "新四军3师", "N4A 3D")) and unit.get("hq"):
            p = _pick_first_in_view(["阜宁", "淮阴"])
            if p:
                return p
        if any(k in lbl for k in ("N4A1D", "N4A 苏中")) and unit.get("hq"):
            p = _pick_first_in_view(["东台", "海安", "黄桥", "如皋"])
            if p:
                return p

    # (e) 郝鹏举（淮海省 / 1945.8 改新6路军）：确切总部徐州
    if "郝鹏举" in txt or "新6路军" in txt:
        p = _pick_first_in_view(["徐州"])
        if p:
            return p

    # (f) 和平军各大常驻总部/城防部队（严格限 aff == "rng"）
    if aff in ("rng", "rng_wuse", "wuse", "weixin"):
        if "孙良诚" in txt or ("李长江" in txt and ym >= 194102) or "和平军1AG" in txt or "和平军2方面军" in lbl:
            if "赵云祥" in txt or "4A" in txt:
                p = _pick_first_in_view(["盐城"])
            elif "5A" in txt or "王清瀚" in txt or "孙建言" in txt:
                p = _pick_first_in_view(["阜宁"])
            else:
                p = _pick_first_in_view(["泰州"])
            if p:
                return p
        if "赵云祥" in txt:
            p = _pick_first_in_view(["盐城"])
            if p:
                return p
        if "潘干臣" in txt or "28D" in lbl:
            p = _pick_first_in_view(["淮阴"])
            if p:
                return p
        if "吴漱泉" in txt:
            p = _pick_first_in_view(["淮安"])
            if p:
                return p
        if "徐继泰" in txt:
            p = _pick_first_in_view(["响水口", "大伊山", "海州"])
            if p:
                return p
        if "杨仲华" in txt:
            p = _pick_first_in_view(["东台"])
            if p:
                return p
        if "陈家港" in txt and "盐警" in txt:
            p = _pick_first_in_view(["陈家港"])
            if p:
                return p
        if "射阳守备" in txt or "顾景班" in txt:
            p = _pick_first_in_view(["合德"])
            if p:
                return p

    # (g) 日军确切常驻警备大队/联队/师团总部（严格限 aff == "jp"）
    if aff == "jp":
        if "90MBs" in txt:
            p = _pick_first_in_view(["高邮"])
            if p:
                return p
        if "60ibs" in txt:
            if "车桥" in txt:
                p = _pick_first_in_view(["车桥"])
            elif "宝应" in txt or "杉原" in txt:
                p = _pick_first_in_view(["宝应"])
            else:
                p = _pick_first_in_view(["淮阴", "淮安", "宝应"])
            if p:
                return p
        if "57ibs" in txt:
            p = _pick_first_in_view(["宿迁", "海州"])
            if p:
                return p
        if "67i" in txt and any(k in txt for k in ("泰兴", "如皋", "据点")):
            p = _pick_first_in_view(["泰兴", "如皋"])
            if p:
                return p
        if "21i" in txt and "涟水" in txt:
            p = _pick_first_in_view(["涟水"])
            if p:
                return p
        if "安东卫守备队" in txt or "中田俊郎" in txt:
            p = _pick_first_in_view(["海头_赣榆", "安东卫"])
            if p:
                return p

    # 3) 通用严谨驻地判定：仅当文本明确写有“总部/驻/固守/据守/守备/警备/城防/驻防/迁驻”且指明本图视口内某确切城镇，
    #    并且不含单纯行军/过境/突击动词时，才锚定该确切城镇；其余一律返回 None（绝不臆造旷野兵标！）
    strong_gar_kw = ("总部", "驻", "固守", "据守", "守备", "警备", "城防", "驻防", "迁驻", "入驻", "大本营", "军部", "省府")
    if any(k in txt for k in strong_gar_kw):
        # 按长度降序匹配真实城镇（优先 41 座县城，再查 coords）
        for c in sorted(COUNTY_SEATS, key=lambda x: len(x["name"]), reverse=True):
            if any(al in txt for al in c["aliases"]):
                p = (c["lon"], c["lat"])
                if _in_view(p):
                    return p
        for vk in sorted(coords.keys(), key=len, reverse=True):
            base = vk.split("_")[0]
            if len(base) >= 2 and base in txt:
                p = (float(coords[vk]["lon"]), float(coords[vk]["lat"]))
                if _in_view(p):
                    return p

    # 无确切驻地记载 → 返回 None（绝不在旷野上臆造兵标，仅收录至右侧纯文字【参战部队与指挥】栏！）
    return None

