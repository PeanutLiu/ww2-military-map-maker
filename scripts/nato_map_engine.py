# -*- coding: utf-8 -*-
"""
《苏北敌后抗战微观战史（1937.12—1945.9）》· 出版级现代/民国双底图 + MIL-STD-2525E / FM 1-02.2 / NATO APP-6 军标引擎 v6.0

=== 地图生成底层原则（不可违反硬红线，详见 scripts/MAP_GENERATION_PRINCIPLES.md）===
  [原则 1] 尽量不要互相重叠，绝不允许有字看不见！
           - 所有兵标（含 HQ 下垂旗杆）、左挂军旗/臂章/队徽、交战/空袭/坠机圆徽、迷你参战旗、北针、比例尺均为不可侵犯硬禁区；
           - 全部地名与驻军标注强制配清爽半透明洁白胶囊底衬，绝不被民国 1:5 万密集山纹、河网或粗彩线吞噬文字；
           - 进攻箭头走廊、行动路线、战术线高权重纳入防压线避让，水系文字纳入延迟避让队列；
           - 每落盘一个标签立即读取真实渲染 get_window_extent() 像素框并外扩呼吸缝，最终审计基于真实渲染包围盒硬达标 total=0！
  [原则 2] 权威军标、严苛北约 FM 1-02.2 战术曲线、分图精准用箭：
           - 进攻/撤退/航空轴线、防御战线 (FLOT/LC)、阻击线 (TacticalBlock·B)、遏制/合围 (Contain·C / Encirclement)、封锁障碍线 (ObstacleLine) 均基于 @zaes/tactical-graphics (MIL-STD-2525E / FM 1-02.2 / APP-6(E)) + 真实画布分辨率 + 离心 Catmull-Rom 样条光滑求解；
           - 阻击线支持在箭头分道完成后直接锁定真实箭尖切线正交布设，杜绝穿模与错位；
           - 支持任意用户指定底图（纯本地 PNG/JPG 1:1 像素画布、GeoTIFF/TPS 配准图、现代瓦片），并配套视觉网格闭环定点。
  [原则 3] 100% 二战/抗战历史真品纯矢量图标 + HQ 锚点严丝合缝：
           - 全库从 SQLite/JSON 加载纯矢量 PNG，零现代空海军徽；ROCAF 单动仅用青天白日机徽，CACW 用中美国旗+二战队徽，ROCN 用 1941 双锚徽；
           - 全图统一「左旗右标」，HQ 司令部主体矩形/菱形居中对齐 (cx, cy)，彻底根治 1940 新四军臂章往下乱跳。
  [原则 4] 各地名显性标注当期驻守与实控单位：
           - 自动读取 SQLite place_garrisons（116 条分期考据）按地图作战年份在各地名下方标注当期在地驻守/实控单位。
"""
import atexit
import gc
import io
import json as _json_mod
import math
import os as _os_mod
import re as _re_mod
import sqlite3
import subprocess
from pathlib import Path
import numpy as np
import requests
from PIL import Image, ImageEnhance
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib import font_manager
import matplotlib.patheffects as pe

plt.rcParams["hatch.linewidth"] = 1.25

_SCRIPT_DIR = Path(__file__).resolve().parent
_SKILL_ROOT = _SCRIPT_DIR.parent
_PATCH_IMG_CACHE = {}
_HISTORICAL_INSIGNIA_DIR = Path(_os_mod.environ.get("WW2_INSIGNIA_DIR", str(_SKILL_ROOT / "assets" / "historical_insignia")))
_ICONS_REG_PATH = Path(_os_mod.environ.get("WW2_ICONS_REG_PATH", str(_SKILL_ROOT / "references" / "icons_registry.json")))
_SUBEI_DB_PATH = Path(_os_mod.environ.get("WW2_MAP_DB_PATH", "")) if _os_mod.environ.get("WW2_MAP_DB_PATH") else None
_FM1022_BRIDGE_JS = Path(_os_mod.environ.get("WW2_FM1022_BRIDGE_JS", str(_SCRIPT_DIR / "fm1022_tactical_bridge.js")))
_ICONS_REG_MAP = None
_PLACE_GARRISONS_CACHE = None
_FM1022_PROC = None
_MILSYMBOL_DIR = Path(_os_mod.environ.get("WW2_MILSYMBOL_DIR", str(_SKILL_ROOT / "assets" / "milsymbol_cache")))
_MILSYMBOL_MANIFEST = None
_MILSYMBOL_IMG_CACHE = {}

_ICON_ALIASES = {
    "n4a": "patch_n4a_1941",
    "8ra": "patch_18ga",
    "wuse": "rng_wuse",
    "weixin": "rng_wuse",
    "rng": "rng_pre43",
    "usaaf": "patch_usaaf_hq",
    "patch_ijaas": "jp_roundel",
    "patch_ijnas": "jp_roundel",
    "patch_rocn_emblem": "patch_rocn_ww2",
    "patch_rocaf_4fg": "rocaf_roundel",
    "patch_rocaf_5fg": "rocaf_roundel",
    # v6.2 空军 FS/BS 若无独立二战中队徽，自动继承上一级 FG/BG/AF 二战真品纯矢量徽，绝不空着！
    "patch_cacw_5fg_17fs": "patch_cacw_5fg",
    "patch_cacw_5fg_26fs": "patch_cacw_5fg",
    "patch_cacw_5fg_27fs": "patch_cacw_5fg",
    "patch_cacw_5fg_29fs": "patch_cacw_5fg",
    "patch_cacw_1bg_4bs": "patch_cacw_1bg",
    "patch_308bg_374bs": "patch_308bg",
    "patch_308bg_375bs": "patch_308bg",
    "patch_43bg_64bs": "patch_43bg",
    "patch_43bg_65bs": "patch_43bg",
    "patch_43bg_403bs": "patch_43bg",
    "patch_468bg_792bs": "patch_20af",
    "patch_468bg": "patch_20af",
    "patch_rocaf_23fs": "rocaf_roundel",
}


def _close_fm1022_proc():
    global _FM1022_PROC
    if _FM1022_PROC is not None:
        try:
            _FM1022_PROC.terminate()
            _FM1022_PROC.wait(timeout=2)
        except Exception:
            try:
                _FM1022_PROC.kill()
            except Exception:
                pass
        _FM1022_PROC = None


atexit.register(_close_fm1022_proc)


def _fm1022_paint(name: str, coords_lonlat: list, resolution: float, half_width_m: float = 0.0,
                  extra: dict = None, geom_type: str = "LineString", hide_text: bool = False) -> list:
    """调用常驻 Node.js 桥接进程执行 @zaes/tactical-graphics 官方 MIL-STD-2525E / FM 1-02.2 战术图形几何计算。"""
    global _FM1022_PROC
    if not _FM1022_BRIDGE_JS.exists():
        return []
    if geom_type == "Polygon":
        norm_coords = [[[float(p[0]), float(p[1])] for p in ring] for ring in coords_lonlat]
    else:
        norm_coords = [[float(p[0]), float(p[1])] for p in coords_lonlat]
    req_obj = {
        "name": name,
        "geomType": geom_type,
        "coords": norm_coords,
        "resolution": float(max(5.0, resolution)),
        "halfWidthM": float(max(0.0, half_width_m)),
        "extra": extra or {},
        "hideText": bool(hide_text),
    }
    payload = _json_mod.dumps(req_obj, ensure_ascii=False) + "\n"
    for attempt in range(2):
        if _FM1022_PROC is None or _FM1022_PROC.poll() is not None:
            _FM1022_PROC = subprocess.Popen(
                ["node", str(_FM1022_BRIDGE_JS)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
            )
        try:
            _FM1022_PROC.stdin.write(payload)
            _FM1022_PROC.stdin.flush()
            line = _FM1022_PROC.stdout.readline()
            if not line:
                raise EOFError("FM 1-02.2 bridge returned empty line")
            resp = _json_mod.loads(line)
            if resp.get("ok"):
                return resp.get("paints", [])
            return []
        except Exception:
            _close_fm1022_proc()
            if attempt == 1:
                return []
    return []


def _load_place_garrisons():
    """从 SQLite 数据库缓存加载全部 1937-1945 苏北城池/镇圩分期驻守与实控单位考据记录。"""
    global _PLACE_GARRISONS_CACHE
    if _PLACE_GARRISONS_CACHE is not None:
        return _PLACE_GARRISONS_CACHE
    rows_by_place = {}
    if _SUBEI_DB_PATH is not None and _SUBEI_DB_PATH.is_file():
        try:
            conn = sqlite3.connect(str(_SUBEI_DB_PATH))
            for pname, y0, y1, gtag, fac in conn.execute(
                "SELECT place_name, year_start, year_end, garrison_tag, faction FROM place_garrisons ORDER BY place_name, year_start"
            ).fetchall():
                rows_by_place.setdefault(str(pname), []).append((int(y0), int(y1), str(gtag), str(fac)))
            conn.close()
        except Exception:
            pass
    _PLACE_GARRISONS_CACHE = rows_by_place
    return _PLACE_GARRISONS_CACHE


_PLACE_ALIASES = {
    "清江浦": "淮阴", "淮阴城": "淮阴", "淮安城": "淮安", "涟水城": "涟水",
    "阜宁城": "阜宁", "盐城县": "盐城", "兴化城": "兴化", "高邮城": "高邮",
    "宝应城": "宝应", "泰州城": "泰州", "海安镇": "海安", "曲塘镇": "曲塘",
    "如皋城": "如皋", "东台城": "东台", "南通城": "南通", "泰兴城": "泰兴",
    "扬州城": "扬州", "江都": "扬州", "宿迁城": "宿迁", "睢宁城": "睢宁",
    "铜山": "徐州", "徐州城": "徐州", "邳县": "邳州", "东海": "海州",
    "新浦": "连云港", "老窑": "连云港", "赣榆": "青口", "湖垛镇": "湖垛",
    "建湖": "湖垛", "益林镇": "益林", "车桥镇": "车桥", "黄桥镇": "黄桥",
    "高沟镇": "高沟", "陈家港镇": "陈家港", "上冈镇": "上冈", "东坎镇": "东坎",
    "马塘镇": "马塘", "三仓河": "三仓", "大伊山镇": "大伊山",
}

_HAS_GARRISON_RE = _re_mod.compile(
    r"(驻:|控:|NRA|IJA|IJN|N4A|18GA|CACW|ROCAF|ROCN|USAAF|和平军|维新|绥靖|维持会|日军|日伪|新四军|八路|"
    r"联抗|保安|税警|常备|忠救|韩德勤|孙良诚|李明扬|陈泰运|李长江|潘干臣|徐继泰|张星柄|总部|防区|孤城|实控|"
    r"\d+[ABDRi]|ibs|MBs|纵|师|旅|团|大队)"
)


def _fmt_seq_num(idx: int) -> str:
    # 微软雅黑原生缺失 ⑪–⑳ 字形会渲染为 □ 豆腐块；统一采用干练出版级 [1]..[25] 零缺字编号
    return f"[{idx}]"


def _extract_date_info(text: str, default_year: int = None):
    """
    从战事标题/箭头说明/副标中精准提取排序键 (year, month, day) 与简洁美观的规范日期字符串。
    支持：1940.10.3-6 / 44.8.20 / 38.3-4 / 6.28-7.4 / 10.3-6 / 9.30夜 / 6-7月 / 3月 / 春夏秋冬。
    """
    s = str(text or "")
    dy = int(default_year) if default_year else 1941
    # 1) 四位年份开头：1940.10.4-6 或 1945.5.13 或 1940.10-12
    m = _re_mod.search(r"(193[789]|194[0-5])\.(\d{1,2})(?:\.(\d{1,2}))?(?:[-–—~](\d{1,2}(?:\.\d{1,2})?))?", s)
    if m:
        yr, mo = int(m.group(1)), int(m.group(2))
        da = int(m.group(3)) if m.group(3) else 0
        tail = f"–{m.group(4)}" if m.group(4) else ""
        d_str = f"{yr}.{mo}" + (f".{da}" if da else "") + tail
        return (yr, mo, da or 1), d_str
    # 2) 两位年份开头：44.8.20 / 45.1 / 37.8-12 / 38.3-4 / 43.2 / 40.5
    m = _re_mod.search(r"(?<!\d)(3[789]|4[0-5])\.(\d{1,2})(?:\.(\d{1,2}))?(?:[-–—~](\d{1,2}(?:\.\d{1,2})?))?", s)
    if m:
        yr = 1900 + int(m.group(1))
        mo = int(m.group(2))
        da = int(m.group(3)) if m.group(3) else 0
        tail = f"–{m.group(4)}" if m.group(4) else ""
        d_str = f"{yr}.{mo}" + (f".{da}" if da else "") + tail
        return (yr, mo, da or 1), d_str
    # 3) 月.日[-月.日/日]：6.28-7.4 / 10.3-6 / 12.21 / 5.13
    m = _re_mod.search(r"(?<!\d)(\d{1,2})\.(\d{1,2})(?:[-–—~](\d{1,2}(?:\.\d{1,2})?))?", s)
    if m:
        mo, da = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= da <= 31:
            tail = f"–{m.group(3)}" if m.group(3) else ""
            return (dy, mo, da), f"{dy}.{mo}.{da}{tail}"
    # 4) 跨月/单月：6-7月 / 4-8月 / 11-12月 / 3月
    m = _re_mod.search(r"(?<!\d)(\d{1,2})(?:[-–—~](\d{1,2}))?月", s)
    if m:
        mo = int(m.group(1))
        if 1 <= mo <= 12:
            tail = f"–{m.group(2)}" if m.group(2) else ""
            return (dy, mo, 1), f"{dy}.{mo}{tail}月"
    # 5) 季节兜底：春/夏/秋/冬
    for kw, mo_s, lbl_s in (("春", 3, "春"), ("夏", 6, "夏"), ("秋", 9, "秋"), ("冬", 12, "冬")):
        if kw in s:
            return (dy, mo_s, 15), f"{dy}年{lbl_s}"
    return (dy, 99, 99), ""


def _build_battle_plaque(raw_label: str, kind: str, map_year: int, seq_num: int):
    """
    将战斗/空袭/坠机点的原始标注提炼为极其美观的出版级两行铭牌：
      行 1: ① 地名/战斗名称（如 ① 黄桥决战 / ② 郭村保卫战 / ③ 建阳金桥村·B-29坠机）
      行 2: 规范日期（如 1940.10.3–6）
    完整详细经过则原封不动收录至右侧纯文字战事纪要栏！
    """
    s = str(raw_label or "").strip()
    m = _re_mod.match(r"^([^（(]+)[（(]([^）)]+)[）)]", s)
    base = m.group(1).strip() if m else s
    inner = m.group(2).strip() if m else ""
    _, d_str = _extract_date_info(inner or s, map_year)
    seq_s = _fmt_seq_num(seq_num)

    # 从括号内容中提取简明战斗性质词（最多 4-5 字，让战斗名称优雅专业）
    battle_tag = ""
    if kind == "crash":
        if "B-29" in inner or "B-29" in base:
            battle_tag = "B-29坠机"
        elif "B-24" in inner or "B-24" in base:
            battle_tag = "B-24坠机"
        else:
            battle_tag = "盟机迫降"
    elif kind == "airstrike":
        if "布雷" in inner or "须磨" in inner:
            battle_tag = "空投水雷"
        elif "起义" in inner or "建国号" in inner:
            battle_tag = "空袭·起义"
        elif "空激战" in inner or "空战" in inner:
            battle_tag = "空战"
        else:
            battle_tag = "空袭"
    else:
        for kw, tag in (
            ("保卫战", "保卫战"), ("大决战", "决战"), ("核心决战", "决战"), ("决战", "决战"),
            ("防毒战", "防毒战"), ("雪战", "雪战"), ("大雾战", "大雾战"), ("破城", "破城战"),
            ("伏击", "伏击战"), ("口袋伏击", "伏击战"), ("夜袭", "夜袭战"), ("阻击", "阻击战"),
            ("攻克", "攻坚战"), ("反攻", "反攻战"), ("会师", "会师"), ("封锁", "封锁战"),
            ("截艇", "运河截艇"), ("汽艇", "水战"), ("触雷", "触雷沉舰"), ("全歼", "歼灭战"),
            ("围", "围歼战"), ("讨", "讨伐战"), ("起义", "起义"), ("奇袭", "奇袭战"),
            ("破击", "破击战"), ("焚篱笆", "反清乡"), ("海战", "海战"), ("七昼夜", "七昼夜战"),
            ("攻让", "攻让"), ("攻/", "攻让"), ("激战", "激战"), ("战", "之战"),
        ):
            if kw in inner:
                battle_tag = tag
                break
        if not battle_tag:
            battle_tag = "之战"

    # 若 base 末尾已含“战/会师/空袭”等词则不重复拼接
    if any(base.endswith(suf) for suf in ("战", "会师", "机场", "坠机", "空袭")):
        if kind == "airstrike" and base.endswith("机场"):
            line1 = f"{seq_s} {base}{battle_tag}"
        else:
            line1 = f"{seq_s} {base}"
    elif kind == "crash":
        line1 = f"{seq_s} {base}·{battle_tag}"
    else:
        line1 = f"{seq_s} {base}{battle_tag}"

    if d_str:
        return f"{line1}\n{d_str}"
    return line1


def _shorten_plain_city(raw_label: str) -> str:
    """普通地名彻底去掉括号内的冗长事件解说，仅保留干净精确地名（完整史实移入右侧纪要栏）。"""
    s = str(raw_label or "").strip()
    base = _re_mod.split(r"[（(]", s)[0].strip()
    return base or s


def _shorten_unit_label(raw_label: str) -> str:
    """地图上部队旁仅保留精干单行番号（彻底去冗长解说，绝不在单词或数字中间截断）。"""
    s = str(raw_label or "").strip()
    # 去掉 ' / 美航' 等说明性尾巴，保留核心番号
    s = _re_mod.sub(r"\s*/\s*美航$", "", s)
    if len(s) <= 22:
        return s
    # 如果带长括号，优先精简括号内容或仅留主番号
    m = _re_mod.match(r"^([^（(]+)[（(]([^）)]+)[）)](.*)$", s)
    if m:
        head, mid, tail = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        if len(head) >= 5 and len(head + tail) <= 22:
            return (head + tail).strip()
        if len(mid) > 8:
            mid = mid.split("/")[0].split("·")[0]
            if len(mid) > 8:
                mid = mid[:8]
        cand = f"{head}({mid})"
        if len(cand) <= 24:
            return cand
        return head
    # 无括号超长番号：在空格或 '/' 词边界处整齐断开，绝不截断半个番号字母
    parts = _re_mod.split(r"(\s+|/)", s)
    out = ""
    for p in parts:
        if len(out) + len(p) <= 22:
            out += p
        else:
            break
    out = out.rstrip(" /")
    return out if len(out) >= 6 else s[:22]


def _lookup_place_garrison_flag(label: str, map_year: int, present_ccp_flags=None, present_rng_flags=None, map_month: int = 6) -> str:
    """
    v7.1 按地名与地图精确作战年月 (map_year, map_month) 精准返回 1 面当期实控/驻守单位的历史真品旗帜/臂章 icon_id。
    严格遵循用户规范：所有县城全部标注并显示当期实控方 logo，且绝不发生年代穿越！
    """
    if not map_year or not label:
        return ""
    ccp_list = list(present_ccp_flags or [])
    rng_list = list(present_rng_flags or [])
    ym = int(map_year) * 100 + int(map_month or 6)

    def _ccp_flag(is_balu: bool) -> str:
        if is_balu:
            for cf in ccp_list:
                if any(k in cf for k in ("balu", "18ga", "shanzong")):
                    return cf
            if map_year <= 1939:
                return "patch_balu_1939"
            if map_year == 1940:
                return "patch_balu_1940"
            return "patch_18ga"
        for cf in ccp_list:
            if "n4a" in cf:
                return cf
        if map_year <= 1938:
            return "patch_n4a_1938"
        if map_year == 1939:
            return "patch_n4a_1939"
        if map_year == 1940:
            return "patch_n4a_1940"
        return "patch_n4a_1941"

    def _rng_flag() -> str:
        if ym <= 194003:
            return "rng_wuse"
        if ym <= 194301:
            return "rng_pre43"
        return "rng_post43"

    # 1) 优先从地名括号内显式说明直判（零误判）
    if any(k in label for k in ("日据", "日军", "日伪", "IJA")):
        return "ija"
    if any(k in label for k in ("孙良诚", "李长江", "潘干臣", "徐继泰", "和平军", "赵云祥")):
        return _rng_flag()
    if any(k in label for k in ("联抗",)):
        return "patch_liankang"
    if any(k in label for k in ("18GA", "5纵", "八路", "滨海")):
        return _ccp_flag(True)
    if any(k in label for k in ("华中总指", "N4A", "新四军", "苏北指", "苏中", "盐阜", "7月进驻", "抗大", "8.13接管", "9.1易手", "9.19易手")):
        return _ccp_flag(False)
    if any(k in label for k in ("省府", "二李", "韩德勤", "李守维", "89A", "57A", "33D", "117D", "350B", "NRA", "税警", "保9B", "保8R", "王仲廉", "丁作彬接收", "新6路军")):
        return "nra"

    # 1.5) 优先查询 41 座民国老县城精确分月实控权威表（彻底消除同一年上下半年易手误差！）
    try:
        from subei_county_control import lookup_county_control
        c_fl, _ = lookup_county_control(label, map_year, map_month, ccp_list, rng_list)
        if c_fl:
            return c_fl
    except Exception:
        pass

    # 2) 查 SQLite place_garrisons 权威分期库
    gmap = _load_place_garrisons()
    if not gmap:
        return ""
    base = _re_mod.split(r"[（(\n]", label)[0].strip()
    tokens = [t.strip() for t in _re_mod.split(r"[/、·—\-\s]+", base) if t.strip()]
    cand_places = []
    for tok in tokens:
        if tok in gmap:
            cand_places.append(tok)
        elif tok in _PLACE_ALIASES and _PLACE_ALIASES[tok] in gmap:
            cand_places.append(_PLACE_ALIASES[tok])
        else:
            stripped = tok.rstrip("县镇城市")
            if stripped in gmap:
                cand_places.append(stripped)
            elif stripped in _PLACE_ALIASES and _PLACE_ALIASES[stripped] in gmap:
                cand_places.append(_PLACE_ALIASES[stripped])
            else:
                for kp in gmap.keys():
                    if len(kp) >= 2 and tok.startswith(kp):
                        cand_places.append(kp)
                        break
    for cp in cand_places:
        recs = gmap.get(cp, [])
        chosen_r = None
        for r in recs:
            if r[0] <= map_year <= r[1]:
                chosen_r = r
                break
        if chosen_r is None and recs:
            chosen_r = min(recs, key=lambda r: min(abs(map_year - r[0]), abs(map_year - r[1])))
        if chosen_r is not None:
            _, _, gtag, fac = chosen_r
            fu = fac.upper()
            if "LIANKANG" in fu or ("联抗" in gtag and "鲁苏皖" not in gtag):
                return "patch_liankang"
            if fu == "NRA" or fu.startswith("NRA"):
                return "nra"
            if fu == "CCP" or fu.startswith("CCP"):
                is_balu = any(k in gtag for k in ("18GA", "八路", "滨海", "5纵"))
                return _ccp_flag(is_balu)
            if fu == "RNG":
                return _rng_flag()
            if "JP" in fu:
                if gtag.startswith("驻:和平军") or gtag.startswith("驻:维新"):
                    return _rng_flag()
                return "ija"
    return ""

def _get_icons_registry():
    global _ICONS_REG_MAP
    if _ICONS_REG_MAP is None:
        import json as _json
        if _ICONS_REG_PATH.exists():
            data = _json.loads(_ICONS_REG_PATH.read_text(encoding="utf-8"))
            _ICONS_REG_MAP = {it["icon_id"]: it for it in data.get("icons", [])}
        else:
            _ICONS_REG_MAP = {}
    return _ICONS_REG_MAP


def _get_icon_rgba(flag_type: str) -> np.ndarray:
    """v5.1 唯一矢量图标加载器：100% 从数据库 icons_registry 加载 SVG 无损渲染透明 PNG / 官方高清公版徽标。"""
    key = _ICON_ALIASES.get(flag_type, flag_type)
    if key in _PATCH_IMG_CACHE:
        return _PATCH_IMG_CACHE[key]
    reg = _get_icons_registry()
    entry = reg.get(key)
    if not entry:
        raise ValueError(f"Unknown icon_id in icons_registry: {flag_type!r} (resolved {key!r})")
    raw_p = Path(entry["png_path"])
    p = raw_p if raw_p.is_absolute() else (_HISTORICAL_INSIGNIA_DIR / raw_p)
    if not p.exists():
        raise FileNotFoundError(f"Missing rendered vector PNG for {key}: {p} (set WW2_INSIGNIA_DIR if stored externally)")
    im = Image.open(p).convert("RGBA")
    if key in _ROUND_EMBLEMS:
        w0, h0 = im.size
        side = 256
        scale_r = (side - 8) / max(w0, h0)
        nw, nh = max(1, int(round(w0 * scale_r))), max(1, int(round(h0 * scale_r)))
        im_r = im.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(im_r, ((side - nw) // 2, (side - nh) // 2), im_r)
        buf = np.asarray(canvas).copy()
    else:
        buf = np.asarray(im).copy()
    _PATCH_IMG_CACHE[key] = buf
    return buf


def _get_milsymbol_sprite(aff: str, branch: str, echelon: str, hq: bool):
    """加载由 GitHub 开源权威库 spatialillusions/milsymbol 预渲染的 2x 超清 NATO APP-6D 兵标 PNG；
    同步返回同名 nohq_meta 供 hq=True 精准居中兵标本体、根治司令部臂章偏移掉位！
    """
    global _MILSYMBOL_MANIFEST
    if aff == "liankang":
        return None, None, None
    if _MILSYMBOL_MANIFEST is None:
        mp = _MILSYMBOL_DIR / "manifest.json"
        if mp.exists():
            import json as _json
            _MILSYMBOL_MANIFEST = _json.loads(mp.read_text(encoding="utf-8"))
        else:
            _MILSYMBOL_MANIFEST = {}
    safe_ech = (echelon or "").replace("•", "p") or "none"
    br = branch if branch in ("infantry", "artillery", "armor", "cavalry", "airdefense", "engineer", "air", "naval", "navy", "guerrilla") else "infantry"
    fname = f"{aff}_{br}_{safe_ech}_{'hq' if hq else 'nohq'}.png"
    meta = _MILSYMBOL_MANIFEST.get(fname)
    if not meta:
        return None, None, None
    nohq_meta = _MILSYMBOL_MANIFEST.get(f"{aff}_{br}_{safe_ech}_nohq.png") if hq else meta
    if fname not in _MILSYMBOL_IMG_CACHE:
        p = _MILSYMBOL_DIR / fname
        if not p.exists():
            return None, None, None
        _MILSYMBOL_IMG_CACHE[fname] = np.asarray(Image.open(p).convert("RGBA"))
    return _MILSYMBOL_IMG_CACHE[fname], meta, nohq_meta


_ROUND_EMBLEMS = {
    "patch_20af", "patch_14af", "patch_5af", "patch_usaaf_hq",
    "patch_cacw", "patch_cacw_1bg", "patch_cacw_1bg_1bs", "patch_cacw_1bg_2bs", "patch_cacw_1bg_3bs",
    "patch_cacw_3fg", "patch_cacw_3fg_7fs", "patch_cacw_3fg_8fs", "patch_cacw_3fg_28fs", "patch_cacw_3fg_32fs",
    "patch_cacw_5fg", "patch_23fg", "patch_74fs", "patch_75fs", "patch_76fs", "patch_16fs",
    "patch_118trs", "patch_11bs", "patch_43bg", "patch_63bs", "patch_308bg", "patch_373bs", "patch_425bs",
    "patch_rocaf_logo", "rocaf_roundel", "jp_roundel", "patch_ijaas", "patch_ijnas", "patch_saco",
    "patch_rocn_ww2",
}

_MARKER_IMG_CACHE = {}


def _get_marker_rgba(kind: str) -> np.ndarray:
    """
    v5.5 出版级高辨识度极简实心圆徽（简洁高级、零土味爆炸星、0.2 秒锁定焦点）：
      - 'battle'    : 纯白柔光外护环 + 饱和深绯红实心圆盘 + 高对比纯白锐利交叉双剑
      - 'airstrike' : 纯白柔光外护环 + 深酒红实心圆盘 + 高对比纯白精密十字准星与双环
      - 'crash'     : 纯白柔光外护环 + 饱和森林绿实心圆盘 + 高对比纯白简约降落伞廓形
    """
    if kind in _MARKER_IMG_CACHE:
        return _MARKER_IMG_CACHE[kind]
    mfig = plt.figure(figsize=(1.8, 1.8), dpi=220, facecolor="none")
    max_ax = mfig.add_axes([0, 0, 1, 1], facecolor="none")
    max_ax.set_xlim(0, 160)
    max_ax.set_ylim(0, 160)
    max_ax.set_aspect("equal")
    max_ax.axis("off")

    if kind == "battle":
        # 外层柔和浅影 + 纯白护圈 + 饱和深绯红实心圆盘
        max_ax.add_patch(patches.Circle((82, 77), 66, facecolor="#0F172A", edgecolor="none", alpha=0.22, zorder=0.5))
        max_ax.add_patch(patches.Circle((80, 80), 68, facecolor="#FFFFFF", edgecolor="none", alpha=0.97, zorder=1))
        max_ax.add_patch(patches.Circle((80, 80), 58, facecolor="#B91C1C", edgecolor="#7F1D1D", lw=2.8, zorder=2))
        max_ax.add_patch(patches.Circle((80, 80), 50, facecolor="none", edgecolor="#FCA5A5", lw=1.2, alpha=0.45, zorder=2.5))
        # 盘内高对比纯白交叉双剑（简洁利落）
        for sgn in (1, -1):
            blade = [
                [80 - sgn * 25, 55], [80 - sgn * 19, 49],
                [80 + sgn * 31, 102], [80 + sgn * 36, 114], [80 + sgn * 24, 109],
            ]
            max_ax.add_patch(patches.Polygon(blade, closed=True, facecolor="#FFFFFF", edgecolor="#7F1D1D", lw=1.0, joinstyle="miter", zorder=5))
            # 护手横格与短剑柄
            max_ax.plot([80 - sgn * 33, 80 - sgn * 13], [63, 43], color="#FFFFFF", lw=5.2, solid_capstyle="round", zorder=6)
            max_ax.plot([80 - sgn * 23, 80 - sgn * 34], [53, 42], color="#FFFFFF", lw=4.5, solid_capstyle="round", zorder=6)

    elif kind == "airstrike":
        # 深酒红实心圆盘 + 纯白精密十字准星（空袭/轰炸目标，一眼区分于地面交战）
        max_ax.add_patch(patches.Circle((82, 77), 66, facecolor="#0F172A", edgecolor="none", alpha=0.22, zorder=0.5))
        max_ax.add_patch(patches.Circle((80, 80), 68, facecolor="#FFFFFF", edgecolor="none", alpha=0.97, zorder=1))
        max_ax.add_patch(patches.Circle((80, 80), 58, facecolor="#991B1B", edgecolor="#450A0A", lw=2.8, zorder=2))
        max_ax.add_patch(patches.Circle((80, 80), 36, facecolor="none", edgecolor="#FFFFFF", lw=4.2, zorder=4))
        max_ax.add_patch(patches.Circle((80, 80), 16, facecolor="none", edgecolor="#FFFFFF", lw=2.6, zorder=4))
        for (x1, y1, x2, y2) in [(80, 30, 80, 62), (80, 98, 80, 130), (30, 80, 62, 80), (98, 80, 130, 80)]:
            max_ax.plot([x1, x2], [y1, y2], color="#FFFFFF", lw=4.2, solid_capstyle="butt", zorder=5)
        max_ax.add_patch(patches.Circle((80, 80), 5.2, facecolor="#FFFFFF", edgecolor="none", zorder=6))

    elif kind == "crash":
        # 饱和森林绿实心圆盘 + 纯白简约降落伞廓形（盟军坠机营救）
        max_ax.add_patch(patches.Circle((82, 77), 66, facecolor="#0F172A", edgecolor="none", alpha=0.22, zorder=0.5))
        max_ax.add_patch(patches.Circle((80, 80), 68, facecolor="#FFFFFF", edgecolor="none", alpha=0.97, zorder=1))
        max_ax.add_patch(patches.Circle((80, 80), 58, facecolor="#047857", edgecolor="#064E3B", lw=2.8, zorder=2))
        arc_t = np.linspace(0, math.pi, 32)
        cx_p = 80 + 34 * np.cos(arc_t)
        cy_p = 88 + 28 * np.sin(arc_t)
        chute_pts = list(zip(cx_p, cy_p)) + [[80, 91]]
        max_ax.add_patch(patches.Polygon(chute_pts, closed=True, facecolor="#FFFFFF", edgecolor="none", zorder=4))
        for sx in (52, 68, 92, 108):
            max_ax.plot([sx, 80], [88, 48], color="#FFFFFF", lw=2.8, zorder=3.5)
        max_ax.add_patch(patches.Circle((80, 45), 7.2, facecolor="#FFFFFF", edgecolor="#064E3B", lw=1.4, zorder=5))

    mfig.canvas.draw()
    buf = np.asarray(mfig.canvas.buffer_rgba()).copy()
    plt.close(mfig)
    _MARKER_IMG_CACHE[kind] = buf
    return buf


def _star5_poly(cx: float, cy: float, r_out: float, r_in: float = None, rot_deg: float = 90.0):
    if r_in is None:
        r_in = r_out * 0.382
    pts = []
    for k in range(10):
        ang = math.radians(rot_deg + k * 36.0)
        rk = r_out if k % 2 == 0 else r_in
        pts.append([cx + rk * math.cos(ang), cy + rk * math.sin(ang)])
    return pts


def _sun12_poly(cx: float, cy: float, r_out: float, r_in: float = None):
    if r_in is None:
        r_in = r_out * 0.50
    pts = []
    for k in range(24):
        ang = math.radians(90.0 + k * 15.0)
        rk = r_out if k % 2 == 0 else r_in
        pts.append([cx + rk * math.cos(ang), cy + rk * math.sin(ang)])
    return pts


# (已彻底删除旧版手绘假臂章死代码 _get_patch_rgba；全引擎唯一图标入口为 _get_icon_rgba，100% 强制从 SQLite/JSON 加载二战/抗战真品纯矢量 PNG！)

FONT_DIR = Path(r"C:\Windows\Fonts")
for fname in ("NotoSerifSC-VF.ttf", "NotoSansSC-VF.ttf", "msyhbd.ttc", "msyh.ttc", "simhei.ttf"):
    fp = FONT_DIR / fname
    if fp.exists():
        try:
            font_manager.fontManager.addfont(str(fp))
        except Exception:
            pass

SERIF_FONT = font_manager.FontProperties(fname=str(FONT_DIR / "msyhbd.ttc")) if (FONT_DIR / "msyhbd.ttc").exists() else font_manager.FontProperties(family="SimHei")
SANS_FONT = font_manager.FontProperties(fname=str(FONT_DIR / "msyh.ttc")) if (FONT_DIR / "msyh.ttc").exists() else font_manager.FontProperties(family="Microsoft YaHei")
BOLD_FONT = font_manager.FontProperties(fname=str(FONT_DIR / "msyhbd.ttc")) if (FONT_DIR / "msyhbd.ttc").exists() else SANS_FONT

TILE_CACHE = Path(_os_mod.environ.get("WW2_TILE_CACHE", str(_SKILL_ROOT / ".cache" / "map_tiles")))
TILE_CACHE.mkdir(parents=True, exist_ok=True)


def lonlat_to_merc(lon: float, lat: float):
    r = 6378137.0
    x = r * math.radians(lon)
    y = r * math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0))
    return x, y


def merc_to_lonlat(x: float, y: float):
    r = 6378137.0
    lon = math.degrees(x / r)
    lat = math.degrees(2.0 * math.atan(math.exp(y / r)) - math.pi / 2.0)
    return lon, lat


def deg2num(lat_deg: float, lon_deg: float, zoom: int):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return xtile, ytile


def num2deg(xtile: int, ytile: int, zoom: int):
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return lat_deg, lon_deg


def fetch_tile(provider: str, z: int, x: int, y: int) -> Image.Image:
    cache_p = TILE_CACHE / f"{provider}_{z}_{x}_{y}.png"
    if cache_p.exists() and cache_p.stat().st_size > 100:
        return Image.open(cache_p).convert("RGBA")
    if provider == "esri_ocean":
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Ocean/World_Ocean_Base/MapServer/tile/{z}/{y}/{x}"
    elif provider == "esri_shaded":
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Shaded_Relief/MapServer/tile/{z}/{y}/{x}"
    elif provider == "esri_topo":
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}"
    else:
        url = f"https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    import time as _time
    last_err = None
    for _att in range(4):
        try:
            r = requests.get(url, headers={"User-Agent": "subei-micro-war-history/2.0"}, timeout=25)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGBA")
            img.save(cache_p)
            return img
        except Exception as _e:
            last_err = _e
            _time.sleep(1.5 * (_att + 1))
    raise last_err


def build_basemap(lon_min: float, lon_max: float, lat_min: float, lat_max: float, zoom: int = 9, add_relief: bool = True):
    from concurrent.futures import ThreadPoolExecutor
    x0, y0 = deg2num(lat_max, lon_min, zoom)
    x1, y1 = deg2num(lat_min, lon_max, zoom)
    cols = x1 - x0 + 1
    rows = y1 - y0 + 1
    tile_sz = 256
    canvas = Image.new("RGBA", (cols * tile_sz, rows * tile_sz))
    coords_list = [(tx, ty) for tx in range(x0, x1 + 1) for ty in range(y0, y1 + 1)]

    def load_one(pair):
        tx, ty = pair
        im = fetch_tile("esri_ocean", zoom, tx, ty)
        if im.size != (tile_sz, tile_sz):
            im = im.resize((tile_sz, tile_sz), Image.LANCZOS)
        if add_relief:
            try:
                rel = fetch_tile("esri_shaded", zoom, tx, ty).resize((tile_sz, tile_sz), Image.LANCZOS)
                im = Image.blend(im, rel, alpha=0.22)
            except Exception:
                pass
        return (tx, ty, im)

    with ThreadPoolExecutor(max_workers=8) as ex:
        for tx, ty, im in ex.map(load_one, coords_list):
            canvas.paste(im, ((tx - x0) * tile_sz, (ty - y0) * tile_sz))

    rgb = canvas.convert("RGB")
    rgb = ImageEnhance.Color(rgb).enhance(1.06)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.04)
    lat_n, lon_w = num2deg(x0, y0, zoom)
    lat_s, lon_e = num2deg(x1 + 1, y1 + 1, zoom)
    mx0, my1 = lonlat_to_merc(lon_w, lat_n)
    mx1, my0 = lonlat_to_merc(lon_e, lat_s)
    return np.asarray(rgb), (mx0, mx1, my0, my1)


def _rect_intersect_area(a, b) -> float:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def fit_bbox_for_aspect(lon_min: float, lon_max: float, lat_min: float, lat_max: float,
                        min_r: float = 0.90, max_r: float = 1.80):
    """
    严格保持 1:1 Web Mercator 真实地理比例（绝不压缩拉伸像素）：
    若目标经纬度视口极端过竖或过扁，仅沿中心向较窄维度自然等比扩充地理范围至舒适区间 [min_r, max_r]，
    并始终令画布物理高宽精确匹配最终真实地理高宽比 geo_ratio。
    """
    mx0, my0 = lonlat_to_merc(lon_min, lat_min)
    mx1, my1 = lonlat_to_merc(lon_max, lat_max)
    dx = mx1 - mx0
    dy = my1 - my0
    r = dx / max(dy, 1e-9)
    if r < min_r:
        cx = 0.5 * (mx0 + mx1)
        half_w = 0.5 * dy * min_r
        mx0, mx1 = cx - half_w, cx + half_w
        lon_min, _ = merc_to_lonlat(mx0, my0)
        lon_max, _ = merc_to_lonlat(mx1, my1)
        r = min_r
    elif r > max_r:
        cy = 0.5 * (my0 + my1)
        half_h = 0.5 * dx / max_r
        my0, my1 = cy - half_h, cy + half_h
        _, lat_min = merc_to_lonlat(mx0, my0)
        _, lat_max = merc_to_lonlat(mx1, my1)
        r = max_r
    return lon_min, lon_max, lat_min, lat_max, r


def _centripetal_catmull_rom(pts_xy: np.ndarray, closed: bool = False, samples_per_seg: int = 32) -> np.ndarray:
    """离心 Catmull-Rom 样条（alpha=0.5），严格无过冲、无尖角自交，供北约战术防线平滑前置拟合。"""
    pts = np.asarray(pts_xy, dtype=float)
    n = len(pts)
    if n < 2:
        return pts.copy()
    if n == 2 and not closed:
        t = np.linspace(0.0, 1.0, max(24, samples_per_seg))
        return (1.0 - t)[:, None] * pts[0] + t[:, None] * pts[1]
    if closed:
        if np.hypot(*(pts[-1] - pts[0])) < 1e-6:
            pts = pts[:-1]
            n = len(pts)
        ext = np.vstack([pts[-1:], pts, pts[:2]])
        seg_count = n
    else:
        p_start = 2.0 * pts[0] - pts[1]
        p_end = 2.0 * pts[-1] - pts[-2]
        ext = np.vstack([p_start[None, :], pts, p_end[None, :]])
        seg_count = n - 1
    out = []
    alpha = 0.5
    for i in range(seg_count):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        t0 = 0.0
        t1 = t0 + max(float(np.hypot(*(p1 - p0))), 1e-6) ** alpha
        t2 = t1 + max(float(np.hypot(*(p2 - p1))), 1e-6) ** alpha
        t3 = t2 + max(float(np.hypot(*(p3 - p2))), 1e-6) ** alpha
        ts = np.linspace(t1, t2, samples_per_seg, endpoint=(i == seg_count - 1 and not closed))
        for t in ts:
            A1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
            A2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
            A3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
            B1 = (t2 - t) / (t2 - t0) * A1 + (t - t0) / (t2 - t0) * A2
            B2 = (t3 - t) / (t3 - t1) * A2 + (t - t1) / (t3 - t1) * A3
            out.append((t2 - t) / (t2 - t1) * B1 + (t - t1) / (t2 - t1) * B2)
    if closed and out:
        out.append(out[0].copy())
    return np.asarray(out, dtype=float)


def _resample_polyline(pts_xy: np.ndarray, n_pts: int = 200):
    """按等弧长重采样曲线并返回 (xs, ys, cum_s, total_len, ux, uy, nx, ny)。"""
    arr = np.asarray(pts_xy, dtype=float)
    seg = np.hypot(np.diff(arr[:, 0]), np.diff(arr[:, 1]))
    keep = np.concatenate([[True], seg > 1e-7])
    arr = arr[keep]
    if len(arr) < 2:
        z = np.zeros(len(arr))
        o = np.ones(len(arr))
        return arr[:, 0], arr[:, 1], z, 0.0, o, z, z, o
    seg = np.hypot(np.diff(arr[:, 0]), np.diff(arr[:, 1]))
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    tot = float(cum[-1])
    ss = np.linspace(0.0, tot, max(16, int(n_pts)))
    xs = np.interp(ss, cum, arr[:, 0])
    ys = np.interp(ss, cum, arr[:, 1])
    tx = np.gradient(xs)
    ty = np.gradient(ys)
    tn = np.hypot(tx, ty)
    tn[tn < 1e-9] = 1.0
    ux, uy = tx / tn, ty / tn
    return xs, ys, ss, tot, ux, uy, -uy, ux


def _build_arc_points(cx: float, cy: float, rx: float, ry: float, deg_start: float, deg_end: float,
                      n: int = 128, tilt_deg: float = 0.0) -> np.ndarray:
    """生成带倾角的平滑椭圆弧采样点。"""
    th = np.radians(np.linspace(deg_start, deg_end, n))
    x0 = rx * np.cos(th)
    y0 = ry * np.sin(th)
    tr = math.radians(tilt_deg)
    ct, st = math.cos(tr), math.sin(tr)
    return np.column_stack([cx + x0 * ct - y0 * st, cy + x0 * st + y0 * ct])


class TacticalMap:
    """高清底图 + NATO APP-6E/FM 1-02.2 军标与战术曲线 + 任意指定底图 + 全局零重叠自动避让排版引擎 v7.5。"""

    @classmethod
    def from_image(cls, image_path, title: str, subtitle: str = "",
                   lighten: float = 0.14, scale_width_km: float = None,
                   basemap_label: str = "", badge_text: str = "指定原图底图 · NATO APP-6E",
                   map_year: int = None, map_month: int = 6, map_id: str = "",
                   show_north_arrow: bool = True):
        """
        任意无经纬度本地图片底图（PNG/JPG/TIFF）1:1 零拉伸直绘入口：
          - 自动以原图宽高比映射至虚拟赤道 Web Mercator 平面（DISTORTION = 0.000%）；
          - 支持通过 m.uv(u, v)（u,v ∈ [0, 100]，左上角 0,0）或 m.px(x, y) 精确落点，
            原生复用全套北约 FM 1-02.2 战术曲线（FLOT/Block/Contain/Obstacle）与零重叠求解器！
        """
        img_p = Path(image_path)
        Image.MAX_IMAGE_PIXELS = None
        pil_im = Image.open(img_p).convert("RGB")
        w_img, h_img = pil_im.size
        arr = np.asarray(pil_im, dtype=np.float32)
        if lighten and lighten > 0:
            arr = arr * (1.0 - float(lighten)) + np.array([248.0, 246.0, 240.0], dtype=np.float32) * float(lighten)
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        else:
            arr = arr.astype(np.uint8)

        # 赤道虚拟平面映射：lon ∈ [0, 1.0]，精确反算 lat_max 保持严格 1:1 原始宽高比
        lon_min, lon_max = 0.0, 1.0
        mx0, my0 = lonlat_to_merc(lon_min, 0.0)
        mx1, _ = lonlat_to_merc(lon_max, 0.0)
        my1 = my0 + (mx1 - mx0) * (float(h_img) / max(float(w_img), 1.0))
        _, lat_max = merc_to_lonlat(mx0, my1)
        extent = (mx0, mx1, my0, my1)
        lbl = basemap_label or f"用户指定底图（{img_p.name} · {w_img}×{h_img}px）"
        inst = cls(
            title=title, subtitle=subtitle,
            lon_min=lon_min, lon_max=lon_max, lat_min=0.0, lat_max=lat_max,
            custom_basemap=(arr, extent), basemap_label=lbl,
            map_year=map_year, map_month=map_month, map_id=map_id,
            show_graticule=False, show_scalebar=(scale_width_km is not None),
            scale_width_km=scale_width_km, badge_text=badge_text,
            exact_aspect=True, show_north_arrow=show_north_arrow,
        )
        inst._pixel_canvas_size = (w_img, h_img)
        return inst

    def uv(self, u: float, v: float):
        """将视觉网格百分比坐标 (u, v) ∈ [0..100, 0..100]（左上角 0,0）转换为当前地图 (lon, lat)。"""
        mx = self.mx_min + (float(u) / 100.0) * self.span_x
        my = self.my_max - (float(v) / 100.0) * self.span_y
        return merc_to_lonlat(mx, my)

    def px(self, x_px: float, y_px: float):
        """将原始底图图像像素坐标 (x_px, y_px)（左上角 0,0）转换为当前地图 (lon, lat)。"""
        w_img, h_img = getattr(self, "_pixel_canvas_size", (100.0, 100.0))
        return self.uv((float(x_px) / max(float(w_img), 1.0)) * 100.0, (float(y_px) / max(float(h_img), 1.0)) * 100.0)

    def __init__(self, title: str, subtitle: str, lon_min: float, lon_max: float, lat_min: float, lat_max: float,
                 zoom: int = 9, figsize=None, add_relief: bool = True,
                 custom_basemap=None, basemap_label: str = "现代高清底图（Esri World Ocean + 地形阴影）",
                 map_year: int = None, map_month: int = 6, map_id: str = "",
                 show_graticule: bool = True, show_scalebar: bool = True,
                 scale_width_km: float = None, badge_text: str = "",
                 exact_aspect: bool = False, show_north_arrow: bool = True):
        self.title = title
        self.subtitle = subtitle
        self.basemap_label = basemap_label
        self.map_id = str(map_id or "")
        self.map_year = map_year
        self.map_month = int(map_month or 6)
        self._scale_width_km = scale_width_km
        if self.map_year is None:
            _ym = _re_mod.findall(r"(193[789]|194[0-5])", self.map_id + " " + str(title))
            self.map_year = int(_ym[0]) if _ym else None
        self.is_major_campaign = (
            (not self.map_id)
            or (not self.map_id.startswith("map_m")
                and not self.map_id.startswith("map_air_")
                and not self.map_id.startswith("map_ctrl_"))
        )
        if exact_aspect:
            mx0_e, my0_e = lonlat_to_merc(lon_min, lat_min)
            mx1_e, my1_e = lonlat_to_merc(lon_max, lat_max)
            geo_ratio = (mx1_e - mx0_e) / max(my1_e - my0_e, 1e-9)
        else:
            lon_min, lon_max, lat_min, lat_max, geo_ratio = fit_bbox_for_aspect(lon_min, lon_max, lat_min, lat_max)
        self.lon_min, self.lon_max = lon_min, lon_max
        self.lat_min, self.lat_max = lat_min, lat_max
        self.mx_min, self.my_min = lonlat_to_merc(lon_min, lat_min)
        self.mx_max, self.my_max = lonlat_to_merc(lon_max, lat_max)
        self.span_x = self.mx_max - self.mx_min
        self.span_y = self.my_max - self.my_min

        # v7.0 西点/DK 出版级黄金双栏画布：
        # 左侧主地图框严格保持 1:1 Web Mercator 真地理比例（DISTORTION=0.000%），
        # 右侧开辟独立不遮挡地图一像素的纯文字【战事纪要（按时间排序）】专栏，底栏通栏大气铺满！
        M_left, M_right = 0.92, 0.62
        G_side = 0.34
        W_map = 15.54
        W_side = 4.78
        W_total = W_map + G_side + W_side
        W_fig = M_left + W_total + M_right
        H_top, H_bot = 1.46, 3.05
        H_map = W_map / geo_ratio
        H_fig = H_top + H_map + H_bot
        self._layout = (W_fig, H_fig, M_left, M_right, H_top, H_bot, W_map, H_map, G_side, W_side, W_total)

        # 延迟排版数据结构
        self._hard_data_boxes = []   # [(x0, y0, x1, y1)] 数据坐标下的不可侵犯硬障碍
        self._unit_data_boxes = []   # [(x0, y0, x1, y1)] 仅单位兵标+旗帜真实包围盒（用于精确审计单位互碰）
        self._target_points = []     # [(x, y, kind, label)] 所有精确交战/空袭/坠机点位
        self._city_garrison_points = []  # [(x, y, kind, label, r_dot)] 非战斗普通地名（自动旁挂 1 面驻守单位旗）
        self._chronicle_items = []   # v7.0 右侧独立按时间排序纯文字战事纪要源数据
        self._pending_arrows = []    # 待全局零重叠分道求解器排布后再绘制的箭头列表
        self._pending_tactical_lines = []  # v7.5 延迟联合求解的北约 FM 1-02.2 战术曲线列表（FLOT/Block/Contain/Obstacle）
        self._tactical_curve_legend_kinds = []  # 右侧专属 1:1 战术曲线图例框条目
        self._pending_units = []     # 经史料核验确切驻地、将在地图画布上绘制的北约部队兵标
        self._all_units_meta = []    # 全图所有参战部队（含仅入右侧纯文字栏之机动分队），供纪要栏与战斗vs旗精确匹配
        self._pending_labels = []    # 待全局无碰撞排布的文字对象字典列表
        self._arrow_curves = []      # 曲线样本用于软惩罚（尽量不压住箭头主干与战术曲线）
        self._arrow_meta = []        # 箭头起止坐标与阵营元信息（供战斗点迷你参战势力旗与阻击线精准绑定）
        self._present_factions = set()   # 本图实际出场的阵营（控制底部动态按需图例）
        self._present_ccp_flags = []     # 本图实际出现的共军臂章（去重保序）
        self._present_jp_flags = []      # 本图实际出现的日军旗（ija/ijn）
        self._present_rng_flags = []     # 本图实际出现的伪军分期旗（rng_wuse/rng_pre43/rng_post43）
        self._present_air_badges = []    # 本图实际出现的航空队/空军/盟军专属图例元组列表
        self._present_markers = []       # 本图实际出现的点位符号（battle/airstrike/crash）
        self._present_lines = []         # 本图实际出现的北约线型（main/support/retreat/air_raid/barrier/leader）
        self._present_zones = []         # 本图实际出现的势力染色区块（nra/ccp/dual_nra_ccp/jp_rng/liankang/third）
        self._zone_notes = []            # v7.3 势力染色区解说词统一移至地图右侧独立纯文字栏，绝不压在地图画布上！
        self._footer_spec = None         # 延迟至 save() 阶段渲染底栏，100% 精确捕获位置引导线等动态符号
        self._has_modern_backdrop = False  # 是否叠加了现代底图精细势力范围底色
        self.last_overlap_stats = {"hard": 0, "label": 0, "oob": 0}
        self.last_distortion_pct = 0.0

        self.fig = plt.figure(figsize=(W_fig, H_fig), dpi=210, facecolor="#F8F7F3")
        self.ax = self.fig.add_axes([M_left / W_fig, H_bot / H_fig, W_map / W_fig, H_map / H_fig])
        if custom_basemap is not None:
            base_img, extent = custom_basemap
            self.ax.imshow(base_img, extent=extent, origin="upper", interpolation="bilinear", zorder=1)
        else:
            base_img, extent = build_basemap(lon_min, lon_max, lat_min, lat_max, zoom=zoom, add_relief=add_relief)
            self.ax.imshow(base_img, extent=extent, origin="upper", interpolation="bilinear", zorder=1)
        self.ax.set_xlim(self.mx_min, self.mx_max)
        self.ax.set_ylim(self.my_min, self.my_max)
        self.ax.set_aspect("equal", adjustable="box")

        if show_graticule:
            self._draw_graticule()
        else:
            self.ax.set_xticks([])
            self.ax.set_yticks([])
        for sp in self.ax.spines.values():
            sp.set_edgecolor("#1E293B")
            sp.set_linewidth(1.5)

        # v7.0 顶栏大标题通栏大气排版（横跨主图与右侧纯文字纪要栏，绝不拥挤！）
        t_len = len(title)
        t_fs = 24.5 if t_len <= 36 else (22.0 if t_len <= 46 else (19.6 if t_len <= 56 else 17.8))
        self.fig.text(M_left / W_fig, 1.0 - 0.58 / H_fig, title, fontproperties=SERIF_FONT, fontsize=t_fs, fontweight="bold", color="#0F172A")
        sub_fs = 13.0 if len(subtitle) <= 72 else (11.8 if len(subtitle) <= 95 else 10.6)
        self.fig.text(M_left / W_fig, 1.0 - 1.08 / H_fig, subtitle, fontproperties=SANS_FONT, fontsize=sub_fs, color="#334155")
        badge_txt = badge_text or ("民国原图配准 · NATO APP-6E" if custom_basemap is not None else "现代地理底图 · NATO APP-6E")
        badge_bg = "#FEF3C7" if custom_basemap is not None else "#EFF6FF"
        badge_ec = "#D97706" if custom_basemap is not None else "#93C5FD"
        badge_fg = "#92400E" if custom_basemap is not None else "#1D4ED8"
        self.fig.text(1.0 - M_right / W_fig, 1.0 - 0.58 / H_fig, badge_txt, fontproperties=BOLD_FONT,
                      fontsize=11.8, color=badge_fg, ha="right",
                      bbox=dict(boxstyle="round,pad=0.40", facecolor=badge_bg, edgecolor=badge_ec, lw=1.2))

        if show_north_arrow:
            self._draw_north_arrow()
        if show_scalebar:
            self._draw_scalebar()

    def _draw_graticule(self):
        step = 1.0 if (self.lon_max - self.lon_min) >= 3.5 else (0.5 if (self.lon_max - self.lon_min) >= 1.5 else 0.25)
        lons = np.arange(math.ceil(self.lon_min / step) * step, self.lon_max + 1e-6, step)
        lats = np.arange(math.ceil(self.lat_min / step) * step, self.lat_max + 1e-6, step)
        xticks = [lonlat_to_merc(lo, self.lat_min)[0] for lo in lons]
        yticks = [lonlat_to_merc(self.lon_min, la)[1] for la in lats]
        self.ax.set_xticks(xticks)
        self.ax.set_yticks(yticks)
        self.ax.set_xticklabels([f"{lo:.2f}°E" if step < 0.5 else f"{lo:.1f}°E" for lo in lons], fontsize=10.8, color="#334155")
        self.ax.set_yticklabels([f"{la:.2f}°N" if step < 0.5 else f"{la:.1f}°N" for la in lats], fontsize=10.8, color="#334155")
        self.ax.grid(True, linestyle=":", linewidth=0.65, color="#64748B", alpha=0.38, zorder=2)

    def _draw_north_arrow(self):
        ax = self.ax
        x = self.mx_max - self.span_x * 0.044
        y = self.my_max - self.span_x * 0.058
        h = self.span_x * 0.032
        w = h * 0.44
        ax.add_patch(patches.Polygon([[x, y + h], [x - w, y - h * 0.35], [x, y]], facecolor="#0F172A", edgecolor="#0F172A", lw=0.9, zorder=30))
        ax.add_patch(patches.Polygon([[x, y + h], [x + w, y - h * 0.35], [x, y]], facecolor="#FFFFFF", edgecolor="#0F172A", lw=0.9, zorder=30))
        ax.text(x, y + h + self.span_x * 0.008, "N", fontsize=14.0, fontweight="bold", color="#0F172A", ha="center", va="bottom", zorder=30,
                path_effects=[pe.withStroke(linewidth=3.0, foreground="white")])
        self._hard_data_boxes.append((x - w * 1.4, y - h * 0.5, x + w * 1.4, y + h * 1.65))

    def _draw_scalebar(self):
        if self._scale_width_km is not None and self._scale_width_km > 0:
            real_width_km = float(self._scale_width_km)
            for cand in (500, 200, 100, 50, 40, 20, 10, 5, 2, 1):
                if cand <= real_width_km * 0.24:
                    km = cand
                    break
            else:
                km = max(1, int(round(real_width_km * 0.2)))
            bar_merc = self.span_x * (km / real_width_km)
        else:
            mid_lat = (self.lat_min + self.lat_max) / 2.0
            real_width_km = (self.span_x * math.cos(math.radians(mid_lat))) / 1000.0
            for cand in (200, 100, 50, 40, 20, 10, 5):
                if cand <= real_width_km * 0.24:
                    km = cand
                    break
            else:
                km = 5
            bar_merc = (km * 1000.0) / math.cos(math.radians(mid_lat))
        x0 = self.mx_min + self.span_x * 0.036
        y0 = self.my_min + self.span_x * 0.028
        bh = self.span_x * 0.0072
        ax = self.ax
        ax.add_patch(patches.Rectangle((x0 - bar_merc * 0.08, y0 - bh * 1.4), bar_merc * 1.26, bh * 4.6,
                                       facecolor=(1, 1, 1, 0.88), edgecolor="#94A3B8", lw=0.8, zorder=28))
        ax.add_patch(patches.Rectangle((x0, y0), bar_merc / 2.0, bh, facecolor="#0F172A", edgecolor="#0F172A", lw=0.8, zorder=29))
        ax.add_patch(patches.Rectangle((x0 + bar_merc / 2.0, y0), bar_merc / 2.0, bh, facecolor="#FFFFFF", edgecolor="#0F172A", lw=0.8, zorder=29))
        ax.text(x0, y0 + bh * 1.6, "0", fontsize=10.5, color="#0F172A", ha="center", zorder=30)
        ax.text(x0 + bar_merc / 2.0, y0 + bh * 1.6, f"{km//2}", fontsize=10.5, color="#0F172A", ha="center", zorder=30)
        ax.text(x0 + bar_merc, y0 + bh * 1.6, f"{km} km", fontsize=10.5, fontweight="bold", color="#0F172A", ha="center", zorder=30)
        sb_x0 = max(self.mx_min + self.span_x * 0.006, x0 - bar_merc * 0.14)
        self._hard_data_boxes.append((sb_x0, y0 - bh * 1.9, x0 + bar_merc * 1.28, y0 + bh * 3.9))

    def add_city(self, lon: float, lat: float, label: str, kind: str = "county", dx: float = 0.0, dy: float = 0.0, ha: str = "left", control_flag: str = ""):
        x, y = lonlat_to_merc(lon, lat)
        ax = self.ax
        if kind == "major":
            ax.scatter([x], [y], s=118, facecolor="#FFFFFF", edgecolor="#0F172A", linewidth=2.4, zorder=15)
            ax.scatter([x], [y], s=36, facecolor="#0F172A", zorder=16)
            fs, col, fp, prio = 14.5, "#0F172A", BOLD_FONT, 30
            r_dot = self.span_x * 0.0110
        elif kind in ("battle", "airstrike", "crash"):
            # v5.5 高辨识度极简实心圆徽（0.2 秒锁定交战/空袭/坠机焦点，洁净不土味）
            m_rgba = _get_marker_rgba(kind)
            mr = self.span_x * (0.0178 if kind == "battle" else 0.0188)
            prev_aspect = ax.get_aspect()
            ax.imshow(m_rgba, extent=(x - mr, x + mr, y - mr, y + mr), aspect=prev_aspect,
                      interpolation="lanczos", zorder=18.2)
            fs = 13.6
            col = "#7F1D1D" if kind == "battle" else ("#991B1B" if kind == "airstrike" else "#065F46")
            fp, prio = BOLD_FONT, 27
            r_dot = mr * 1.04
            self._target_points.append((x, y, kind, label))
            if kind not in self._present_markers:
                self._present_markers.append(kind)
        elif kind == "auto_county":
            # v7.1 全视口民国实存县城自动标注：清秀县治双环 + 简洁县名 + 当期实控方历史真品 logo
            ax.scatter([x], [y], s=48, facecolor="#FFFFFF", edgecolor="#334155", linewidth=1.35, zorder=13.6)
            ax.scatter([x], [y], s=8, facecolor="#334155", zorder=13.8)
            fs, col, fp, prio = 9.8, "#334155", BOLD_FONT, 42
            r_dot = self.span_x * 0.0076
        else:
            ax.scatter([x], [y], s=58, facecolor="#FFFFFF", edgecolor="#334155", linewidth=1.6, zorder=14)
            fs, col, fp, prio = 12.6, "#1E293B", BOLD_FONT, 40
            r_dot = self.span_x * 0.0095

        # 若点位徽标靠近四边框线，将硬禁区夹紧到图内防贴边误报 oob，同时对极近边点温和内收
        pad_pt = self.span_x * 0.004
        if not (self.mx_min - r_dot <= x <= self.mx_max + r_dot and self.my_min - r_dot <= y <= self.my_max + r_dot):
            return
        hx0 = max(self.mx_min + pad_pt, x - r_dot)
        hy0 = max(self.my_min + pad_pt, y - r_dot)
        hx1 = min(self.mx_max - pad_pt, x + r_dot)
        hy1 = min(self.my_max - pad_pt, y + r_dot)
        self._hard_data_boxes.append((hx0, hy0, hx1, hy1))
        # v7.0 地图去解说纯净模式：
        # 1) 普通地名/自动补标县城：仅标干净短地名 + 旁挂 1 面当期实控方真品旗帜；
        # 2) 战斗/空袭/坠机点：标记为 battle_plaque（待右侧时间轴统一按日期排序赋予序号 [1][2][3] 后展示精美两行铭牌+旗帜 vs. 旗帜）。
        is_event_pt = kind in ("battle", "airstrike", "crash")
        if not is_event_pt:
            self._city_garrison_points.append((x, y, kind, label, r_dot, control_flag))
            short_city = _shorten_plain_city(label)
            # 自动补标的背景县城不刷屏右侧战事纪要栏；仅手工标出且带重要史事括号的城池收录进纪要栏
            if kind != "auto_county" and ("(" in label or "（" in label) and not _re_mod.search(r"[（(](日据|县城)[）)]", label):
                sk, d_s = _extract_date_info(label, self.map_year)
                self._chronicle_items.append({
                    "source": "city_note",
                    "sort_key": sk,
                    "date_str": d_s,
                    "raw_text": label,
                    "label_ref": None,
                })
        else:
            short_city = label  # 稍后由 _prepare_chronicle_and_labels() 替换为精美两行战斗铭牌

        if kind == "battle":
            city_bbox = dict(boxstyle="round,pad=0.22,rounding_size=0.16", facecolor=(1.0, 0.985, 0.985, 0.93), edgecolor="#DC2626", lw=0.95)
        elif kind == "airstrike":
            city_bbox = dict(boxstyle="round,pad=0.22,rounding_size=0.16", facecolor=(1.0, 0.975, 0.975, 0.93), edgecolor="#B91C1C", lw=0.95)
        elif kind == "crash":
            city_bbox = dict(boxstyle="round,pad=0.22,rounding_size=0.16", facecolor=(0.94, 1.0, 0.97, 0.93), edgecolor="#059669", lw=0.95)
        elif kind == "auto_county":
            city_bbox = dict(boxstyle="round,pad=0.12,rounding_size=0.10", facecolor=(1.0, 1.0, 1.0, 0.84), edgecolor="#CBD5E1", lw=0.55)
        else:
            city_bbox = dict(boxstyle="round,pad=0.15,rounding_size=0.12", facecolor=(1.0, 1.0, 1.0, 0.88), edgecolor="#CBD5E1", lw=0.68)

        ox = self.span_x * ((0.008 if kind == "auto_county" else 0.011) + dx)
        oy = self.span_x * ((0.006 if kind == "auto_county" else 0.008) + dy)
        lbl_rec = {
            "kind": "city",
            "city_kind": kind,
            "raw_label": label,
            "prio": prio,
            "anchor": (x, y),
            "pref_xy": (x + ox, y + oy),
            "pref_ha": ha,
            "pref_va": "center",
            "text": short_city,
            "fp": fp,
            "fs": 12.2 if is_event_pt else fs,
            "color": col,
            "zorder": 27.4 if is_event_pt else (26.8 if kind == "major" else (25.4 if kind == "auto_county" else 26.2)),
            "bbox_kw": city_bbox,
            "stroke_w": 0.0,
            "linespacing": 1.15,
        }
        self._pending_labels.append(lbl_rec)
        if is_event_pt:
            sk, d_s = _extract_date_info(label, self.map_year)
            self._chronicle_items.append({
                "source": "battle",
                "city_kind": kind,
                "sort_key": sk,
                "date_str": d_s,
                "raw_text": label,
                "label_ref": lbl_rec,
            })

    def add_water_label(self, lon: float, lat: float, label: str, rot: float = 0, fontsize: float = 12.0):
        # v6.0 底层原则：水系文字同步纳入延迟零重叠避让队列（绝不裸画导致与城名/兵标/驻军卡互遮！）
        x, y = lonlat_to_merc(lon, lat)
        if not (self.mx_min <= x <= self.mx_max and self.my_min <= y <= self.my_max):
            return
        self._pending_labels.append({
            "kind": "water",
            "prio": 48,
            "anchor": (x, y),
            "pref_xy": (x, y),
            "pref_ha": "center",
            "pref_va": "center",
            "text": label,
            "fp": SERIF_FONT,
            "fs": max(10.8, fontsize * 1.10),
            "color": "#0369A1",
            "zorder": 22.5,
            "bbox_kw": dict(boxstyle="round,pad=0.14,rounding_size=0.10", facecolor=(0.95, 0.99, 1.0, 0.78), edgecolor="none", lw=0.0),
            "stroke_w": 0.0,
            "linespacing": 1.08,
            "rotation": rot,
        })

    def _draw_flag(self, ax, x: float, y: float, fw: float, fh: float, flag_type: str, zorder: int = 25):
        """
        v5.1 全阵营权威矢量图标绘制引擎：100% 调用数据库 icons_registry 渲染之超清透明 PNG，
        绝不手绘失真多边形，绝不压缩主轴 aspect，100% 保证字号不溢出、48星清晰、日军仅用军旗+日之丸机徽。
        """
        key = _ICON_ALIASES.get(flag_type, flag_type)
        rgba = _get_icon_rgba(key)
        prev_aspect = ax.get_aspect()

        if key in _ROUND_EMBLEMS:
            # 圆形航空队徽 / 机徽 / 军种徽：1:1 透明底居中贴合，不加矩形框
            ax.imshow(rgba, extent=(x, x + fw, y, y + fh), aspect=prev_aspect,
                      interpolation="lanczos", zorder=zorder + 0.3)
            return

        # 汪伪前期黄三角旗 (rng_pre43) 含顶部黄三角，高度按 420x330 原图比例自然向上延展
        if key == "rng_pre43":
            extra_h = fh * 0.36
            ax.add_patch(patches.Rectangle((x + fw * 0.04, y - fh * 0.05), fw, fh,
                                           facecolor="#0F172A", alpha=0.18, lw=0, zorder=zorder - 1))
            ax.imshow(rgba, extent=(x, x + fw, y, y + fh + extra_h), aspect=prev_aspect,
                      interpolation="lanczos", zorder=zorder + 0.25)
            return

        # 其余矩形国旗/军旗/臂章：柔光微阴影 + 矢量透明 PNG 满幅贴合 + 极细深灰压边
        ax.add_patch(patches.Rectangle((x + fw * 0.04, y - fh * 0.05), fw, fh,
                                       facecolor="#0F172A", alpha=0.18, lw=0, zorder=zorder - 1))
        ax.imshow(rgba, extent=(x, x + fw, y, y + fh), aspect=prev_aspect,
                  interpolation="lanczos", zorder=zorder + 0.25)
        ax.add_patch(patches.Rectangle((x, y), fw, fh, facecolor="none", edgecolor="#1E293B", lw=0.65, zorder=zorder + 0.5))

    def add_nato_unit(self, lon: float, lat: float, affiliation: str, echelon: str, branch: str,
                      label: str, sublabel: str = "", hq: bool = False, scale: float = 1.0,
                      label_pos: str = "right", flag: str = "", flags=None, target_pt=None,
                      sidebar_only: bool = False):
        """
        收集 NATO 单位规格：
          - 仅有确切历史驻地/精确目标点者 (sidebar_only=False) 进入 _pending_units 绘制于地图画布；
          - 无确切独立驻地之机动/小分队 (sidebar_only=True) 绝不在荒地臆造浮空兵标，完整收录至右侧纯文字【参战部队与指挥】栏！
        """
        cx, cy = lonlat_to_merc(lon, lat)
        alias = {
            "friend": "nra", "neutral": "ccp", "hostile": "jp", "puppet": "rng",
            "rng_wuse": "rng", "wuse": "rng", "weixin": "rng",
            "other": "third", "dao": "third", "militia": "third", "lk": "liankang",
        }
        aff = alias.get(affiliation, affiliation)
        palette = {
            "nra":           ("#7DD3FC", "#0B4F8A", "-"),    # 国军（含忠救军/军统/空军/税警/保安）：蓝矩形+国军军旗
            "ccp":           ("#FCA5A5", "#B91C1C", "-"),    # 共军：红矩形
            "liankang":      ("#7DD3FC", "#1E3A8A", "-"),    # 联抗(1940.10-1943.11)：蓝红双色矩形+国军旗+火炬臂章
            "liankang_post": ("#FCA5A5", "#B91C1C", "-"),    # 联抗(1943.12与国军决裂后-1944.10.10)：红矩形，去掉国军旗仅留火炬臂章
            "usaaf":         ("#A7F3D0", "#065F46", "-"),    # 美军陆航(坠机营救/空袭)：翠绿矩形+USAAF星翼徽
            "jp":            ("#FDE047", "#92400E", "-"),    # 日军：黄菱形
            "rng":           ("#FDE047", "#92400E", "-"),    # 伪军：与日军同色实线黄菱形，仅靠军旗区分
            "third":         ("#D8B4FE", "#6B21A8", "-"),    # 第三方道门/地方民团/盐枭/船工：紫方形，无旗
        }
        if aff not in palette:
            raise ValueError(f"Unsupported unit affiliation '{affiliation}' (resolved '{aff}') for unit '{label}'")

        auto_flag = {
            "nra": "nra", "ccp": "patch_n4a_1941",
            "liankang": "liankang_dual", "liankang_post": "patch_liankang",
            "usaaf": "usaaf",
            "jp": "ija", "rng": "rng_wuse" if affiliation in ("rng_wuse", "wuse", "weixin") else "rng_pre43",
            # v6.3 用户硬规范：没有专属旗帜的势力（民间道门/地方民团/盐枭等）统一用中华民国国旗代替！
            "third": "roc_nat",
        }[aff]
        if flags and isinstance(flags, (list, tuple)) and len(flags) > 0:
            flag_seq = list(flags)
        else:
            eff_flag = auto_flag if not flag else flag
            if eff_flag == "liankang_dual":
                flag_seq = ["nra", "patch_liankang"]
            elif eff_flag == "none":
                flag_seq = ["roc_nat"] if aff == "third" else []
            else:
                flag_seq = [eff_flag]

        # v5.1 规范化铁律：
        # 1) 日军陆海航无单独航空徽标：仅用「各自军种军旗 (ija/ijn) + 白边日之丸机徽 (jp_roundel)」；
        # 2) 敌后及空袭美军：强制采用「二战48星美国国旗 (us_ww2) + 军种徽 (patch_usaaf_hq) + 单位队徽 (14AF/20AF等)」。
        norm_seq = []
        for ft in flag_seq:
            if ft == "patch_ijaas":
                for x_f in ("ija", "jp_roundel"):
                    if x_f not in norm_seq:
                        norm_seq.append(x_f)
            elif ft == "patch_ijnas":
                for x_f in ("ijn", "jp_roundel"):
                    if x_f not in norm_seq:
                        norm_seq.append(x_f)
            else:
                rf = _ICON_ALIASES.get(ft, ft)
                if rf not in norm_seq:
                    norm_seq.append(rf)
        if aff == "usaaf":
            is_cacw_mix = any(f.startswith("patch_cacw") for f in norm_seq)
            if "us_ww2" not in norm_seq:
                norm_seq.insert(0, "us_ww2")
            # v6.0 严禁堆砌 4 节糖葫芦：仅当除国旗外没有任何具体航空队/SACO队徽时才补 1 枚 USAAF 总部徽
            has_specific_us = any(f in _ROUND_EMBLEMS and f != "patch_usaaf_hq" for f in norm_seq)
            if (not is_cacw_mix) and (not has_specific_us) and ("patch_usaaf_hq" not in norm_seq) and ("patch_saco" not in norm_seq):
                norm_seq.insert(1, "patch_usaaf_hq")
        flag_seq = norm_seq

        # 仅真正绘制在地图画布上的兵标立即登记底栏图例（防底栏出现图上找不到的空图例）；
        # sidebar_only 部队仍保留阵营旗元信息供战斗 vs. 托盘与长箭头匹配，实际绘出时再由绘制器登记底栏图例！
        is_special_air = (aff != "third") and any(f in _ROUND_EMBLEMS or f in ("us_ww2", "roc_nat") for f in flag_seq)
        if not sidebar_only:
            if is_special_air:
                bkey = "+".join(flag_seq)
                if not any(x[0] == bkey for x in self._present_air_badges):
                    if "patch_20af" in flag_seq:
                        blbl, bcol = "USAAF第20航空队(B-29)", "#065F46"
                    elif "patch_5af" in flag_seq and ("patch_43bg" in flag_seq or "patch_63bs" in flag_seq):
                        blbl, bcol = "USAAF 5AF 43BG/63BS", "#065F46"
                    elif "patch_5af" in flag_seq:
                        blbl, bcol = "USAAF第5航空队", "#065F46"
                    elif "patch_14af" in flag_seq and "patch_308bg" in flag_seq:
                        blbl, bcol = "USAAF 14AF(308BG)", "#065F46"
                    elif "patch_14af" in flag_seq and "patch_23fg" in flag_seq:
                        blbl, bcol = "USAAF 14AF 23FG", "#065F46"
                    elif "patch_14af" in flag_seq:
                        blbl, bcol = "USAAF第14航空队", "#065F46"
                    elif "patch_cacw_1bg" in flag_seq and "patch_cacw_3fg" in flag_seq:
                        blbl, bcol = "CACW 1BG/3FG", "#0B4F8A"
                    elif "patch_cacw_3fg_32fs" in flag_seq:
                        blbl, bcol = "CACW 3FG(32FS)", "#0B4F8A"
                    elif "patch_cacw_3fg_8fs" in flag_seq:
                        blbl, bcol = "CACW 3FG(8FS)", "#0B4F8A"
                    elif "patch_cacw_3fg" in flag_seq:
                        blbl, bcol = "CACW 3FG第3战斗大队", "#0B4F8A"
                    elif "patch_cacw_1bg" in flag_seq:
                        blbl, bcol = "CACW 1BG第1轰炸大队", "#0B4F8A"
                    elif "patch_cacw_5fg" in flag_seq:
                        blbl, bcol = "CACW 5FG第5战斗大队", "#0B4F8A"
                    elif "patch_cacw" in flag_seq:
                        blbl, bcol = "CACW中美混合团", "#0B4F8A"
                    elif "patch_saco" in flag_seq:
                        blbl, bcol = "SACO中美合作所", "#065F46"
                    elif "patch_rocn_ww2" in flag_seq:
                        blbl, bcol = "ROCN中华民国海军(二战双锚)", "#0B4F8A"
                    elif "rocaf_roundel" in flag_seq:
                        blbl, bcol = "ROCAF中华民国空军", "#0B4F8A"
                    elif "jp_roundel" in flag_seq and "ijn" in flag_seq:
                        blbl, bcol = "IJN日本海航助战", "#92400E"
                    elif "jp_roundel" in flag_seq:
                        blbl, bcol = "IJA日本陆航助战", "#92400E"
                    else:
                        blbl, bcol = "USAAF美军陆航", "#065F46"
                    self._present_air_badges.append((bkey, tuple(flag_seq), blbl, bcol))
            else:
                self._present_factions.add(aff)
                eff0 = flag_seq[0] if flag_seq else "none"
                if aff == "ccp":
                    for cf in flag_seq:
                        if cf and cf != "none":
                            norm_ccp = "patch_18ga" if cf == "8ra" else ("patch_n4a_1941" if cf == "n4a" else cf)
                            if norm_ccp not in self._present_ccp_flags:
                                self._present_ccp_flags.append(norm_ccp)
                elif aff == "jp" and eff0 in ("ija", "ijn"):
                    if eff0 not in self._present_jp_flags:
                        self._present_jp_flags.append(eff0)
                elif aff == "rng" and eff0 != "none":
                    norm_rng = "rng_wuse" if eff0 in ("rng_wuse", "wuse", "weixin") else ("rng_post43" if eff0 == "rng_post43" else "rng_pre43")
                    if norm_rng not in self._present_rng_flags:
                        self._present_rng_flags.append(norm_rng)

        t_merc = lonlat_to_merc(target_pt[0], target_pt[1]) if target_pt is not None else None
        unit_rec = {
            "orig_cx": cx, "orig_cy": cy,
            "cx": cx, "cy": cy,
            "target_merc": t_merc,
            "aff": aff, "palette": palette[aff],
            "echelon": echelon, "branch": branch,
            "label": label, "sublabel": sublabel,
            "hq": hq, "scale": scale,
            "label_pos": label_pos,
            "flag_seq": flag_seq,
            "sidebar_only": sidebar_only,
        }
        self._all_units_meta.append(unit_rec)
        if not sidebar_only:
            self._pending_units.append(unit_rec)

    def _compute_unit_extents(self, rec, eff_scale: float, flag_on_left: bool):
        """给定中心 (cx, cy)、缩放 eff_scale 及旗帜侧，精确返回 (lx, rx, by, ty, item_dims, u, half_w)。"""
        u = self.span_x * 0.0295 * eff_scale
        aff = rec["aff"]
        hq = rec["hq"]
        if aff in ("nra", "ccp", "liankang", "liankang_post", "usaaf"):
            w, h = u * 1.48, u * 0.98
            half_w = w / 2.0
            top_off = h / 2.0
            bot_off = h * 1.62 if hq else h / 2.0
        elif aff == "third":
            s = u * 1.18
            half_w = s / 2.0
            top_off = s / 2.0
            bot_off = s * 1.48 if hq else s / 2.0
        else:
            rw, rh = u * 0.96, u * 0.96
            half_w = rw
            top_off = rh
            bot_off = rh * 1.72 if hq else rh

        if rec["echelon"]:
            top_off = max(top_off, top_off + u * 0.66)

        lx_off, rx_off = half_w, half_w
        flag_seq = rec["flag_seq"]
        item_dims = []
        gap_f = u * (0.10 if len(flag_seq) <= 2 else 0.08)
        is_air_u = (
            rec.get("branch") == "air"
            or aff == "usaaf"
            or any(
                ft in ("rocaf_roundel", "jp_roundel", "patch_cacw", "patch_14af", "patch_20af", "patch_5af", "patch_usaaf_hq")
                or ft.startswith("patch_cacw")
                for ft in flag_seq
            )
        )
        if flag_seq:
            n_fl = len(flag_seq)
            fw_base = u * (1.24 if n_fl == 1 else (1.14 if n_fl == 2 else 1.00))
            fh_base = fw_base * 0.68
            for ft in flag_seq:
                if ft in _ROUND_EMBLEMS:
                    d_r = fh_base * 1.24
                    item_dims.append((ft, d_r, d_r))
                else:
                    item_dims.append((ft, fw_base, fh_base))
            fl_span = sum(d[1] for d in item_dims) + gap_f * (n_fl - 1)
            max_ih = max(d[2] for d in item_dims)
            if is_air_u:
                # v6.2 用户硬规范：空军单位的国旗/队徽/机徽一律水平居中放在兵种 icon 正下方！
                body_bot = (u * 0.98 * 0.50) if aff in ("nra", "ccp", "liankang", "liankang_post", "usaaf") else (
                    (u * 1.18 * 0.50) if aff == "third" else (u * 0.96)
                )
                lx_off = max(lx_off, fl_span * 0.50)
                rx_off = max(rx_off, fl_span * 0.50)
                bot_off = max(bot_off, body_bot + u * 0.16 + max_ih)
            else:
                if flag_on_left:
                    lx_off = max(lx_off, half_w + u * 0.14 + fl_span)
                else:
                    rx_off = max(rx_off, half_w + u * 0.14 + fl_span)
                for ft, iw, ih in item_dims:
                    extra_top = ih * 0.44 if ft in ("rng", "rng_pre43") else 0.0
                    bot_off = max(bot_off, ih * 0.50)
                    top_off = max(top_off, ih * 0.50 + extra_top)
        return lx_off, rx_off, bot_off, top_off, item_dims, u, half_w, gap_f

    def _layout_and_draw_units(self):
        """
        v4.4 全局兵标与多军旗自动避让求解器：
          1. 按单位密度温和自适应缩放，保留超大护眼观感；
          2. 自动翻转靠边/冲突军旗侧，并 100% 夹紧在安全内框内（彻底杜绝军旗切边 oob=0）；
          3. 对北针/比例尺及所有兵标之间运行物理松弛斥力，保证兵标与军旗两两 0 重叠；
          4. 若被挪离真实驻地较远，自动绘纤细定位虚引线指回真实坐标。
        """
        units = self._pending_units
        if not units:
            return
        n_u = len(units)
        density_scale = 1.0 if n_u <= 7 else (0.93 if n_u <= 10 else 0.86)

        # 安全内框（留足像素级边距，杜绝任何兵标/军旗/建制符碰触主图外框！）
        mx0 = self.mx_min + self.span_x * 0.012
        mx1 = self.mx_max - self.span_x * 0.012
        my0 = self.my_min + self.span_y * 0.015
        my1 = self.my_max - self.span_y * 0.015

        # 固定禁区：纳入北针、比例尺及全部已落位之城市/精确交战/轰炸/坠机点（彻底根绝兵标遮挡作战点！）
        fixed_obs = list(self._hard_data_boxes)

        # 初始化每个单位的当前位置、缩放；v5.6 铁律：全部单位旗帜/臂章/队徽 100% 统一固定在兵标正左侧（与底栏图例「左旗右标」严格一致，绝不随意左右乱翻！）
        states = []
        for rec in units:
            esc = rec["scale"] * density_scale
            fl_left = True
            lx, rx, bo, to, _, _, _, _ = self._compute_unit_extents(rec, esc, fl_left)
            init_cx = rec["orig_cx"]
            if init_cx - lx < mx0:
                init_cx = min(mx1 - rx, mx0 + lx + self.span_x * 0.004)
            elif init_cx + rx > mx1:
                init_cx = max(mx0 + lx, mx1 - rx - self.span_x * 0.004)
            states.append({
                "rec": rec,
                "cx": init_cx,
                "cy": rec["orig_cy"],
                "esc": esc,
                "fl_left": True,
            })

        def _box_of(st, pad=0.0):
            lx, rx, bo, to, _, _, _, _ = self._compute_unit_extents(st["rec"], st["esc"], st["fl_left"])
            return (st["cx"] - lx - pad, st["cy"] - bo - pad, st["cx"] + rx + pad, st["cy"] + to + pad)

        def _clamp_state(st):
            lx, rx, bo, to, _, _, _, _ = self._compute_unit_extents(st["rec"], st["esc"], st["fl_left"])
            if st["cx"] - lx < mx0:
                st["cx"] = mx0 + lx
            if st["cx"] + rx > mx1:
                st["cx"] = mx1 - rx
            if st["cy"] - bo < my0:
                st["cy"] = my0 + bo
            if st["cy"] + to > my1:
                st["cy"] = my1 - to

        def _ov_xy(b1, b2):
            ox = min(b1[2], b2[2]) - max(b1[0], b2[0])
            oy = min(b1[3], b2[3]) - max(b1[1], b2[1])
            return ox, oy

        # v6.2 底层疏朗原则「太密集就用指示线引导过去，不要抖挤在一起」：
        # 将单位间与单位-战场间强制呼吸留白放大至 4 倍，密集区自动向外疏散并用清晰指示线连回原地！
        unit_gap = self.span_x * 0.024
        obs_gap = self.span_x * 0.022
        for st in states:
            _clamp_state(st)

        # 迭代 120 轮大呼吸间距物理疏散松弛（密集区自动优雅拉开至开阔处并由引导线指回）
        for it in range(120):
            any_hit = False
            # 1) 与北针、比例尺、城市/交战点保持宽裕呼吸间距
            for st in states:
                b1 = _box_of(st, obs_gap)
                for fb in fixed_obs:
                    ox, oy = _ov_xy(b1, fb)
                    if ox > 0 and oy > 0:
                        any_hit = True
                        if ox < oy:
                            st["cx"] += (ox + obs_gap * 0.35) if ((b1[0] + b1[2]) >= (fb[0] + fb[2])) else -(ox + obs_gap * 0.35)
                        else:
                            st["cy"] += (oy + obs_gap * 0.35) if ((b1[1] + b1[3]) >= (fb[1] + fb[3])) else -(oy + obs_gap * 0.35)
                        _clamp_state(st)
                        b1 = _box_of(st, obs_gap)

            # 2) 单位彼此保持宽裕呼吸走廊，彻底告别扎堆抖挤成一坨！
            for i in range(n_u):
                for j in range(i + 1, n_u):
                    b1 = _box_of(states[i], unit_gap)
                    b2 = _box_of(states[j], unit_gap)
                    ox, oy = _ov_xy(b1, b2)
                    if ox > 0 and oy > 0:
                        any_hit = True
                        c1x, c1y = 0.5 * (b1[0] + b1[2]), 0.5 * (b1[1] + b1[3])
                        c2x, c2y = 0.5 * (b2[0] + b2[2]), 0.5 * (b2[1] + b2[3])
                        if ox < oy * 1.15:
                            sgn = -1.0 if c1x <= c2x else 1.0
                            shift = ox * 0.56 + unit_gap * 0.20
                            states[i]["cx"] += sgn * shift
                            states[j]["cx"] -= sgn * shift
                        else:
                            sgn = -1.0 if c1y <= c2y else 1.0
                            shift = oy * 0.56 + unit_gap * 0.20
                            states[i]["cy"] += sgn * shift
                            states[j]["cy"] -= sgn * shift
                        _clamp_state(states[i])
                        _clamp_state(states[j])

                        if it in (72, 96):
                            states[i]["esc"] = max(0.74, states[i]["esc"] * 0.92)
                            states[j]["esc"] = max(0.74, states[j]["esc"] * 0.92)
                            _clamp_state(states[i])
                            _clamp_state(states[j])
            if not any_hit:
                break

        # 正式绘制全部零碰撞单位
        ax = self.ax
        card_bg_map = {
            "nra":           (0.95, 0.98, 1.00, 0.94),
            "ccp":           (1.00, 0.96, 0.96, 0.94),
            "liankang":      (0.96, 0.97, 1.00, 0.95),
            "liankang_post": (1.00, 0.96, 0.96, 0.95),
            "usaaf":         (0.93, 1.00, 0.97, 0.95),
            "jp":            (1.00, 0.99, 0.92, 0.94),
            "rng":           (1.00, 0.99, 0.92, 0.94),
            "third":         (0.98, 0.95, 1.00, 0.94),
        }

        for st in states:
            rec = st["rec"]
            cx, cy = st["cx"], st["cy"]
            orig_cx, orig_cy = rec["orig_cx"], rec["orig_cy"]
            eff_scale = st["esc"]
            flag_on_left = st["fl_left"]
            aff = rec["aff"]
            fill, edge, ls = rec["palette"]
            hq = rec["hq"]
            branch = rec["branch"]
            echelon = rec["echelon"]
            flag_seq = rec["flag_seq"]
            label = rec["label"]
            sublabel = rec["sublabel"]
            label_pos = rec["label_pos"]

            lx_off, rx_off, bot_off, top_off, item_dims, u, half_w, gap_f = self._compute_unit_extents(rec, eff_scale, flag_on_left)
            w = u * 1.48
            h = u * 0.98

            # v5.3 克制优雅的部队位置引导线（绝不盲目抓取数十公里外陌生交战点！）：
            # 1) 若配置显式指定 target_merc（如空袭/坠机精确关联点），用中性浅灰细点线牵引；
            # 2) 若兵标因防碰撞松弛被推离原驻地较远，用中性浅灰细点线连回原地理锚点；
            # 全程采用中性石板灰细点线，与彩色北约作战箭头 100% 视觉分层，绝不混淆！
            link_pt = rec.get("target_merc")
            if link_pt is None:
                dist_moved = math.hypot(cx - orig_cx, cy - orig_cy)
                if dist_moved > u * 0.42 and (self.mx_min <= orig_cx <= self.mx_max and self.my_min <= orig_cy <= self.my_max):
                    link_pt = (orig_cx, orig_cy)
            if link_pt is not None and math.hypot(link_pt[0] - cx, link_pt[1] - cy) > u * 0.38:
                ax.plot([link_pt[0], cx], [link_pt[1], cy], color="#FFFFFF", lw=2.6, ls="-", alpha=0.72, zorder=19.0)
                ax.plot([link_pt[0], cx], [link_pt[1], cy], color="#475569", lw=1.25, ls=(0, (3.2, 2.4)), alpha=0.86, zorder=19.4)
                ax.scatter([link_pt[0]], [link_pt[1]], s=24, facecolor="#FFFFFF", edgecolor="#334155", lw=1.35, zorder=19.8)
                if "leader" not in self._present_lines:
                    self._present_lines.append("leader")

            # 优先加载 GitHub spatialillusions/milsymbol 正统 NATO APP-6D 矢量渲染 PNG 兵标！
            # v6.0 根治 HQ 臂章偏移 Bug：milsymbol 对 hq=True 将锚点定在左下角旗杆脚底，
            # 这里强制取同名 nohq 精灵的主体几何中心 (ax_nohq, ay_nohq) 对齐 (cx, cy)，
            # 让矩形/菱形主体严正居中、左下角旗杆自然下垂、左挂 1940 新四军臂章/军旗 100% 水平齐平绝不乱跳！
            ms_rgba, ms_meta, ms_nohq_meta = _get_milsymbol_sprite(aff, branch, echelon, hq)
            if ms_rgba is not None and ms_meta is not None:
                unit_px_scale = (u * 1.48) / 108.0 if aff in ("nra", "ccp", "liankang_post", "usaaf") else (
                    (u * 1.18) / 80.0 if aff == "third" else (u * 1.92) / 104.0
                )
                sw_d = ms_meta["w"] * unit_px_scale
                sh_d = ms_meta["h"] * unit_px_scale
                if hq:
                    if ms_nohq_meta is not None:
                        ax_px = ms_nohq_meta["ax"]
                        ay_px = ms_nohq_meta["ay"]
                    else:
                        ax_px = ms_meta["w"] * 0.50
                        ay_px = max(ms_meta["h"] - 112.68, ms_meta["h"] * 0.36)
                else:
                    ax_px = ms_meta["ax"]
                    ay_px = ms_meta["ay"]
                ax_d = ax_px * unit_px_scale
                ay_d = ay_px * unit_px_scale
                x0_ms = cx - ax_d
                x1_ms = x0_ms + sw_d
                y1_ms = cy + ay_d
                y0_ms = y1_ms - sh_d
                prev_aspect = ax.get_aspect()
                ax.imshow(ms_rgba, extent=(x0_ms, x1_ms, y0_ms, y1_ms), aspect=prev_aspect,
                          interpolation="lanczos", zorder=22.0)
                obs_x0, obs_x1 = min(cx - half_w, x0_ms), max(cx + half_w, x1_ms)
                obs_y0, obs_y1 = min(cy - bot_off, y0_ms), max(cy + top_off, y1_ms)
            else:
                sh_dx, sh_dy = u * 0.08, -u * 0.08
                if aff in ("nra", "ccp", "liankang_post", "usaaf"):
                    ax.add_patch(patches.Rectangle((cx - w / 2 + sh_dx, cy - h / 2 + sh_dy), w, h,
                                                   facecolor="#0F172A", alpha=0.20, lw=0, zorder=20))
                    ax.add_patch(patches.Rectangle((cx - w / 2, cy - h / 2), w, h, facecolor=fill, edgecolor=edge,
                                                   linewidth=1.85, linestyle=ls, zorder=21))
                    top_y, bot_y = cy + h / 2, cy - h / 2
                    bx, by = w / 2, h / 2
                    if hq:
                        ax.plot([cx - w / 2, cx - w / 2], [cy - h / 2, cy - h * 1.25], color=edge, lw=1.9, zorder=21)
                        bot_y = cy - h * 1.25
                elif aff == "liankang":
                    ax.add_patch(patches.Rectangle((cx - w / 2 + sh_dx, cy - h / 2 + sh_dy), w, h,
                                                   facecolor="#0F172A", alpha=0.20, lw=0, zorder=20))
                    ax.add_patch(patches.Rectangle((cx - w / 2, cy - h / 2), w / 2, h,
                                                   facecolor="#7DD3FC", edgecolor="none", zorder=21))
                    ax.add_patch(patches.Rectangle((cx, cy - h / 2), w / 2, h,
                                                   facecolor="#FCA5A5", edgecolor="none", zorder=21))
                    ax.add_patch(patches.Rectangle((cx - w / 2, cy - h / 2), w, h,
                                                   facecolor="none", edgecolor="#1E3A8A", linewidth=1.9, linestyle="-", zorder=21.5))
                    top_y, bot_y = cy + h / 2, cy - h / 2
                    bx, by = w / 2, h / 2
                    if hq:
                        ax.plot([cx - w / 2, cx - w / 2], [cy - h / 2, cy - h * 1.25], color=edge, lw=1.9, zorder=21)
                        bot_y = cy - h * 1.25
                elif aff == "third":
                    s = u * 1.18
                    ax.add_patch(patches.Rectangle((cx - s / 2 + sh_dx, cy - s / 2 + sh_dy), s, s,
                                                   facecolor="#0F172A", alpha=0.20, lw=0, zorder=20))
                    ax.add_patch(patches.Rectangle((cx - s / 2, cy - s / 2), s, s, facecolor=fill, edgecolor=edge,
                                                   linewidth=1.85, linestyle=ls, zorder=21))
                    top_y, bot_y = cy + s / 2, cy - s / 2
                    bx, by = s / 2, s / 2
                    if hq:
                        ax.plot([cx - s / 2, cx - s / 2], [cy - s / 2, cy - s * 1.15], color=edge, lw=1.9, zorder=21)
                        bot_y = cy - s * 1.15
                else:
                    rw, rh = u * 0.96, u * 0.96
                    pts_sh = [[cx + sh_dx, cy + rh + sh_dy], [cx + rw + sh_dx, cy + sh_dy],
                              [cx + sh_dx, cy - rh + sh_dy], [cx - rw + sh_dx, cy + sh_dy]]
                    ax.add_patch(patches.Polygon(pts_sh, facecolor="#0F172A", alpha=0.20, lw=0, zorder=20))
                    pts = [[cx, cy + rh], [cx + rw, cy], [cx, cy - rh], [cx - rw, cy]]
                    ax.add_patch(patches.Polygon(pts, facecolor=fill, edgecolor=edge, linewidth=1.85, linestyle=ls, zorder=21))
                    top_y, bot_y = cy + rh, cy - rh
                    bx, by = rw * 0.50, rh * 0.50
                    if hq:
                        ax.plot([cx - rw * 0.65, cx - rw * 0.65], [cy - rh * 0.35, cy - rh * 1.25], color=edge, lw=1.9, zorder=21)
                        bot_y = cy - rh * 1.25

                if branch == "infantry":
                    ax.plot([cx - bx, cx + bx], [cy - by, cy + by], color=edge, lw=1.3, zorder=22)
                    ax.plot([cx - bx, cx + bx], [cy + by, cy - by], color=edge, lw=1.3, zorder=22)
                elif branch == "artillery":
                    ax.add_patch(patches.Circle((cx, cy), radius=min(bx, by) * 0.36, facecolor=edge, edgecolor="none", zorder=22))
                elif branch == "armor":
                    ax.add_patch(patches.FancyBboxPatch((cx - bx * 0.62, cy - by * 0.36), bx * 1.24, by * 0.72,
                                                        boxstyle=f"round,pad=0,rounding_size={by * 0.35}",
                                                        facecolor="none", edgecolor=edge, lw=1.4, zorder=22))
                elif branch == "cavalry":
                    ax.plot([cx - bx, cx + bx], [cy - by, cy + by], color=edge, lw=1.4, zorder=22)
                elif branch == "airdefense":
                    ax.add_patch(patches.Arc((cx, cy - by * 0.85), bx * 1.65, by * 1.65, theta1=18, theta2=162, edgecolor=edge, lw=1.5, zorder=22))
                elif branch == "engineer":
                    ax.plot([cx - bx * 0.58, cx + bx * 0.58], [cy - by * 0.05, cy - by * 0.05], color=edge, lw=1.4, zorder=22)
                    for ex in (-bx * 0.58, 0.0, bx * 0.58):
                        ax.plot([cx + ex, cx + ex], [cy - by * 0.05, cy + by * 0.42], color=edge, lw=1.4, zorder=22)
                elif branch == "air":
                    ax.plot([cx - bx * 0.6, cx + bx * 0.6], [cy - by * 0.35, cy + by * 0.35], color=edge, lw=1.3, zorder=22)
                    ax.plot([cx - bx * 0.6, cx + bx * 0.6], [cy + by * 0.35, cy - by * 0.35], color=edge, lw=1.3, zorder=22)
                    ax.plot([cx - bx * 0.6, cx - bx * 0.6], [cy - by * 0.35, cy + by * 0.35], color=edge, lw=1.3, zorder=22)
                    ax.plot([cx + bx * 0.6, cx + bx * 0.6], [cy - by * 0.35, cy + by * 0.35], color=edge, lw=1.3, zorder=22)
                elif branch in ("naval", "navy"):
                    ax.plot([cx, cx], [cy - by * 0.55, cy + by * 0.52], color=edge, lw=1.5, zorder=22)
                    ax.plot([cx - bx * 0.35, cx + bx * 0.35], [cy + by * 0.28, cy + by * 0.28], color=edge, lw=1.4, zorder=22)
                    ax.add_patch(patches.Arc((cx, cy - by * 0.08), bx * 1.05, by * 0.95, theta1=200, theta2=340, edgecolor=edge, lw=1.5, zorder=22))
                elif branch == "guerrilla":
                    ax.plot([cx - bx, cx + bx], [cy - by, cy + by], color=edge, lw=1.2, zorder=22)
                    ax.plot([cx - bx, cx + bx], [cy + by, cy - by], color=edge, lw=1.2, zorder=22)
                    ax.plot([cx - bx * 0.7, cx + bx * 0.7], [cy - by * 0.58, cy - by * 0.58], color=edge, lw=1.35, zorder=22)

                ech_top = top_y
                if echelon:
                    ax.text(cx, top_y + u * 0.12, echelon, fontsize=12.0 * max(0.86, eff_scale), fontweight="bold",
                            color=edge, ha="center", va="bottom", zorder=23,
                            path_effects=[pe.withStroke(linewidth=3.2, foreground="white")])
                    ech_top = top_y + u * 0.66
                obs_x0, obs_x1 = cx - half_w, cx + half_w
                obs_y0, obs_y1 = bot_y, ech_top

            if flag_seq:
                n_fl = len(item_dims)
                fl_span = sum(d[1] for d in item_dims) + gap_f * (n_fl - 1)
                is_air_u = (
                    branch == "air"
                    or aff == "usaaf"
                    or any(
                        ft in ("rocaf_roundel", "jp_roundel", "patch_cacw", "patch_14af", "patch_20af", "patch_5af", "patch_usaaf_hq")
                        or ft.startswith("patch_cacw")
                        for ft in flag_seq
                    )
                )
                if is_air_u:
                    # v6.2 空军单位徽标水平居中置于兵种 icon 正下方
                    body_bot = (u * 0.98 * 0.50) if aff in ("nra", "ccp", "liankang", "liankang_post", "usaaf") else (
                        (u * 1.18 * 0.50) if aff == "third" else (u * 0.96)
                    )
                    max_ih = max(d[2] for d in item_dims)
                    y_top_row = cy - body_bot - u * 0.16
                    y_mid_row = y_top_row - max_ih * 0.50
                    ax.plot([cx, cx], [cy - body_bot, y_top_row], color="#475569", lw=0.95, zorder=20)
                    cur_fx = cx - fl_span * 0.50
                    for ft, iw, ih in item_dims:
                        fy = y_mid_row - ih * 0.50
                        self._draw_flag(ax, cur_fx, fy, iw, ih, ft, zorder=25)
                        obs_x0 = min(obs_x0, cur_fx)
                        obs_x1 = max(obs_x1, cur_fx + iw)
                        obs_y0 = min(obs_y0, fy)
                        obs_y1 = max(obs_y1, fy + ih)
                        cur_fx += iw + gap_f
                else:
                    if flag_on_left:
                        start_x = cx - half_w - u * 0.14 - fl_span
                        ax.plot([start_x + fl_span, cx - half_w], [cy, cy], color="#475569", lw=0.85, zorder=20)
                    else:
                        start_x = cx + half_w + u * 0.14
                        ax.plot([cx + half_w, start_x], [cy, cy], color="#475569", lw=0.85, zorder=20)
                    cur_fx = start_x
                    for ft, iw, ih in item_dims:
                        fy = cy - ih * 0.50
                        self._draw_flag(ax, cur_fx, fy, iw, ih, ft, zorder=25)
                        extra_top = ih * 0.44 if ft in ("rng", "rng_pre43") else 0.0
                        obs_x0 = min(obs_x0, cur_fx)
                        obs_x1 = max(obs_x1, cur_fx + iw)
                        obs_y0 = min(obs_y0, fy)
                        obs_y1 = max(obs_y1, fy + ih + extra_top)
                        cur_fx += iw + gap_f

            self._hard_data_boxes.append((obs_x0, obs_y0, obs_x1, obs_y1))
            self._unit_data_boxes.append((obs_x0, obs_y0, obs_x1, obs_y1))
            card_bg = card_bg_map.get(aff, (1, 1, 1, 0.94))
            # v7.0 地图去解说原则：兵标旁仅留极其清爽的单行精简番号（绝不放两行解说文字！），
            # 完整番号、指挥官与战果经过统一归入右侧独立纯文字战事纪要栏！
            short_u = _shorten_unit_label(label)
            gap = u * 0.28
            if label_pos == "right":
                lx, ly, ha, va = obs_x1 + gap, cy, "left", "center"
            elif label_pos == "left":
                lx, ly, ha, va = obs_x0 - gap, cy, "right", "center"
            elif label_pos == "bottom":
                lx, ly, ha, va = cx, obs_y0 - gap, "center", "top"
            else:
                lx, ly, ha, va = cx, obs_y1 + gap, "center", "bottom"

            self._pending_labels.append({
                "kind": "unit",
                "prio": 10,
                "anchor": (cx, cy),
                "unit_box": (obs_x0, obs_y0, obs_x1, obs_y1),
                "unit_gap": gap,
                "pref_pos": label_pos,
                "pref_xy": (lx, ly),
                "pref_ha": ha,
                "pref_va": va,
                "text": short_u,
                "fp": BOLD_FONT,
                "fs": 11.4 * max(0.90, eff_scale),
                "color": edge,
                "zorder": 27,
                "bbox_kw": dict(boxstyle="round,pad=0.22,rounding_size=0.16", facecolor=card_bg, edgecolor=edge, lw=1.25),
                "stroke_w": 0.0,
                "linespacing": 1.12,
            })

    def _draw_line_flag_badge(self, cx: float, cy: float, flag: str = "", flags=None,
                              border_color: str = "#64748B", scale_mult: float = 1.0):
        """在进攻线/行动路线上绘制清晰醒目的大号对应单位军旗/臂章/队徽托盘，并记入硬避让框杜绝文字遮挡。"""
        seq = list(flags) if (flags and isinstance(flags, (list, tuple))) else ([flag] if flag else [])
        if not seq:
            return None
        ax = self.ax
        # v6.1 遵循用户指令「在箭头的路线上放对应单位的logo，大一些没事」：大幅提升至醒目易辨尺寸
        fw_base = self.span_x * 0.0315 * scale_mult
        fh_base = fw_base * 0.68
        gap = self.span_x * 0.0040 * scale_mult
        dims = []
        for ft in seq[:2]:
            rf = _ICON_ALIASES.get(ft, ft)
            if rf in _ROUND_EMBLEMS:
                d = fh_base * 1.26
                dims.append((rf, d, d))
            else:
                dims.append((rf, fw_base, fh_base))
        if not dims:
            return None
        tot_w = sum(d[1] for d in dims) + gap * max(len(dims) - 1, 0)
        max_h = max(d[2] for d in dims)
        extra_top_max = max((ih * 0.36 if rf in ("rng", "rng_pre43") else 0.0) for rf, _, ih in dims)
        # 温和内收防触边
        pad_b = self.span_x * 0.016
        cx = max(self.mx_min + tot_w * 0.5 + pad_b, min(self.mx_max - tot_w * 0.5 - pad_b, cx))
        cy = max(self.my_min + max_h * 0.5 + pad_b, min(self.my_max - max_h * 0.5 - extra_top_max - pad_b, cy))
        # 洁白柔光圆角托盘 + 对应阵营色精致边框，醒目高级绝不脏乱
        pad_x = self.span_x * 0.0042 * scale_mult
        pad_y = self.span_x * 0.0036 * scale_mult
        px0 = cx - tot_w * 0.5 - pad_x
        py0 = cy - max_h * 0.5 - pad_y
        pw = tot_w + 2.0 * pad_x
        ph = max_h + extra_top_max + 2.0 * pad_y
        ax.add_patch(patches.FancyBboxPatch(
            (px0, py0), pw, ph,
            boxstyle=f"round,pad=0,rounding_size={self.span_x * 0.0042}",
            facecolor=(1, 1, 1, 0.94), edgecolor=border_color, lw=1.25, zorder=16.0
        ))
        cur_x = cx - tot_w * 0.5
        for rf, iw, ih in dims:
            fy = cy - max_h * 0.5 + (max_h - ih) * 0.5
            self._draw_flag(ax, cur_x, fy, iw, ih, rf, zorder=16.6)
            cur_x += iw + gap
        rect = (px0, py0, px0 + pw, py0 + ph)
        # 记入硬避让框（不记入 _unit_data_boxes），让文字标签自动错开大号路线 logo 绝不遮挡
        self._hard_data_boxes.append(rect)
        return rect

    def _draw_arrow_unit_badges(self):
        """
        v6.1 全量箭头路线单位 logo 自动挂载引擎：
          - 每一条进攻轴线、撤退线、航空突击轴线与行动路线，都在箭杆中段优选空位挂载大号对应参战单位的真实历史 logo；
          - 自动避让全部兵标、战斗圆徽、迷你参战旗及已挂箭标，确保零重叠、一眼看清「谁在沿这条路线行动」！
        """
        if not self._arrow_meta:
            return

        n4a_fl = next((f for f in self._present_ccp_flags if "n4a" in f), None)
        balu_fl = next((f for f in self._present_ccp_flags if any(k in f for k in ("balu", "18ga", "shanzong"))), None)
        ccp_default = n4a_fl or balu_fl or "patch_n4a_1941"
        rng_fl = self._present_rng_flags[0] if self._present_rng_flags else None
        jp_land = "ija" if "ija" in self._present_jp_flags else None
        jp_navy = "ijn" if "ijn" in self._present_jp_flags else None

        unit_pool = []
        for rec in (self._all_units_meta or self._pending_units):
            fseq = list(rec["flag_seq"])
            if not fseq:
                continue
            # 路线徽标精选最核心、最具辨识度的 1–2 枚（绝不堆 3–4 枚挡住路线）
            if any(f.startswith("patch_cacw") for f in fseq):
                spec = next((f for f in fseq if f.startswith("patch_cacw")), "patch_cacw")
                best_icons = ["roc_nat", spec]
            elif rec["aff"] == "usaaf":
                spec = next((f for f in reversed(fseq) if f in _ROUND_EMBLEMS and f != "patch_usaaf_hq"), None)
                best_icons = ["us_ww2", spec] if spec else ["us_ww2", "patch_usaaf_hq"]
            elif "jp_roundel" in fseq:
                best_icons = [fseq[0], "jp_roundel"]
            elif "patch_rocn_ww2" in fseq:
                best_icons = ["rocn_jack", "patch_rocn_ww2"]
            elif "rocaf_roundel" in fseq:
                best_icons = ["rocaf_roundel"]
            elif rec["aff"] == "liankang":
                best_icons = ["nra", "patch_liankang"]
            else:
                best_icons = [fseq[0]]
            unit_pool.append({
                "aff": rec["aff"],
                "pos": (rec["orig_cx"], rec["orig_cy"]),
                "fseq": fseq,
                "best": best_icons,
                "text": rec["label"] + " " + rec["sublabel"],
            })

        def _color_affs(c_hex: str):
            cu = (c_hex or "").upper()
            if cu in ("#B91C1C", "#DC2626", "#991B1B", "#EF4444"):
                return {"ccp", "liankang_post", "liankang"}
            if cu in ("#0B4F8A", "#1D4ED8", "#0369A1", "#1E3A8A", "#2563EB"):
                return {"nra", "liankang"}
            if cu in ("#065F46", "#047857", "#059669", "#15803D"):
                return {"usaaf"}
            if cu in ("#92400E", "#B45309", "#A16207", "#D97706", "#78350F"):
                return {"jp", "rng"}
            if cu in ("#6B21A8", "#7E22CE"):
                return {"third"}
            return set()

        def _pick_arrow_icons(am):
            """
            v6.3 严苛阵营色硬护栏（彻底杜绝跨阵营错旗如 117D 子串误判成日军 17D 挂旭日旗！）：
              - 严禁蓝色国军箭挂日军/共军/伪军旗；严禁红色共军箭挂国军/日伪旗；严禁棕黄日伪箭挂国军/共军旗！
              - 所有部队番号采用词边界 (?<!\\d) 匹配，杜绝子串撞车！
              - 无专属旗帜势力统一用中华民国国旗 roc_nat 代替！
            """
            c_affs = _color_affs(am.get("color", ""))
            lbl = str(am.get("label") or "")
            sx, sy = am["start"]
            ex, ey = am["end"]

            def _is_flag_compatible(fl_id: str) -> bool:
                if not c_affs:
                    return True
                rf = _ICON_ALIASES.get(fl_id, fl_id)
                if "nra" in c_affs:
                    return rf in ("nra", "roc_nat", "rocaf_roundel", "rocn_jack", "patch_rocn_ww2", "patch_liankang", "us_ww2") or rf.startswith("patch_cacw") or rf.startswith("patch_rocaf")
                if "ccp" in c_affs:
                    return rf.startswith("patch_n4a") or rf.startswith("patch_balu") or rf in ("patch_18ga", "patch_shanzong", "patch_liankang")
                if "usaaf" in c_affs:
                    return rf in ("us_ww2", "roc_nat", "patch_usaaf_hq", "patch_14af", "patch_20af", "patch_5af", "patch_saco", "patch_308bg", "patch_43bg", "patch_63bs", "patch_23fg") or rf.startswith("patch_cacw")
                if "jp" in c_affs or "rng" in c_affs:
                    return rf in ("ija", "ijn", "jp_roundel", "rng_wuse", "rng_pre43", "rng_post43", "rng")
                if "third" in c_affs:
                    return rf in ("roc_nat",)
                return True

            # 1) 若配置已显式指定 flags/flag 且与箭头阵营色完全兼容，直接采纳（最多 2 枚）
            if am.get("flags"):
                compat = [f for f in am["flags"] if _is_flag_compatible(f)]
                if compat:
                    return compat[:2]
            if am.get("flag") and _is_flag_compatible(am["flag"]):
                return [am["flag"]]

            # 2) 按箭头真实阵营色分区精准挑选（绝不跨阵营越界！）
            if "nra" in c_affs:
                if "CACW" in lbl:
                    for u in unit_pool:
                        if any(f.startswith("patch_cacw") for f in u["fseq"]):
                            return u["best"]
                    return ["roc_nat", "patch_cacw"]
                if "ROCAF" in lbl or _re_mod.search(r"(?<!\d)(4FG|5FG|23FS)(?!\d)", lbl):
                    return ["rocaf_roundel"]
                if "ROCN" in lbl or "海军" in lbl or "电雷" in lbl:
                    return ["rocn_jack", "patch_rocn_ww2"]
                if "联抗" in lbl:
                    for u in unit_pool:
                        if u["aff"] == "liankang":
                            return u["best"]
                    return ["nra", "patch_liankang"]
                return ["nra"]

            if "ccp" in c_affs:
                if "联抗" in lbl:
                    return ["patch_liankang"]
                if any(k in lbl for k in ("18GA", "5纵", "八路", "滨海", "山纵")):
                    for u in unit_pool:
                        if u["aff"] == "ccp" and any(any(k in f for k in ("balu", "18ga", "shanzong")) for f in u["fseq"]):
                            return u["best"]
                    if balu_fl:
                        return [balu_fl]
                for u in unit_pool:
                    if u["aff"] == "ccp" and any("n4a" in f for f in u["fseq"]):
                        return u["best"]
                return [ccp_default]

            if "usaaf" in c_affs:
                if "CACW" in lbl:
                    for u in unit_pool:
                        if any(f.startswith("patch_cacw") for f in u["fseq"]):
                            return u["best"]
                    return ["roc_nat", "patch_cacw"]
                if "14AF" in lbl or "308BG" in lbl:
                    for u in unit_pool:
                        if "patch_14af" in u["fseq"] or "patch_308bg" in u["fseq"]:
                            return u["best"]
                    return ["us_ww2", "patch_14af"]
                if "20AF" in lbl or "B-29" in lbl:
                    return ["us_ww2", "patch_20af"]
                if "5AF" in lbl or "43BG" in lbl or "63BS" in lbl:
                    return ["us_ww2", "patch_5af"]
                return ["us_ww2", "patch_usaaf_hq"]

            if "jp" in c_affs or "rng" in c_affs:
                if "建国号" in lbl or "起义" in lbl:
                    return [rng_fl or "rng_post43"]
                if any(k in lbl for k in ("海航", "海军", "IJN", "舰艇", "水机")):
                    if any("jp_roundel" in u["fseq"] and "ijn" in u["fseq"] for u in unit_pool):
                        return ["ijn", "jp_roundel"]
                    return ["ijn"]
                if any(k in lbl for k in ("5AA", "3FD", "陆航", "空袭", "轰炸")):
                    return ["ija", "jp_roundel"]
                has_jp_unit_kw = bool(_re_mod.search(
                    r"(IJA|日军|日伪|堀井|佐藤|三泽|山本|杉原|中田|扫荡|清乡|(?<!\d)(101D|13D|15D|17D|21D|64D|65D|12MBs|90MBs|60ibs|57ibs|51ibs|72B|54i|82i|83i|101i|149i|67i)(?!\d))",
                    lbl
                ))
                has_rng_kw = any(k in lbl for k in ("和平军", "维新", "维持会", "伪", "李长江", "孙良诚", "潘干臣", "徐继泰", "王清瀚", "马佑铭", "谷振之", "孔瑞五", "蔡鑫元", "吴漱泉"))
                if has_rng_kw and not has_jp_unit_kw:
                    if rng_fl:
                        return [rng_fl]
                if has_jp_unit_kw:
                    return [jp_land or "ija"]
                # 按最靠近箭尾起点的同阵营日/伪单位取旗
                same_ax = [u for u in unit_pool if u["aff"] in ("jp", "rng")]
                if same_ax:
                    best_u = min(
                        same_ax,
                        key=lambda u: min(
                            math.hypot(u["pos"][0] - sx, u["pos"][1] - sy),
                            math.hypot(u["pos"][0] - 0.5 * (sx + ex), u["pos"][1] - 0.5 * (sy + ey)) * 1.15,
                        ),
                    )
                    return best_u["best"]
                return [jp_land or jp_navy or rng_fl or "ija"]

            if "third" in c_affs:
                return ["roc_nat"]

            # 兜底：任何未归类/无专属旗势力用中华民国国旗代替
            return ["roc_nat"]

        placed_arrow_badges = []
        ab_pad = self.span_x * 0.0045
        avoid_base = [(b[0] - ab_pad, b[1] - ab_pad, b[2] + ab_pad, b[3] + ab_pad) for b in self._hard_data_boxes]
        for am in self._arrow_meta:
            cx_arr = am.get("cx")
            cy_arr = am.get("cy")
            if cx_arr is None or len(cx_arr) < 4:
                continue
            icons = _pick_arrow_icons(am)
            if not icons:
                continue
            # 计算箭身长度；极短箭头温和缩放至 0.84x 避免挡住箭尖
            arr_len = float(np.sum(np.hypot(np.diff(cx_arr), np.diff(cy_arr))))
            if arr_len < self.span_x * 0.032:
                continue
            sc_m = 1.0 if arr_len >= self.span_x * 0.14 else (0.90 if arr_len >= self.span_x * 0.085 else 0.78)
            est_w = self.span_x * (0.038 * len(icons[:2]) + 0.010) * sc_m
            est_h = self.span_x * 0.030 * sc_m

            # 沿箭杆 38%, 48%, 30%, 58%, 24%, 66% 等多点搜索与硬障碍（兵标/双剑/迷你旗/已挂箭标）零撞击的最佳锚位
            best_xy = None
            best_pen = 1e30
            all_avoid = avoid_base + placed_arrow_badges
            for frac in (0.38, 0.48, 0.30, 0.58, 0.24, 0.66, 0.18, 0.72):
                idx = max(1, min(len(cx_arr) - 2, int(frac * (len(cx_arr) - 1))))
                px, py = float(cx_arr[idx]), float(cy_arr[idx])
                cand_b = (px - est_w * 0.5, py - est_h * 0.5, px + est_w * 0.5, py + est_h * 0.5)
                pen = sum(_rect_intersect_area(cand_b, ab) for ab in all_avoid)
                # 稍微偏好 38%–45% 的箭杆黄金区
                pen += abs(frac - 0.40) * (self.span_x * 0.0005) ** 2
                if pen < best_pen:
                    best_pen = pen
                    best_xy = (px, py)
                if pen <= 1e-3:
                    break

            if best_xy is not None:
                r = self._draw_line_flag_badge(
                    best_xy[0], best_xy[1],
                    flags=icons,
                    border_color=am.get("color", "#64748B"),
                    scale_mult=sc_m,
                )
                if r is not None:
                    placed_arrow_badges.append(r)

    def _map_pixel_resolution(self) -> float:
        """真实地图主轴的 米/像素 分辨率（杜绝旧版硬编码 span_x/460 导致波浪与锯齿放大 3~7 倍）。"""
        W_map = self._layout[6]
        return self.span_x / max(W_map * 210.0, 800.0)

    def _draw_fm1022_paints(self, paints: list, color: str, main_lw: float = 2.45,
                            z_base: float = 11.8, fill_alpha: float = 0.0,
                            record_curves: bool = True, solid_axis: bool = False,
                            halo_pad: float = 2.4, respect_stroke_color: bool = False,
                            font_size: float = 11.5, skip_texts=None) -> bool:
        """
        将 @zaes/tactical-graphics (MIL-STD-2525E / FM 1-02.2 / APP-6(E)) 输出的纯平面 EPSG:3857 paints
        无损绘制到地图坐标轴上（正确支持 dashPx 虚线、双色 stroke.color、Polygon 填充与硬避让文本登记），
        并将全部加密线段样本写入 self._arrow_curves 供底层零重叠排版避让。
        """
        if not paints:
            return False
        ax = self.ax
        drew_any = False
        skip_texts = set(skip_texts or ())

        def _record_line(pts_xy):
            if not record_curves or len(pts_xy) < 2:
                return
            arr = np.asarray(pts_xy, dtype=float)
            xs_l, ys_l = arr[:, 0], arr[:, 1]
            seg = np.hypot(np.diff(xs_l), np.diff(ys_l))
            tot = float(np.sum(seg))
            if tot < 1e-6:
                return
            cum = np.concatenate([[0.0], np.cumsum(seg)])
            n_samp = max(12, min(140, int(tot / max(self.span_x * 0.008, 1.0))))
            ss = np.linspace(0.0, tot, n_samp)
            self._arrow_curves.append((np.interp(ss, cum, xs_l), np.interp(ss, cum, ys_l)))

        def _plot_one_line(coords, stroke_cfg, override_color=None, override_lw=None, no_white_halo=False):
            nonlocal drew_any
            if not coords or len(coords) < 2:
                return
            arr = np.asarray(coords, dtype=float)
            xs_l, ys_l = arr[:, 0], arr[:, 1]
            dash = None
            if isinstance(stroke_cfg, dict):
                dash = stroke_cfg.get("dashPx") or stroke_cfg.get("lineDash")
            ls_kw = (0, tuple(max(2.0, float(d) * 0.65) for d in dash)) if dash else "-"
            lw_use = override_lw if override_lw is not None else main_lw
            if override_color is not None:
                col_use = override_color
            elif respect_stroke_color and isinstance(stroke_cfg, dict) and stroke_cfg.get("color"):
                col_use = stroke_cfg["color"]
            else:
                col_use = color
            if not no_white_halo:
                ax.plot(xs_l, ys_l, color="#FFFFFF", lw=lw_use + halo_pad, linestyle="-",
                        alpha=0.92, solid_joinstyle="round", solid_capstyle="round", zorder=z_base)
            ax.plot(xs_l, ys_l, color=col_use, lw=lw_use, linestyle=ls_kw,
                    alpha=0.98, solid_joinstyle="round", solid_capstyle="round", zorder=z_base + 0.35)
            _record_line(coords)
            drew_any = True

        # v6.3 实心进攻轴线模式：找出最长的官方外轮廓折线直接填阵营实心主色 + 纯白外护边，
        # 内层 V 主攻双尖则用高对比纯白描在实心箭尖内，饱满大气又 100% 符合 FM 1-02.2 几何！
        longest_line = None
        if solid_axis or fill_alpha > 0.0:
            longest_len = -1.0
            for pt in paints:
                geom = pt.get("geometry") or {}
                gtype = geom.get("type")
                if gtype == "LineString":
                    cands = [geom.get("coordinates", [])]
                elif gtype == "MultiLineString":
                    cands = geom.get("coordinates", [])
                else:
                    cands = []
                for ln in cands:
                    if len(ln) >= 5:
                        a_ln = np.asarray(ln, dtype=float)
                        l_len = float(np.sum(np.hypot(np.diff(a_ln[:, 0]), np.diff(a_ln[:, 1]))))
                        if l_len > longest_len:
                            longest_len = l_len
                            longest_line = ln
            if longest_line is not None:
                if solid_axis:
                    # 洁白外护边 + 高饱和阵营同色实心填满
                    ax.add_patch(patches.Polygon(longest_line, closed=True, facecolor="none", edgecolor="#FFFFFF",
                                                 linewidth=4.2, joinstyle="miter", alpha=0.92, zorder=z_base - 0.1))
                    ax.add_patch(patches.Polygon(longest_line, closed=True, facecolor=color, edgecolor=color,
                                                 linewidth=1.2, joinstyle="miter", alpha=0.88, zorder=z_base + 0.2))
                    _record_line(longest_line)
                    drew_any = True
                else:
                    ax.add_patch(patches.Polygon(longest_line, closed=True, facecolor=color, edgecolor="none",
                                                 alpha=fill_alpha, zorder=z_base - 0.5))

        for pt in paints:
            geom = pt.get("geometry") or {}
            gtype = geom.get("type")
            coords = geom.get("coordinates")
            stroke_cfg = pt.get("stroke")
            text_cfg = pt.get("text")
            if gtype == "LineString" and coords:
                if solid_axis and coords is longest_line:
                    continue
                if solid_axis and len(coords) <= 4:
                    # 主攻轴线内层 V 双尖：高对比纯白实线压在实心箭尖内部
                    _plot_one_line(coords, stroke_cfg, override_color="#FFFFFF", override_lw=2.2, no_white_halo=True)
                else:
                    _plot_one_line(coords, stroke_cfg)
            elif gtype == "MultiLineString" and coords:
                for sub_ln in coords:
                    if solid_axis and sub_ln is longest_line:
                        continue
                    if solid_axis and len(sub_ln) <= 4:
                        _plot_one_line(sub_ln, stroke_cfg, override_color="#FFFFFF", override_lw=2.2, no_white_halo=True)
                    else:
                        _plot_one_line(sub_ln, stroke_cfg)
            elif gtype == "Polygon" and coords and len(coords) > 0:
                ring = coords[0]
                if len(ring) >= 3:
                    ax.add_patch(patches.Polygon(ring, closed=True, facecolor=color, edgecolor="#FFFFFF",
                                                 linewidth=1.6, alpha=0.88 if solid_axis else max(0.14, fill_alpha), zorder=z_base + 0.1))
                    if stroke_cfg and not solid_axis:
                        _plot_one_line(ring, stroke_cfg)
                    _record_line(ring)
                    drew_any = True
            elif gtype == "Point" and coords and isinstance(text_cfg, dict):
                txt = str(text_cfg.get("text") or "").strip()
                if txt and txt.upper() not in skip_texts:
                    rot_rad = float(text_cfg.get("rotation") or 0.0)
                    rot_deg = -math.degrees(rot_rad)
                    while rot_deg > 85.0:
                        rot_deg -= 180.0
                    while rot_deg < -85.0:
                        rot_deg += 180.0
                    ax.text(
                        float(coords[0]), float(coords[1]), txt,
                        fontsize=font_size, fontweight="bold", family="DejaVu Sans",
                        color=color, ha="center", va="center", rotation=rot_deg,
                        zorder=z_base + 1.1,
                        path_effects=[pe.withStroke(linewidth=4.0, foreground="#FFFFFF")],
                    )
                    r_pad = self.span_x * 0.0115
                    self._hard_data_boxes.append(
                        (float(coords[0]) - r_pad, float(coords[1]) - r_pad,
                         float(coords[0]) + r_pad, float(coords[1]) + r_pad)
                    )
                    drew_any = True
        return drew_any

    def add_arrow(self, pts_lonlat, color: str = "#B91C1C", kind: str = "main", label: str = "", label_offset=(0, 0),
                  flag: str = "", flags=None, force: bool = False):
        """
        v7.5 遵循零重叠纯净制图铁律（并支持 force=True 强制保留局部战斗关键短箭头）：
          - 凡路径跨度过短（大战役图 <14.5% 幅宽、小战斗图 <22% 幅宽）的碎箭头默认不硬画（传 force=True 可显式保留）；
          - 舒展清晰的跨区域机动箭头进入 _pending_arrows 统一执行零重叠分道绘制。
        """
        if self.map_id.startswith("map_ctrl_") or not pts_lonlat or len(pts_lonlat) < 2:
            return
        mpts = [lonlat_to_merc(p[0], p[1]) for p in pts_lonlat]
        plen = sum(math.hypot(mpts[i + 1][0] - mpts[i][0], mpts[i + 1][1] - mpts[i][1]) for i in range(len(mpts) - 1))
        min_ratio = 0.22 if self.map_id.startswith("map_m") else 0.145
        if (not force) and plen < self.span_x * min_ratio:
            if label:
                sk, d_s = _extract_date_info(label, self.map_year)
                self._chronicle_items.append({
                    "source": "city_note",
                    "sort_key": sk,
                    "date_str": d_s,
                    "raw_text": label,
                    "label_ref": None,
                })
            return
        self._pending_arrows.append({
            "pts_lonlat": list(pts_lonlat),
            "color": color,
            "kind": kind if kind in ("main", "support", "retreat", "air_raid") else "support",
            "label": label,
            "label_offset": label_offset,
            "flag": flag,
            "flags": list(flags) if (flags and isinstance(flags, (list, tuple))) else [],
        })

    def _layout_and_draw_arrows(self):
        """
        v6.2 底层硬红线「箭头严禁重叠」：全图箭头零重叠自动分道求解器 + 官方 FM 1-02.2 宽大箭尖绘制器！
          1. 构造全部箭头的初始光滑贝塞尔曲线，自动按起止点退让留白；
          2. 对所有并廊/往返/交叉紧贴的箭头对 (i, j) 施加平滑正弦法向对称拱起分道，迭代至彻底拉开绝不绞麻花；
          3. 对共享同一终点的多条箭头按入射角微距错开终点，绝不让大箭尖互相顶撞；
          4. 调用官方 FM 1-02.2 / APP-6(E) 引擎（宽大箭尖）或醒目大实心行动路线箭正式绘制，并登记元信息与防压线曲线。
        """
        if not self._pending_arrows:
            return
        ax = self.ax
        n_a = len(self._pending_arrows)
        curves = []
        raw_ends = []

        # Step 1: 构造每条箭头的初始 64 点光滑曲线并做基础起止端退让
        for rec in self._pending_arrows:
            pts = [lonlat_to_merc(lo, la) for lo, la in rec["pts_lonlat"]]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            t = np.linspace(0.0, 1.0, 64)
            if len(pts) == 2:
                cx = (1 - t) * xs[0] + t * xs[1]
                cy = (1 - t) * ys[0] + t * ys[1]
            elif len(pts) == 3:
                cx = (1 - t) ** 2 * xs[0] + 2 * (1 - t) * t * xs[1] + t ** 2 * xs[2]
                cy = (1 - t) ** 2 * ys[0] + 2 * (1 - t) * t * ys[1] + t ** 2 * ys[2]
            else:
                cx = (1 - t) ** 3 * xs[0] + 3 * (1 - t) ** 2 * t * xs[1] + 3 * (1 - t) * t ** 2 * xs[2] + t ** 3 * xs[3]
                cy = (1 - t) ** 3 * ys[0] + 3 * (1 - t) ** 2 * t * ys[1] + 3 * (1 - t) * t ** 2 * ys[2] + t ** 3 * ys[3]
            ds0 = np.hypot(np.diff(cx), np.diff(cy))
            cum0 = np.concatenate([[0.0], np.cumsum(ds0)])
            tot0 = float(cum0[-1]) if len(cum0) else 0.0
            raw_ends.append(((float(xs[0]), float(ys[0])), (float(xs[-1]), float(ys[-1]))))
            if tot0 < 1e-6:
                curves.append(None)
                continue
            trim_s = min(self.span_x * 0.017, tot0 * 0.13)
            trim_e = min(self.span_x * 0.026, tot0 * 0.18)
            if tot0 > (trim_s + trim_e) * 1.35:
                s_new = np.linspace(trim_s, tot0 - trim_e, len(cx))
                cx = np.interp(s_new, cum0, cx)
                cy = np.interp(s_new, cum0, cy)
            curves.append([cx, cy])

        # Step 2: 共享同一终点的多条箭头额外微距退让（防宽大箭尖在双剑圆徽边缘互相碰撞）
        for i in range(n_a):
            if curves[i] is None:
                continue
            shared_cnt = 0
            for j in range(n_a):
                if i != j and curves[j] is not None:
                    if math.hypot(raw_ends[i][1][0] - raw_ends[j][1][0], raw_ends[i][1][1] - raw_ends[j][1][1]) < self.span_x * 0.025:
                        shared_cnt += 1
            if shared_cnt > 0:
                cx, cy = curves[i]
                ds_c = np.hypot(np.diff(cx), np.diff(cy))
                cum_c = np.concatenate([[0.0], np.cumsum(ds_c)])
                tot_c = float(cum_c[-1])
                extra_e = min(self.span_x * 0.010, tot_c * 0.08)
                if tot_c > extra_e * 3.0:
                    sn = np.linspace(0.0, tot_c - extra_e, len(cx))
                    curves[i] = [np.interp(sn, cum_c, cx), np.interp(sn, cum_c, cy)]

        # Step 3: 全图箭头对称法向平滑分道（严格限幅单箭最大拱度 <= 0.14*弦长，绝不把短箭掰成马蹄铁/大便！）
        t_env = np.sin(np.linspace(0.0, math.pi, 64)) ** 1.05
        min_clear = self.span_x * 0.040
        pad_x_in = self.span_x * 0.026
        pad_y_in = self.span_y * 0.028
        orig_curves = [(c[0].copy(), c[1].copy()) if c is not None else None for c in curves]
        chord_lens = [
            float(math.hypot(c[0][-1] - c[0][0], c[1][-1] - c[1][0])) if c is not None else 0.0
            for c in curves
        ]
        cum_bow = [0.0] * n_a

        for _it in range(14):
            any_pushed = False
            for i in range(n_a):
                if curves[i] is None:
                    continue
                for j in range(i + 1, n_a):
                    if curves[j] is None:
                        continue
                    cix, ciy = curves[i]
                    cjx, cjy = curves[j]
                    pi_m = np.column_stack([cix[8:-8], ciy[8:-8]])
                    pj_m = np.column_stack([cjx[8:-8], cjy[8:-8]])
                    dmat = np.hypot(pi_m[:, None, 0] - pj_m[None, :, 0], pi_m[:, None, 1] - pj_m[None, :, 1])
                    min_d = float(np.min(dmat))
                    close_frac = float(np.mean(np.min(dmat, axis=1) < min_clear))
                    if min_d >= min_clear * 0.92 and close_frac < 0.14:
                        continue

                    vi_x, vi_y = float(cix[-1] - cix[0]), float(ciy[-1] - ciy[0])
                    li = math.hypot(vi_x, vi_y) or 1.0
                    ni_x, ni_y = -vi_y / li, vi_x / li

                    vj_x, vj_y = float(cjx[-1] - cjx[0]), float(cjy[-1] - cjy[0])
                    lj = math.hypot(vj_x, vj_y) or 1.0
                    nj_x, nj_y = -vj_y / lj, vj_x / lj

                    mid_i = np.array([float(cix[32]), float(ciy[32])])
                    mid_j = np.array([float(cjx[32]), float(cjy[32])])
                    diff_ij = mid_i - mid_j
                    proj = float(diff_ij[0] * ni_x + diff_ij[1] * ni_y)
                    sgn_i = 1.0 if proj >= 0.0 else -1.0
                    dot_n = ni_x * nj_x + ni_y * nj_y
                    sgn_j = -sgn_i if dot_n >= 0.0 else sgn_i

                    # 严格限幅每条箭头的总最大法向拱幅（短箭最多只微弧 14% 弦长，永不畸形！）
                    max_bow_i = min(self.span_x * 0.034, chord_lens[i] * 0.145)
                    max_bow_j = min(self.span_x * 0.034, chord_lens[j] * 0.145)
                    step_base = min(self.span_x * 0.012, max(self.span_x * 0.004, (min_clear - min_d) * 0.36))
                    push_i = max(0.0, min(step_base, max_bow_i - abs(cum_bow[i])))
                    push_j = max(0.0, min(step_base, max_bow_j - abs(cum_bow[j])))
                    if push_i < 1e-3 and push_j < 1e-3:
                        continue
                    cum_bow[i] += sgn_i * push_i
                    cum_bow[j] += sgn_j * push_j

                    ocix, ociy = orig_curves[i]
                    ocjx, ocjy = orig_curves[j]
                    cix_n = np.clip(ocix + ni_x * cum_bow[i] * t_env, self.mx_min + pad_x_in, self.mx_max - pad_x_in)
                    ciy_n = np.clip(ociy + ni_y * cum_bow[i] * t_env, self.my_min + pad_y_in, self.my_max - pad_y_in)
                    cjx_n = np.clip(ocjx + nj_x * cum_bow[j] * t_env, self.mx_min + pad_x_in, self.mx_max - pad_x_in)
                    cjy_n = np.clip(ocjy + nj_y * cum_bow[j] * t_env, self.my_min + pad_y_in, self.my_max - pad_y_in)
                    curves[i] = [cix_n, ciy_n]
                    curves[j] = [cjx_n, cjy_n]
                    any_pushed = True
            if not any_pushed:
                break

        def _draw_solid_wide_arrow(cx_a, cy_a, col_a: str, is_main: bool, tot_l: float, cum_a):
            """
            v7.0 精确无自交、100% 闭合纯净的实心阵营同色宽大进攻箭头（彻底消灭切弦假阴影与弯曲内折变大便！）：
              - 沿光滑中心线计算连续法向量，并按曲率自动限宽杜绝内折自交；
              - 洁白外护边 + 高饱和阵营实心填色（alpha=0.90）；
              - 主攻轴线在宽大实心箭尖内部精准叠加 FM 1-02.2 纯白内层 V 双尖，一眼区分主攻与助攻！
            """
            hw = min(self.span_x * (0.0080 if is_main else 0.0060), tot_l * (0.068 if is_main else 0.054))
            head_len = min(self.span_x * (0.036 if is_main else 0.030), tot_l * (0.31 if is_main else 0.27))
            head_hw = hw * (2.25 if is_main else 2.15)
            neck_s = max(tot_l * 0.45, tot_l - head_len)
            neck_i = max(3, min(len(cx_a) - 3, int(np.searchsorted(cum_a, neck_s))))

            tx = np.gradient(cx_a)
            ty = np.gradient(cy_a)
            tn = np.hypot(tx, ty)
            tn[tn < 1e-9] = 1.0
            ux, uy = tx / tn, ty / tn
            nx, ny = -uy, ux

            # 箭杆轻微前收窄（从 1.05*hw 优雅收至 0.90*hw），零内折自交
            frac = cum_a[:neck_i + 1] / max(neck_s, 1e-9)
            w_arr = hw * (1.06 - 0.16 * frac)
            lx_w = cx_a[:neck_i + 1] + nx[:neck_i + 1] * w_arr
            ly_w = cy_a[:neck_i + 1] + ny[:neck_i + 1] * w_arr
            rx_w = cx_a[:neck_i + 1] - nx[:neck_i + 1] * w_arr
            ry_w = cy_a[:neck_i + 1] - ny[:neck_i + 1] * w_arr

            # 精确箭尖方向向量（从颈部指向终点）
            dx_h = cx_a[-1] - cx_a[neck_i]
            dy_h = cy_a[-1] - cy_a[neck_i]
            dh = math.hypot(dx_h, dy_h) or 1.0
            ux_h, uy_h = dx_h / dh, dy_h / dh
            px_h, py_h = -uy_h, ux_h
            wing_l = (cx_a[neck_i] + px_h * head_hw, cy_a[neck_i] + py_h * head_hw)
            wing_r = (cx_a[neck_i] - px_h * head_hw, cy_a[neck_i] - py_h * head_hw)
            tip = (float(cx_a[-1]), float(cy_a[-1]))

            poly = (
                list(zip(lx_w, ly_w))
                + [wing_l, tip, wing_r]
                + list(zip(rx_w[::-1], ry_w[::-1]))
            )
            # 纯白外护边 + 高饱和阵营实心填满（100% 闭合纯净，绝无跨弦假阴影！）
            ax.add_patch(patches.Polygon(poly, closed=True, facecolor="none", edgecolor="#FFFFFF",
                                         linewidth=4.2, joinstyle="miter", alpha=0.94, zorder=11.4))
            ax.add_patch(patches.Polygon(poly, closed=True, facecolor=col_a, edgecolor=col_a,
                                         linewidth=1.1, joinstyle="miter", alpha=0.90, zorder=11.9))
            if is_main:
                # FM 1-02.2 Main Attack 标志性纯白内层 V 双尖（嵌于实心箭尖内部，高级极简！）
                in_tip = (tip[0] - ux_h * dh * 0.24, tip[1] - uy_h * dh * 0.24)
                in_wl = (cx_a[neck_i] + ux_h * dh * 0.14 + px_h * head_hw * 0.56,
                         cy_a[neck_i] + uy_h * dh * 0.14 + py_h * head_hw * 0.56)
                in_wr = (cx_a[neck_i] + ux_h * dh * 0.14 - px_h * head_hw * 0.56,
                         cy_a[neck_i] + uy_h * dh * 0.14 - py_h * head_hw * 0.56)
                ax.plot([in_wl[0], in_tip[0], in_wr[0]], [in_wl[1], in_tip[1], in_wr[1]],
                        color="#FFFFFF", lw=2.35, solid_joinstyle="miter", solid_capstyle="round", alpha=0.96, zorder=12.4)
            # 将左右两壁均记入防压线采样
            self._arrow_curves.append((lx_w, ly_w))
            self._arrow_curves.append((rx_w, ry_w))

        def _draw_solid_slim_arrow(cx_a, cy_a, col_a: str, lw_core: float = 4.0):
            """利落饱满的阵营同色实心单杆大箭头（用于短距对进、小战斗图与空战行动路线，绝不弯折扭结！）。"""
            ax.plot(cx_a[:-2], cy_a[:-2], color="#FFFFFF", lw=lw_core + 3.0, alpha=0.92, solid_capstyle="round", zorder=11.2)
            ax.plot(cx_a[:-2], cy_a[:-2], color=col_a, lw=lw_core, linestyle="-", alpha=0.98, solid_capstyle="round", zorder=12.0)
            ax.annotate("", xy=(cx_a[-1], cy_a[-1]), xytext=(cx_a[-4], cy_a[-4]),
                        arrowprops=dict(arrowstyle="-|>,head_length=1.55,head_width=1.00", facecolor=col_a, edgecolor="#FFFFFF", lw=1.15, shrinkA=0, shrinkB=0),
                        zorder=13.4)

        # Step 4: 正式渲染全部已分道零重叠、100% 实心阵营同色宽大箭头
        for idx_a, rec in enumerate(self._pending_arrows):
            if curves[idx_a] is None:
                continue
            cx, cy = curves[idx_a]
            color = rec["color"]
            norm_kind = rec["kind"]
            label = rec["label"]
            label_offset = rec["label_offset"]
            flag = rec["flag"]
            flags = rec["flags"]
            orig_s, orig_e = raw_ends[idx_a]

            ds = np.hypot(np.diff(cx), np.diff(cy))
            cum_s = np.concatenate([[0.0], np.cumsum(ds)])
            total_len = float(cum_s[-1]) if len(cum_s) else 1.0

            sample_s = np.linspace(0.0, total_len, 5)
            sx_m = np.interp(sample_s, cum_s, cx)
            sy_m = np.interp(sample_s, cum_s, cy)
            ll_start_to_end = [list(merc_to_lonlat(float(mx), float(my))) for mx, my in zip(sx_m, sy_m)]
            ll_tip_to_tail = list(reversed(ll_start_to_end))
            ll_3_tip_to_tail = [ll_tip_to_tail[0], ll_tip_to_tail[2], ll_tip_to_tail[-1]]

            is_short = total_len < self.span_x * 0.145

            if (not self.is_major_campaign and norm_kind in ("main", "support")) or (is_short and norm_kind in ("main", "support")):
                legend_key = "route" if not self.is_major_campaign else norm_kind
                if legend_key not in self._present_lines:
                    self._present_lines.append(legend_key)
                _draw_solid_slim_arrow(cx, cy, color, lw_core=4.2 if norm_kind == "main" else 3.8)
            elif norm_kind == "main":
                if "main" not in self._present_lines:
                    self._present_lines.append("main")
                _draw_solid_wide_arrow(cx, cy, color, is_main=True, tot_l=total_len, cum_a=cum_s)
            elif norm_kind == "support":
                if "support" not in self._present_lines:
                    self._present_lines.append("support")
                _draw_solid_wide_arrow(cx, cy, color, is_main=False, tot_l=total_len, cum_a=cum_s)
            elif norm_kind == "air_raid":
                if "air_raid" not in self._present_lines:
                    self._present_lines.append("air_raid")
                mid_i = len(cx) // 2
                s_mid = cum_s[mid_i]
                tw_len = min(self.span_x * 0.022, total_len * 0.18)
                tw_amp = min(self.span_x * 0.0115, tw_len * 0.62)
                if total_len > tw_len * 2.6:
                    i1 = max(2, int(np.searchsorted(cum_s, s_mid - tw_len)))
                    i2 = min(len(cx) - 3, int(np.searchsorted(cum_s, s_mid + tw_len)))
                    ux_m, uy_m = cx[i2] - cx[i1], cy[i2] - cy[i1]
                    ul_m = math.hypot(ux_m, uy_m) or 1.0
                    ux_m, uy_m = ux_m / ul_m, uy_m / ul_m
                    nx_m, ny_m = -uy_m, ux_m
                    p_a = (cx[i1] + ux_m * ul_m * 0.36 + nx_m * tw_amp, cy[i1] + uy_m * ul_m * 0.36 + ny_m * tw_amp)
                    p_b = (cx[i1] + ux_m * ul_m * 0.64 - nx_m * tw_amp, cy[i1] + uy_m * ul_m * 0.64 - ny_m * tw_amp)
                    ax_x = np.concatenate([cx[:i1 + 1], [p_a[0], p_b[0]], cx[i2:]])
                    ax_y = np.concatenate([cy[:i1 + 1], [p_a[1], p_b[1]], cy[i2:]])
                else:
                    ax_x, ax_y = cx, cy
                _draw_solid_slim_arrow(ax_x, ax_y, color, lw_core=4.1)
            elif norm_kind == "retreat":
                if "retreat" not in self._present_lines:
                    self._present_lines.append("retreat")
                paints = _fm1022_paint("Withdraw", ll_3_tip_to_tail, self.span_x / 380.0)
                drew = self._draw_fm1022_paints(paints, color=color, main_lw=3.2, z_base=11.6, fill_alpha=0.0)
                if drew:
                    ax.annotate("", xy=(cx[-1], cy[-1]), xytext=(cx[-4], cy[-4]),
                                arrowprops=dict(arrowstyle="-|>,head_length=1.48,head_width=0.96", facecolor=color, edgecolor="#FFFFFF", lw=1.10, shrinkA=0, shrinkB=0),
                                zorder=13.2)
                else:
                    _draw_solid_slim_arrow(cx, cy, color, lw_core=3.6)

            self._arrow_curves.append((cx, cy))
            self._arrow_meta.append({
                "start": orig_s,
                "end": orig_e,
                "cx": cx,
                "cy": cy,
                "color": color,
                "kind": norm_kind,
                "label": label,
                "flag": flag,
                "flags": flags,
            })
            if label:
                # v7.0 地图去解说：箭头上只标注极其清爽的「序号 + 日期」小胶囊，完整行动解说收进右侧纯文字战事纪要栏！
                mid = len(cx) // 2
                px = cx[mid] + self.span_x * label_offset[0]
                py = cy[mid] + self.span_x * label_offset[1]
                sk, d_s = _extract_date_info(label, self.map_year)
                arr_lbl_rec = {
                    "kind": "arrow",
                    "prio": 20,
                    "anchor": (cx[mid], cy[mid]),
                    "curve": (cx, cy),
                    "pref_xy": (px, py),
                    "pref_ha": "center",
                    "pref_va": "center",
                    "text": d_s or label[:10],
                    "fp": BOLD_FONT,
                    "fs": 10.6,
                    "color": color,
                    "zorder": 26.8,
                    "bbox_kw": dict(boxstyle="round,pad=0.18,rounding_size=0.14", facecolor=(1, 1, 1, 0.94), edgecolor=color, lw=1.10),
                    "stroke_w": 0.0,
                    "linespacing": 1.10,
                }
                self._pending_labels.append(arr_lbl_rec)
                self._chronicle_items.append({
                    "source": "arrow",
                    "sort_key": sk,
                    "date_str": d_s,
                    "raw_text": label,
                    "label_ref": arr_lbl_rec,
                })

    def add_tactical_line(self, pts_lonlat, kind: str = "defense", color: str = "#0B4F8A",
                          side: int = 1, label: str = "", label_offset=(0.0, 0.0),
                          flag: str = "", flags=None, **extra_opts):
        """
        v7.5 严苛北约 FM 1-02.2 / APP-6(E) 延迟联合求解战术曲线接口：
          - 'defense'  : 离心 Catmull-Rom 光滑样条 + 真实分辨率官方 FLOT / LineOfContact / FortifiedLine 波浪防线 + 守方纵深微晕；
          - 'block'    : 官方 TacticalBlock（正交「T」形阻击线 + 居中 'B' 断口），支持 lock_arrow_idx 在分道后毫米级正交锁定真实箭尖；
          - 'encircle' : 遏制/反包围口袋（官方 Contain 向心直齿弧 + 圆标 'C'，全闭合则调官方 Encirclement）；
          - 'barrier'  : 官方 ObstacleLine（真实像素分辨率光滑连续三角锯齿障碍/封锁线 + 高对比白护边）。
        """
        if not pts_lonlat:
            return
        self._pending_tactical_lines.append({
            "pts_lonlat": list(pts_lonlat),
            "kind": str(kind),
            "color": color,
            "side": int(side or 1),
            "label": label,
            "label_offset": label_offset,
            "flag": flag,
            "flags": list(flags) if (flags and isinstance(flags, (list, tuple))) else [],
            "opts": dict(extra_opts),
        })

    def _resolve_blocks_from_rendered_arrows(self):
        """对设置了 lock_arrow_idx 的阻击线，在箭头分道完成后直接读取真实箭尖与末端切线毫米级正交锁定。"""
        for tl in self._pending_tactical_lines:
            if tl["kind"] != "block":
                continue
            opts = tl["opts"]
            a_idx = opts.get("lock_arrow_idx", None)
            if a_idx is None or not (0 <= a_idx < len(self._arrow_meta)):
                continue
            meta = self._arrow_meta[a_idx]
            cx, cy = meta["cx"], meta["cy"]
            if len(cx) < 6:
                continue
            dx = float(cx[-1] - cx[-6])
            dy = float(cy[-1] - cy[-6])
            dl = math.hypot(dx, dy) or 1.0
            ux_e, uy_e = dx / dl, dy / dl
            gap = self.span_x * float(opts.get("tip_gap_frac", 0.0115))
            opts["_resolved_block"] = {
                "center_xy": (float(cx[-1]) + ux_e * gap, float(cy[-1]) + uy_e * gap),
                "u_enemy_to_def": (ux_e, uy_e),
            }

    def _render_tactical_lines(self, phase: str):
        """按 phase ('under' 先绘防线/包围/封锁；'over' 箭尖正交锁定后绘阻击线) 执行严苛北约 FM 1-02.2 渲染。"""
        if not self._pending_tactical_lines:
            return
        base_res = self._map_pixel_resolution()
        for tl in self._pending_tactical_lines:
            kind = tl["kind"]
            if phase == "under" and kind == "block":
                continue
            if phase == "over" and kind != "block":
                continue

            pts_ll = tl["pts_lonlat"]
            color = tl["color"]
            side = tl["side"]
            flag = tl["flag"]
            flags = tl["flags"]
            opts = tl["opts"]

            if kind not in self._tactical_curve_legend_kinds:
                self._tactical_curve_legend_kinds.append(kind)
            if kind == "barrier" and "barrier" in self._present_lines:
                self._present_lines.remove("barrier")

            mid_badge_xy = None

            if kind == "defense":
                if len(pts_ll) < 2:
                    continue
                mpts = np.array([lonlat_to_merc(lo, la) for lo, la in pts_ll], dtype=float)
                smooth_m = _centripetal_catmull_rom(mpts, closed=False, samples_per_seg=32)
                xs, ys, cum_s, tot, ux, uy, nx, ny = _resample_polyline(smooth_m, n_pts=200)
                if tot < 1e-3:
                    continue
                # 守方纵深侧柔和淡带（一眼区分敌我方向，不遮底图）
                if opts.get("depth_band", True):
                    fnx, fny = -nx * side, -ny * side
                    bw = self.span_x * float(opts.get("depth_band_frac", 0.015))
                    band_poly = list(zip(xs, ys)) + list(zip((xs + fnx * bw)[::-1], (ys + fny * bw)[::-1]))
                    self.ax.add_patch(patches.Polygon(band_poly, closed=True, facecolor=color, edgecolor="none", alpha=0.14, zorder=9.1))
                n_ctrl = max(12, min(26, int(round(tot / (self.span_x * 0.038)))))
                s_c = np.linspace(0.0, tot, n_ctrl)
                c_xs = np.interp(s_c, cum_s, xs)
                c_ys = np.interp(s_c, cum_s, ys)
                if side < 0:
                    c_xs, c_ys = c_xs[::-1], c_ys[::-1]
                c_ll = [list(merc_to_lonlat(float(x), float(y))) for x, y in zip(c_xs, c_ys)]
                g_name = opts.get("nato_graphic", "ForwardLineOfOwnTroops")
                res_scale = float(opts.get("res_scale", 1.75))
                paints = _fm1022_paint(
                    g_name, c_ll, base_res * res_scale,
                    geom_type="LineString", hide_text=bool(opts.get("hide_nato_text", True)),
                )
                drew = self._draw_fm1022_paints(
                    paints, color=color, main_lw=float(opts.get("lw", 3.10)),
                    z_base=9.7, fill_alpha=0.0, halo_pad=3.0,
                    respect_stroke_color=(g_name == "LineOfContact"), font_size=9.5,
                )
                if not drew:
                    self.ax.plot(xs, ys, color="#FFFFFF", lw=5.8, alpha=0.90, zorder=9.4)
                    self.ax.plot(xs, ys, color=color, lw=3.0, zorder=9.8)
                    self._arrow_curves.append((xs, ys))
                mid_badge_xy = (float(xs[len(xs) // 2]), float(ys[len(ys) // 2]))

            elif kind == "block":
                resolved = opts.get("_resolved_block")
                if resolved is not None:
                    c_xy = resolved["center_xy"]
                    u_e = resolved["u_enemy_to_def"]
                else:
                    if len(pts_ll) < 2:
                        continue
                    mpts = np.array([lonlat_to_merc(lo, la) for lo, la in pts_ll], dtype=float)
                    p0, p1 = mpts[0], mpts[-1]
                    c_xy = (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
                    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
                    dl = math.hypot(dx, dy) or 1.0
                    u_e = (-(-dy / dl) * side, -(dx / dl) * side)
                ux_e, uy_e = u_e
                px_n, py_n = -uy_e, ux_e
                half_span = self.span_x * float(opts.get("half_span_frac", 0.050))
                stem_len = self.span_x * float(opts.get("stem_frac", 0.044))
                p_left = (c_xy[0] - px_n * half_span, c_xy[1] - py_n * half_span)
                p_right = (c_xy[0] + px_n * half_span, c_xy[1] + py_n * half_span)
                p_tail = (c_xy[0] + ux_e * stem_len, c_xy[1] + uy_e * stem_len)
                c_ll = [list(merc_to_lonlat(*p_left)), list(merc_to_lonlat(*p_right)), list(merc_to_lonlat(*p_tail))]
                paints = _fm1022_paint("TacticalBlock", c_ll, base_res * float(opts.get("res_scale", 1.75)), geom_type="LineString")
                drew = self._draw_fm1022_paints(paints, color=color, main_lw=3.35, z_base=13.5, fill_alpha=0.0, halo_pad=3.2, font_size=11.5)
                if not drew:
                    self.ax.plot([p_left[0], p_right[0]], [p_left[1], p_right[1]], color="#FFFFFF", lw=6.2, alpha=0.92, zorder=13.3)
                    self.ax.plot([p_left[0], p_right[0]], [p_left[1], p_right[1]], color=color, lw=3.2, zorder=13.7)
                    self.ax.plot([c_xy[0], p_tail[0]], [c_xy[1], p_tail[1]], color="#FFFFFF", lw=5.8, alpha=0.92, zorder=13.3)
                    self.ax.plot([c_xy[0], p_tail[0]], [c_xy[1], p_tail[1]], color=color, lw=3.0, zorder=13.7)
                    self._arrow_curves.append((np.array([p_left[0], p_right[0]]), np.array([p_left[1], p_right[1]])))
                mid_badge_xy = c_xy

            elif kind == "encircle":
                if len(pts_ll) == 2 and pts_ll[1][0] < 5.0 and pts_ll[1][1] < 5.0:
                    cx_m, cy_m = lonlat_to_merc(pts_ll[0][0], pts_ll[0][1])
                    rx_m = abs(lonlat_to_merc(pts_ll[0][0] + pts_ll[1][0], pts_ll[0][1])[0] - cx_m)
                    ry_m = abs(lonlat_to_merc(pts_ll[0][0], pts_ll[0][1] + (pts_ll[1][1] or pts_ll[1][0]))[1] - cy_m)
                else:
                    mpts = np.array([lonlat_to_merc(lo, la) for lo, la in pts_ll], dtype=float)
                    cx_m, cy_m = float(np.mean(mpts[:, 0])), float(np.mean(mpts[:, 1]))
                    rx_m = max(self.span_x * 0.04, float(np.max(np.abs(mpts[:, 0] - cx_m))))
                    ry_m = max(self.span_x * 0.04, float(np.max(np.abs(mpts[:, 1] - cy_m))))
                deg_s = float(opts.get("deg_start", 0.0))
                deg_e = float(opts.get("deg_end", 360.0))
                tilt_d = float(opts.get("tilt_deg", 0.0))
                if abs(deg_e - deg_s) < 350.0:
                    # 严格北约 Contain 遏制/半包围弧（光滑实弧 + 等距向内直齿 + 两端合拢箭头 + 圆标 'C'）
                    arc_pts = _build_arc_points(cx_m, cy_m, rx_m, ry_m, deg_s, deg_e, n=128, tilt_deg=tilt_d)
                    xs, ys, cum_s, tot, ux, uy, nx, ny = _resample_polyline(arc_pts, n_pts=140)
                    mid_i = len(xs) // 2
                    to_c = np.array([cx_m - xs[mid_i], cy_m - ys[mid_i]])
                    in_sign = 1.0 if (to_c[0] * nx[mid_i] + to_c[1] * ny[mid_i]) >= 0 else -1.0
                    inx, iny = nx * in_sign, ny * in_sign
                    self.ax.plot(xs, ys, color="#FFFFFF", lw=5.8, solid_capstyle="round", alpha=0.92, zorder=9.65)
                    self.ax.plot(xs, ys, color=color, lw=2.95, solid_capstyle="round", alpha=0.98, zorder=10.1)
                    n_teeth = int(opts.get("n_teeth", 13))
                    for sw in np.linspace(tot * 0.06, tot * 0.94, n_teeth):
                        idx = int(np.clip(np.searchsorted(cum_s, sw), 1, len(xs) - 2))
                        px, py = xs[idx], ys[idx]
                        qx, qy = px + inx[idx] * self.span_x * 0.011, py + iny[idx] * self.span_x * 0.011
                        self.ax.plot([px, qx], [py, qy], color="#FFFFFF", lw=4.2, alpha=0.90, zorder=9.6)
                        self.ax.plot([px, qx], [py, qy], color=color, lw=2.1, alpha=0.98, zorder=10.15)
                    for end_idx, dir_s in ((0, -1.0), (len(xs) - 1, 1.0)):
                        tip_p = (xs[end_idx], ys[end_idx])
                        tx_e, ty_e = ux[end_idx] * dir_s, uy[end_idx] * dir_s
                        tail_p = (tip_p[0] - tx_e * self.span_x * 0.015, tip_p[1] - ty_e * self.span_x * 0.015)
                        self.ax.annotate(
                            "", xy=tip_p, xytext=tail_p,
                            arrowprops=dict(arrowstyle="->,head_length=0.75,head_width=0.52", color=color, lw=2.5, shrinkA=0, shrinkB=0),
                            zorder=10.8,
                        )
                    cm_x = xs[mid_i] - inx[mid_i] * self.span_x * 0.013
                    cm_y = ys[mid_i] - iny[mid_i] * self.span_x * 0.013
                    self.ax.text(
                        cm_x, cm_y, "C", fontsize=10.2, fontweight="bold", family="DejaVu Sans",
                        color=color, ha="center", va="center", zorder=11.4,
                        bbox=dict(boxstyle="circle,pad=0.14", facecolor="#FFFFFF", edgecolor=color, lw=1.25, alpha=0.96),
                    )
                    r_hc = self.span_x * 0.012
                    self._hard_data_boxes.append((cm_x - r_hc, cm_y - r_hc, cm_x + r_hc, cm_y + r_hc))
                    self._arrow_curves.append((xs, ys))
                    mid_badge_xy = (float(xs[mid_i]), float(ys[mid_i]))
                else:
                    ring_m = _build_arc_points(cx_m, cy_m, rx_m, ry_m, 0.0, 360.0, n=36, tilt_deg=tilt_d)
                    ring_ll = [[list(merc_to_lonlat(float(x), float(y))) for x, y in ring_m]]
                    paints = _fm1022_paint("Encirclement", ring_ll, base_res * 1.65, geom_type="Polygon")
                    drew = self._draw_fm1022_paints(paints, color=color, main_lw=2.85, z_base=10.0, fill_alpha=0.06, halo_pad=2.8)
                    if not drew:
                        self.ax.plot(ring_m[:, 0], ring_m[:, 1], color="#FFFFFF", lw=5.4, alpha=0.90, zorder=9.6)
                        self.ax.plot(ring_m[:, 0], ring_m[:, 1], color=color, lw=2.8, linestyle="--", zorder=10.0)
                        self._arrow_curves.append((ring_m[:, 0], ring_m[:, 1]))
                    mid_badge_xy = (cx_m, cy_m + ry_m)

            elif kind == "barrier":
                if len(pts_ll) < 2:
                    continue
                mpts = np.array([lonlat_to_merc(lo, la) for lo, la in pts_ll], dtype=float)
                smooth_m = _centripetal_catmull_rom(mpts, closed=False, samples_per_seg=20)
                xs, ys, cum_s, tot, ux, uy, nx, ny = _resample_polyline(smooth_m, n_pts=80)
                if tot < 1e-3:
                    continue
                c_ll = [list(merc_to_lonlat(float(x), float(y))) for x, y in zip(xs[::4], ys[::4])]
                end_ll = list(merc_to_lonlat(float(xs[-1]), float(ys[-1])))
                if end_ll != c_ll[-1]:
                    c_ll.append(end_ll)
                paints = _fm1022_paint("ObstacleLine", c_ll, base_res * float(opts.get("res_scale", 1.85)), geom_type="LineString", hide_text=True)
                col_bar = opts.get("barrier_color", color)
                drew = self._draw_fm1022_paints(paints, color=col_bar, main_lw=2.95, z_base=11.0, fill_alpha=0.0, halo_pad=3.6)
                if not drew:
                    self.ax.plot(xs, ys, color="#FFFFFF", lw=6.0, alpha=0.92, zorder=10.6)
                    self.ax.plot(xs, ys, color=col_bar, lw=2.9, zorder=11.0)
                    self._arrow_curves.append((xs, ys))
                mid_badge_xy = (float(xs[len(xs) // 2]), float(ys[len(ys) // 2]))

            if (flag or flags) and mid_badge_xy is not None:
                self._draw_line_flag_badge(mid_badge_xy[0], mid_badge_xy[1], flag=flag, flags=flags)

    def add_zone(self, pts_lonlat, facecolor: str = "", edgecolor: str = "", label: str = "",
                 alpha: float = 0.24, ls: str = "--", aff: str = "", hatch: str = "", label_pt=None,
                 geom=None, is_backdrop: bool = False):
        """绘制半透明多边形势力控制范围（单政权实心填色 vs 国共双政权蓝红交叉斜线涂色，严贴真实县界）。"""
        zone_styles = {
            "nra":          ("#38BDF8", "#0369A1", 0.29, "-", ""),
            "ccp":          ("#F87171", "#B91C1C", 0.29, "-", ""),
            "dual_nra_ccp": ("#F5F3FF", "#4338CA", 0.14, "-", "CROSS_BR"),
            "jp":           ("#FACC15", "#A16207", 0.34, "-", ""),
            "rng":          ("#FACC15", "#A16207", 0.30, "--", ""),
            "liankang":     ("#93C5FD", "#B91C1C", 0.30, "-", "///"),
            "third":        ("#C084FC", "#6B21A8", 0.24, ":", ""),
            "contested":    ("#94A3B8", "#475569", 0.18, "-.", "..."),
        }
        if aff and aff in zone_styles:
            if (not is_backdrop) and aff in ("nra", "ccp", "jp", "rng", "liankang", "third"):
                self._present_factions.add(aff)
            if not is_backdrop:
                z_key = "jp_rng" if aff in ("jp", "rng") else aff
                if z_key in ("nra", "ccp", "dual_nra_ccp", "jp_rng", "liankang", "third") and z_key not in self._present_zones:
                    self._present_zones.append(z_key)
            df_fc, df_ec, df_al, df_ls, df_ha = zone_styles[aff]
            facecolor = facecolor or df_fc
            edgecolor = edgecolor or df_ec
            if is_backdrop:
                alpha = min(0.18, df_al * 0.62)
                self._has_modern_backdrop = True
            elif alpha == 0.24:
                alpha = df_al
            if ls == "--":
                ls = df_ls
            hatch = hatch or df_ha
        facecolor = facecolor or "#94A3B8"
        edgecolor = edgecolor or "#334155"

        polys_lonlat = []
        if geom is not None and not geom.is_empty:
            if geom.geom_type == "Polygon":
                polys_lonlat.append(list(geom.exterior.coords))
            elif geom.geom_type in ("MultiPolygon", "GeometryCollection"):
                for g in geom.geoms:
                    if g.geom_type == "Polygon" and not g.is_empty and g.area > 1e-5:
                        polys_lonlat.append(list(g.exterior.coords))
        elif pts_lonlat:
            polys_lonlat.append(pts_lonlat)

        all_merc_pts = []
        edge_lw = 1.25 if is_backdrop else 1.95
        edge_al = 0.65 if is_backdrop else 0.90
        for ring in polys_lonlat:
            pts = [lonlat_to_merc(lo, la) for lo, la in ring]
            all_merc_pts.extend(pts)
            self.ax.add_patch(patches.Polygon(pts, closed=True, facecolor=facecolor, edgecolor="none",
                                              alpha=alpha, zorder=3.6 if is_backdrop else 4.0))
            if hatch == "CROSS_BR":
                # 国共双政权并存/交错区：清晰高雅蓝红双色斜线交叉涂色（蓝左斜 \\ + 红右斜 //）
                h_al = 0.34 if is_backdrop else 0.60
                self.ax.add_patch(patches.Polygon(pts, closed=True, facecolor="none", edgecolor="#0284C7",
                                                  hatch="\\\\", linewidth=0.0, alpha=h_al, zorder=4.35))
                self.ax.add_patch(patches.Polygon(pts, closed=True, facecolor="none", edgecolor="#DC2626",
                                                  hatch="//", linewidth=0.0, alpha=h_al, zorder=4.45))
            elif hatch:
                self.ax.add_patch(patches.Polygon(pts, closed=True, facecolor="none", edgecolor=edgecolor,
                                                  hatch=hatch, linewidth=0.0, alpha=0.30 if is_backdrop else 0.48, zorder=3.8 if is_backdrop else 4.5))
            self.ax.add_patch(patches.Polygon(pts, closed=True, facecolor="none", edgecolor=edgecolor,
                                              linewidth=edge_lw, linestyle=ls, alpha=edge_al, zorder=4.2 if is_backdrop else 5.5))
        if label and (not is_backdrop):
            # v7.3 严守「解说词全部放在地图外面」铁律：势力分区解说词不贴地图画布，统一归入右侧纯文字专栏！
            aff_tag_map = {
                "nra": "【国民政府单控】",
                "ccp": "【中共单控】",
                "dual_nra_ccp": "【国共双政权并存】",
                "jp": "【日伪点线与据点】",
                "rng": "【和平军防区/据点】",
                "liankang": "【联抗缓冲带】",
                "third": "【民间武装活跃带】",
            }
            z_entry = f"{aff_tag_map.get(aff, '【控制区】')}{label}"
            if z_entry not in self._zone_notes:
                self._zone_notes.append(z_entry)

    def _resolve_and_draw_labels(self):
        """
        真正像素级全局零重叠排布求解器：
        先渲染画布获得精确 renderer 与像素换算矩阵，再对每个待排文字计算真实像素宽高，
        绕开全部硬障碍（兵标、阶梯符、军旗、城标星/圆点、指北针、比例尺）及已放置标签，
        严锁在主地图框内；必要时自动绘制精致暗灰细指引线，最后打印精准碰撞统计！
        """
        ax = self.ax
        # 1:1 零压缩真地理比例硬断言（防任何调用篡改主轴 aspect）
        aspect_now = ax.get_aspect()
        if aspect_now not in (1.0, "equal"):
            raise RuntimeError(f"FATAL: map aspect corrupted to {aspect_now!r}! Refusing to emit distorted map.")
        self.fig.canvas.draw()
        renderer = self.fig.canvas.get_renderer()
        trans = ax.transData
        inv = trans.inverted()

        # 主地图框精确像素安全区 + 像素级等距校验（误差严格 < 0.5%）
        ax_bb = ax.get_window_extent(renderer=renderer)
        pix_ratio = ax_bb.width / max(ax_bb.height, 1e-9)
        geo_ratio = self.span_x / max(self.span_y, 1e-9)
        distortion = abs(pix_ratio - geo_ratio) / geo_ratio
        self.last_distortion_pct = distortion * 100.0
        if distortion > 0.005:
            raise RuntimeError(
                f"FATAL: map aspect distortion {distortion*100:.2f}% "
                f"(pix_ratio={pix_ratio:.4f} vs geo_ratio={geo_ratio:.4f})!"
            )
        pad_edge = 10.0
        safe_box = (ax_bb.x0 + pad_edge, ax_bb.y0 + pad_edge, ax_bb.x1 - pad_edge, ax_bb.y1 - pad_edge)

        # 将所有硬禁区转成像素矩形并外扩 11px 疏朗呼吸边距（底层原则：绝不抖挤成一坨、绝不挡住文字！）
        hard_pad = 11.0
        hard_px = []
        for (dx0, dy0, dx1, dy1) in self._hard_data_boxes:
            p0 = trans.transform((dx0, dy0))
            p1 = trans.transform((dx1, dy1))
            hard_px.append((min(p0[0], p1[0]) - hard_pad, min(p0[1], p1[1]) - hard_pad,
                            max(p0[0], p1[0]) + hard_pad, max(p0[1], p1[1]) + hard_pad))

        # 将箭头曲线与战术线密集点转为像素坐标（高权重防压线惩罚：绝不把文字骑在粗箭杆上看不见！）
        arrow_pts_px = []
        for (acx, acy) in self._arrow_curves:
            step_a = max(1, len(acx) // 60)
            pts_p = trans.transform(np.column_stack([acx[::step_a], acy[::step_a]]))
            arrow_pts_px.append(pts_p)

        def measure_label_wh(item, fs_override=None):
            fs_use = fs_override if fs_override is not None else item["fs"]
            t_kw = dict(fontproperties=item["fp"], fontsize=fs_use, linespacing=item["linespacing"])
            if item.get("rotation"):
                t_kw["rotation"] = item["rotation"]
            if item["bbox_kw"]:
                t_kw["bbox"] = item["bbox_kw"]
            tmp = ax.text(0.5, 0.5, item["text"], transform=ax.transAxes, **t_kw)
            bb = tmp.get_window_extent(renderer=renderer)
            tmp.remove()
            pad = 7.0 if item["bbox_kw"] else 5.0
            return bb.width + pad, bb.height + pad

        def make_box(px, py, w, h, ha, va):
            if ha == "left":
                x0, x1 = px, px + w
            elif ha == "right":
                x0, x1 = px - w, px
            else:
                x0, x1 = px - w / 2.0, px + w / 2.0
            if va == "bottom":
                y0, y1 = py, py + h
            elif va == "top":
                y0, y1 = py - h, py
            else:
                y0, y1 = py - h / 2.0, py + h / 2.0
            return (x0, y0, x1, y1)

        def clamp_to_safe(px, py, w, h, ha, va):
            bx0, by0, bx1, by1 = make_box(px, py, w, h, ha, va)
            sx0, sy0, sx1, sy1 = safe_box
            dx = 0.0
            dy = 0.0
            if bx0 < sx0:
                dx = sx0 - bx0
            elif bx1 > sx1:
                dx = sx1 - bx1
            if by0 < sy0:
                dy = sy0 - by0
            elif by1 > sy1:
                dy = sy1 - by1
            return px + dx, py + dy

        placed_px = []  # [(x0, y0, x1, y1)] 基于真实渲染后的像素框 + 4px 呼吸留白

        def score_box(box, anchor_px, pref_px):
            bx0, by0, bx1, by1 = box
            sx0, sy0, sx1, sy1 = safe_box
            # 出界巨罚
            oob = max(0.0, sx0 - bx0) + max(0.0, bx1 - sx1) + max(0.0, sy0 - by0) + max(0.0, by1 - sy1)
            hard_ov = sum(_rect_intersect_area(box, hb) for hb in hard_px)
            lbl_ov = sum(_rect_intersect_area(box, lb) for lb in placed_px)
            # 高权重防压线惩罚：绝不把文字叠在粗进攻箭头或战术线上看不清
            arr_hits = 0
            for pts_p in arrow_pts_px:
                m = (pts_p[:, 0] >= bx0 - 4.0) & (pts_p[:, 0] <= bx1 + 4.0) & (pts_p[:, 1] >= by0 - 4.0) & (pts_p[:, 1] <= by1 + 4.0)
                arr_hits += int(np.sum(m))
            cx_b, cy_b = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5
            dist_pref = math.hypot(cx_b - pref_px[0], cy_b - pref_px[1])
            dist_anc = math.hypot(cx_b - anchor_px[0], cy_b - anchor_px[1])
            return (
                oob * 60000.0
                + hard_ov * 420.0
                + lbl_ov * 380.0
                + arr_hits * 240.0
                + dist_pref * 0.45
                + dist_anc * 0.25
            )

        # 按优先级排序（部队 -> 箭头 -> 核心战场/大城 -> 普通县镇 -> 势力区 -> 水系）
        items = sorted(self._pending_labels, key=lambda d: d["prio"])
        placed_records = []

        # 预建全图高密度 24×18 网格兜底扫描点（极端拥挤图自动搜索零碰撞空位）
        gx_vals = np.linspace(safe_box[0] + 50.0, safe_box[2] - 50.0, 24)
        gy_vals = np.linspace(safe_box[1] + 36.0, safe_box[3] - 36.0, 18)
        grid_cands = [(float(gx), float(gy), "center", "center") for gx in gx_vals for gy in gy_vals]

        def _box_ov(box):
            bx0, by0, bx1, by1 = box
            sx0, sy0, sx1, sy1 = safe_box
            oob = max(0.0, sx0 - bx0) + max(0.0, bx1 - sx1) + max(0.0, sy0 - by0) + max(0.0, by1 - sy1)
            hard_ov = sum(_rect_intersect_area(box, hb) for hb in hard_px)
            lbl_ov = sum(_rect_intersect_area(box, lb) for lb in placed_px)
            return oob, hard_ov, lbl_ov

        for item in items:
            anc_px = tuple(trans.transform(item["anchor"]))
            pref_px = tuple(trans.transform(item["pref_xy"]))

            cands = []
            cands.append((pref_px[0], pref_px[1], item["pref_ha"], item["pref_va"]))

            if item["kind"] == "unit":
                ub = item["unit_box"]
                p0 = trans.transform((ub[0], ub[1]))
                p1 = trans.transform((ub[2], ub[3]))
                ux0, uy0, ux1, uy1 = min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1])
                ucx, ucy = (ux0 + ux1) * 0.5, (uy0 + uy1) * 0.5
                g = 12.0
                cands.extend([
                    (ux1 + g, ucy, "left", "center"),
                    (ux0 - g, ucy, "right", "center"),
                    (ucx, uy0 - g, "center", "top"),
                    (ucx, uy1 + g, "center", "bottom"),
                    (ux1 + g, uy1 + 4, "left", "bottom"),
                    (ux0 - g, uy1 + 4, "right", "bottom"),
                    (ux1 + g, uy0 - 4, "left", "top"),
                    (ux0 - g, uy0 - 4, "right", "top"),
                ])
                for rad in (68, 120, 178, 240, 305, 380):
                    for deg in range(0, 360, 15):
                        rad_a = math.radians(deg)
                        cands.append((ucx + rad * math.cos(rad_a), ucy + rad * math.sin(rad_a), "center", "center"))

            elif item["kind"] == "arrow":
                acx, acy = item["curve"]
                n_pts = len(acx)
                for frac in (0.50, 0.42, 0.58, 0.34, 0.66, 0.25, 0.75, 0.18, 0.82):
                    if n_pts <= 2:
                        px_d = acx[0] + frac * (acx[-1] - acx[0])
                        py_d = acy[0] + frac * (acy[-1] - acy[0])
                        pm = trans.transform((px_d, py_d))
                        pm_prev = trans.transform((acx[0], acy[0]))
                        pm_next = trans.transform((acx[-1], acy[-1]))
                    else:
                        idx = max(1, min(n_pts - 2, int(frac * (n_pts - 1))))
                        pm = trans.transform((acx[idx], acy[idx]))
                        pm_prev = trans.transform((acx[idx - 1], acy[idx - 1]))
                        pm_next = trans.transform((acx[idx + 1], acy[idx + 1]))
                    tx, ty = pm_next[0] - pm_prev[0], pm_next[1] - pm_prev[1]
                    tlen = math.hypot(tx, ty) or 1.0
                    nx, ny = -ty / tlen, tx / tlen
                    for off in (34, -34, 56, -56, 82, -82, 112, -112, 148, -148):
                        cands.append((pm[0] + nx * off, pm[1] + ny * off, "center", "center"))
                for rad in (85, 140, 205, 270, 345, 420):
                    for deg in range(0, 360, 15):
                        rad_a = math.radians(deg)
                        cands.append((anc_px[0] + rad * math.cos(rad_a), anc_px[1] + rad * math.sin(rad_a), "center", "center"))

            else:  # city, zone, or water
                is_free = item["kind"] in ("zone", "water")
                radii = (0, 28, 56, 92, 138, 190, 250, 320) if is_free else (24, 42, 66, 98, 142, 195, 255, 325, 400)
                for r_off in radii:
                    for deg, ha_c, va_c in [
                        (0, "left", "center"), (180, "right", "center"),
                        (90, "center", "bottom"), (270, "center", "top"),
                        (35, "left", "bottom"), (145, "right", "bottom"),
                        (215, "right", "top"), (325, "left", "top"),
                        (60, "left", "bottom"), (120, "right", "bottom"),
                        (240, "right", "top"), (300, "left", "top"),
                    ]:
                        rad_a = math.radians(deg)
                        cands.append((anc_px[0] + r_off * math.cos(rad_a), anc_px[1] + r_off * math.sin(rad_a),
                                      "center" if is_free else ha_c,
                                      "center" if is_free else va_c))

            # 多档自适应字号兜底：默认 1.0x，若局部实在塞不下则先全图 24×18 网格找空位，再温和微缩（保证清晰可读底线）至 100% 零重叠！
            chosen_fs = item["fs"]
            best = None
            best_score = 1e30
            for fs_mult in (1.0, 0.92, 0.85, 0.78, 0.72):
                cur_fs = max(8.4, item["fs"] * fs_mult)
                w, h = measure_label_wh(item, fs_override=cur_fs)
                local_best = None
                local_sc = 1e30
                for (cx_p, cy_p, ha_c, va_c) in cands:
                    cx_p, cy_p = clamp_to_safe(cx_p, cy_p, w, h, ha_c, va_c)
                    box = make_box(cx_p, cy_p, w, h, ha_c, va_c)
                    sc = score_box(box, anc_px, pref_px)
                    if sc < local_sc:
                        local_sc = sc
                        local_best = (cx_p, cy_p, ha_c, va_c, box)
                        if sc < 14.0:
                            break
                oob_c, hov_c, lov_c = _box_ov(local_best[4])
                if oob_c > 0.0 or hov_c > 0.0 or lov_c > 0.0 or local_sc > 240.0:
                    # 启用全图 24×18 细网格空位穷举兜底（连同压箭线一起避让干净！）
                    for (cx_p, cy_p, ha_c, va_c) in grid_cands:
                        cx_p, cy_p = clamp_to_safe(cx_p, cy_p, w, h, ha_c, va_c)
                        box = make_box(cx_p, cy_p, w, h, ha_c, va_c)
                        sc = score_box(box, anc_px, pref_px)
                        if sc < local_sc:
                            local_sc = sc
                            local_best = (cx_p, cy_p, ha_c, va_c, box)
                    oob_c, hov_c, lov_c = _box_ov(local_best[4])
                if local_sc < best_score:
                    best_score = local_sc
                    best = local_best
                    chosen_fs = cur_fs
                if oob_c <= 0.0 and hov_c <= 0.0 and lov_c <= 0.0:
                    break

            fx_px, fy_px, fha, fva, fbox = best
            # 水系低优文字若全图实在无空位则自动礼让隐藏，绝不硬叠遮盖重要部队/战场地名！
            if item["kind"] == "water":
                oob_w, hov_w, lov_w = _box_ov(fbox)
                if oob_w > 0.0 or hov_w > 0.0 or lov_w > 0.0:
                    continue

            f_data = inv.transform((fx_px, fy_px))

            near_x = max(fbox[0], min(anc_px[0], fbox[2]))
            near_y = max(fbox[1], min(anc_px[1], fbox[3]))
            gap_px = math.hypot(anc_px[0] - near_x, anc_px[1] - near_y)
            leader_thresh = 9999.0 if item["kind"] in ("zone", "water") else (30.0 if item["kind"] == "city" else (48.0 if item["kind"] == "arrow" else 36.0))
            if gap_px > leader_thresh:
                near_data = inv.transform((near_x, near_y))
                lcol = item["color"] if item["kind"] == "arrow" else "#475569"
                ax.plot([item["anchor"][0], near_data[0]], [item["anchor"][1], near_data[1]],
                        color=lcol, lw=0.85, linestyle="-", alpha=0.62, zorder=18)

            t_kw = dict(fontproperties=item["fp"], fontsize=chosen_fs, color=item["color"],
                        ha=fha, va=fva, linespacing=item["linespacing"], zorder=item["zorder"])
            if item.get("rotation"):
                t_kw["rotation"] = item["rotation"]
            if item["bbox_kw"]:
                t_kw["bbox"] = item["bbox_kw"]
            if item["stroke_w"] > 0:
                t_kw["path_effects"] = [pe.withStroke(linewidth=item["stroke_w"], foreground=(1, 1, 1, 0.95))]
            txt_obj = ax.text(f_data[0], f_data[1], item["text"], **t_kw)
            # v6.0 底层原则闭环：直接读取实画 txt_obj 的真实渲染像素矩形（含圆角框/多行/旋转）+ 7px 疏朗呼吸缝作为占位与终审依据！
            real_bb = txt_obj.get_window_extent(renderer=renderer)
            rbox = (float(real_bb.x0), float(real_bb.y0), float(real_bb.x1), float(real_bb.y1))
            placed_px.append((rbox[0] - 7.0, rbox[1] - 7.0, rbox[2] + 7.0, rbox[3] + 7.0))
            placed_records.append((item["text"].replace("\n", "/"), rbox, txt_obj))

        # 最终零容忍碰撞审计（收紧至 4.0 px²，全面检查文字-障碍、文字-文字、元素出界）
        hard_hits = 0
        lbl_hits = 0
        oob_hits = 0
        sx0, sy0, sx1, sy1 = safe_box
        raw_hard_px = []
        for (dx0, dy0, dx1, dy1) in self._hard_data_boxes:
            p0 = trans.transform((dx0, dy0))
            p1 = trans.transform((dx1, dy1))
            raw_hard_px.append((min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1])))

        for i, (t1, b1, _) in enumerate(placed_records):
            if b1[0] < sx0 - 4 or b1[2] > sx1 + 4 or b1[1] < sy0 - 4 or b1[3] > sy1 + 4:
                oob_hits += 1
            for hb in raw_hard_px:
                if _rect_intersect_area(b1, hb) > 4.0:
                    hard_hits += 1
            for j in range(i + 1, len(placed_records)):
                b2 = placed_records[j][1]
                if _rect_intersect_area(b1, b2) > 4.0:
                    lbl_hits += 1

        # 亦审计所有兵标与军旗本身是否超出主地图内框（彻底杜绝军旗被边框切掉！）
        for hb in raw_hard_px:
            if hb[0] < ax_bb.x0 + 1 or hb[2] > ax_bb.x1 - 1 or hb[1] < ax_bb.y0 + 1 or hb[3] > ax_bb.y1 - 1:
                oob_hits += 1

        # 亦审计单位兵标+旗帜彼此之间是否发生严重重叠（仅精准审计真实单位兵标框，不误判近邻双剑点位）
        unit_hard_px = []
        for (dx0, dy0, dx1, dy1) in self._unit_data_boxes:
            p0 = trans.transform((dx0, dy0))
            p1 = trans.transform((dx1, dy1))
            unit_hard_px.append((min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1])))
        for ui in range(len(unit_hard_px)):
            for uj in range(ui + 1, len(unit_hard_px)):
                if _rect_intersect_area(unit_hard_px[ui], unit_hard_px[uj]) > 180.0:
                    hard_hits += 1

        self.last_overlap_stats = {"hard": hard_hits, "label": lbl_hits, "oob": oob_hits}

    def add_footer_legend(self, source_note: str, extra_notes=None):
        """登记底栏史源与附注；实际绘制延迟至 save()（在单位松弛与引导线落盘后）以确保 100% 精确图形化图例。"""
        self._footer_spec = (source_note, extra_notes)

    def _render_footer_legend(self, source_note: str, extra_notes=None):
        """
        v5.3 出版级 1:1 真实物理英寸三区动态图形化底栏引擎：
          1. 上区：参战阵营旗帜/徽标（1 排或自动均衡 2 排，严格 3:2 旗帜 / 1:1 正圆，零压缩变形）；
          2. 中区：动态按需·图形化北约 APP-6D/FM1-02.2 点位图标与标准线型图例（只画本图出现的线与点位，一排放不下自动 2 排）；
          3. 下区：建制符号对照（1 排）+ 底图 / 史源 / 注（按真实物理宽度自动 2–3 排）。
        """
        import re as _re
        W_fig, H_fig, M_left, M_right, H_top, H_bot, W_map_orig, H_map, G_side, W_side, W_total = self._layout
        present_tc = [k for k in ("defense", "block", "encircle", "barrier") if k in self._tactical_curve_legend_kinds]
        if "barrier" in self._present_lines and "barrier" in present_tc:
            self._present_lines = [x for x in self._present_lines if x != "barrier"]
        W_card = W_map_orig if present_tc else W_total
        H_card = 2.72
        lax = self.fig.add_axes([M_left / W_fig, 0.14 / H_fig, W_card / W_fig, H_card / H_fig])
        lax.set_xlim(0.0, W_card)
        lax.set_ylim(0.0, H_card)
        lax.set_aspect("equal", adjustable="box")
        lax.axis("off")
        lax.add_patch(patches.FancyBboxPatch(
            (0.04, 0.04), W_card - 0.08, H_card - 0.08,
            boxstyle="round,pad=0.02,rounding_size=0.07",
            facecolor="#FFFFFF", edgecolor="#CBD5E1", lw=1.3
        ))
        W_map = W_card  # 存在右侧战术曲线图例框时左栏对齐主图宽 W_map_orig；无战术曲线时通栏铺满 W_total！

        # 严格按本图实际出场阵营构建动态图例条目（未出场队伍 100% 不绘制！）
        _ccp_patch_labels = {
            "patch_balu_std": "八路军(八路臂章)",
            "patch_balu_1939": "八路军(1939八路臂章)",
            "patch_balu_1940": "八路军(1940八路臂章)",
            "patch_18ga": "八路军(18GA臂章)",
            "patch_shanzong": "八路军(山纵臂章)",
            "patch_n4a_1938": "新四军(1938抗敌臂章)",
            "patch_n4a_1939": "新四军(1939 N4A臂章)",
            "patch_n4a_1940": "新四军(1940抗敌臂章)",
            "patch_n4a_41bw": "新四军(1941双星N4A)",
            "patch_n4a_1941": "新四军(N4A蓝白臂章)",
            "patch_n4a_cn": "新四军(中文新四军臂章)",
            "patch_n4a_cn_1940": "新四军(1940中文臂章)",
            "patch_n4a_cn_1942": "新四军(1942中文臂章)",
            "patch_n4a_cn_1945": "新四军(1945新四军臂章)",
        }
        entries = []
        if "nra" in self._present_factions:
            entries.append(("nra", None))
        if "ccp" in self._present_factions:
            ccp_fl = list(self._present_ccp_flags) if self._present_ccp_flags else ["patch_n4a_1941"]
            for cfl in ccp_fl[:3]:
                entries.append(("ccp_patch", cfl))
        if "liankang" in self._present_factions:
            entries.append(("liankang", None))
        if "liankang_post" in self._present_factions:
            entries.append(("liankang_post", None))
        if "usaaf" in self._present_factions:
            entries.append(("usaaf", None))
        for (bkey, fseq, blbl, bcol) in self._present_air_badges:
            entries.append(("air_badge", (fseq, blbl, bcol)))
        if "jp" in self._present_factions:
            jp_fl = list(self._present_jp_flags) if self._present_jp_flags else ["ija"]
            entries.append(("jp", jp_fl[:2]))
        if "rng" in self._present_factions:
            rng_fl = list(self._present_rng_flags) if self._present_rng_flags else ["rng_pre43"]
            for rf in rng_fl:
                entries.append((rf, None))
        if "third" in self._present_factions:
            entries.append(("third", None))

        # 真实物理宽度估算（单位：英寸，1pt = 1/72 in，适配微软雅黑加粗实际字宽）
        def _txt_w_in(s: str, fs_pt: float) -> float:
            w = 0.0
            for ch in s:
                if ord(ch) > 127:
                    w += fs_pt / 72.0 * 1.14
                elif ch in " ()[].,-·/:":
                    w += fs_pt / 72.0 * 0.44
                else:
                    w += fs_pt / 72.0 * 0.66
            return w

        # 固定绝对等比物理图标尺寸（永不压缩变形！）
        fw, fh = 0.42, 0.28       # 3:2 军旗/国旗
        d_round = 0.31            # 1:1 绝对正圆队徽/日之丸
        bw, bh = 0.36, 0.24       # 3:2 NATO 步兵矩形
        dr = 0.165                # 1:1 等边正菱形半对角线
        fs_leg = 10.6
        ic_gap = 0.075
        txt_gap = 0.095

        def _measure_entry(kind, payload):
            if kind == "nra":
                lbl = "NRA国军"
                return fw + ic_gap + bw + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind == "ccp_patch":
                lbl = _ccp_patch_labels.get(payload, "N4A新四军")
                return fw + ic_gap + bw + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind == "ccp":
                lbl = "N4A/18GA共军" if "patch_18ga" in payload and len(payload) > 1 else ("18GA八路军" if payload == ["patch_18ga"] else "N4A新四军")
                return len(payload) * (fw + ic_gap) + bw + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind == "liankang":
                lbl = "联抗(40.10—43.12)"
                return 2 * (fw + ic_gap) + bw + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind == "liankang_post":
                lbl = "联抗(43.12—44.10·去国军旗)"
                return fw + ic_gap + bw + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind == "usaaf":
                lbl = "USAAF美军陆航"
                return fw + ic_gap + bw + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind == "air_badge":
                fseq, blbl, _ = payload
                w_ic = sum((d_round if ft in _ROUND_EMBLEMS else fw) for ft in fseq) + ic_gap * max(len(fseq) - 1, 0)
                return w_ic + txt_gap + _txt_w_in(blbl, fs_leg)
            if kind == "jp":
                lbl = "IJA/IJN日军" if len(payload) > 1 else ("IJN日本海军" if payload == ["ijn"] else "IJA日本陆军")
                return len(payload) * (fw + ic_gap) + 2 * dr + txt_gap + _txt_w_in(lbl, fs_leg)
            if kind in ("rng_wuse", "rng_pre43", "rng_post43"):
                r_lbl = {
                    "rng_wuse": "维新绥靖军/维持会(五色旗)",
                    "rng_pre43": "和平军(40.3.30—43.2.4)",
                    "rng_post43": "和平军(43.2.5起废黄三角)",
                }[kind]
                return fw + ic_gap + 2 * dr + txt_gap + _txt_w_in(r_lbl, fs_leg)
            if kind == "third":
                lbl = "民间道门/地方武装"
                return fw + ic_gap + bh + txt_gap + _txt_w_in(lbl, fs_leg)
            return 1.6

        widths = [_measure_entry(k, p) for k, p in entries]
        pad_x = 0.26
        usable_w = W_map - 2 * pad_x
        min_gap = 0.34

        # 判断图例能否轻松放进 1 排；放不下则自动均衡拆成 2 排（绝不压缩变形！）
        single_row_w = sum(widths) + min_gap * max(len(entries) - 1, 0)
        if len(entries) == 0:
            leg_rows = []
        elif single_row_w <= usable_w:
            leg_rows = [list(zip(entries, widths))]
        else:
            # 寻找最均衡的二分切分点，确保上下两排都不超宽且视觉匀称
            best_split = (len(entries) + 1) // 2
            best_diff = 1e9
            for sp in range(1, len(entries)):
                w1 = sum(widths[:sp]) + min_gap * max(sp - 1, 0)
                w2 = sum(widths[sp:]) + min_gap * max(len(entries) - sp - 1, 0)
                if w1 <= usable_w + 0.05 and w2 <= usable_w + 0.05:
                    diff = abs(w1 - w2)
                    if diff < best_diff:
                        best_diff = diff
                        best_split = sp
            leg_rows = [
                list(zip(entries[:best_split], widths[:best_split])),
                list(zip(entries[best_split:], widths[best_split:])),
            ]

        two_leg_rows = (len(leg_rows) >= 2)

        # ---- 组装中区「动态按需·势力色块 + 图形化北约点位与线型图例」列表 ----
        zone_order = [
            ("nra", "国民政府单控(实心蓝)"),
            ("ccp", "中共单控(实心红)"),
            ("dual_nra_ccp", "国共双政权并存(蓝红交叉斜线)"),
            ("jp_rng", "日伪点线与据点(实心黄)"),
            ("liankang", "联抗缓冲带(蓝底红斜线)"),
            ("third", "民间道门活跃带"),
        ]
        marker_order = [("battle", "交战"), ("airstrike", "空袭"), ("crash", "坠机")]
        line_order = [
            ("main", "主攻轴线(实心)"),
            ("support", "助攻轴线(实心)"),
            ("route", "行动路线"),
            ("retreat", "撤退/转移(W)"),
            ("air_raid", "航空突击"),
            ("barrier", "封锁障碍线"),
            ("leader", "位置引导"),
        ]
        sym_items = []
        for zk, zlbl in zone_order:
            if zk in self._present_zones:
                sym_items.append(("zone", zk, zlbl))
        for mk, mlbl in marker_order:
            if mk in self._present_markers:
                sym_items.append(("marker", mk, mlbl))
        for lk, llbl in line_order:
            if lk in self._present_lines:
                sym_items.append(("line", lk, llbl))

        fs_sym = 9.0
        mk_sz = 0.26      # 1:1 高辨识实心圆徽大小 (in)
        zn_w = 0.38       # 势力色块样本宽 (in)
        zn_h = 0.21       # 势力色块样本高 (in)
        ln_w = 0.56       # 线型样本宽度 (in)
        sym_tgap = 0.075
        sym_gap = 0.26
        has_zn = any(x[0] == "zone" for x in sym_items)
        has_ln = any(x[0] == "line" for x in sym_items)
        if has_zn and not has_ln:
            prefix_txt = "政权实控图例："
        elif has_zn and has_ln:
            prefix_txt = "势力与符号："
        elif has_ln:
            prefix_txt = "北约图符(线色随阵营)："
        else:
            prefix_txt = "地图符号："
        prefix_w = _txt_w_in(prefix_txt, fs_sym) + 0.06 if sym_items else 0.0

        def _measure_sym(it):
            kind_s, key_s, lbl_s = it
            ic_w = zn_w if kind_s == "zone" else (mk_sz if kind_s == "marker" else ln_w)
            return ic_w + sym_tgap + _txt_w_in(lbl_s, fs_sym)

        sym_widths = [_measure_sym(it) for it in sym_items]
        sym_single_w = prefix_w + sum(sym_widths) + sym_gap * max(len(sym_items) - 1, 0)
        if not sym_items:
            sym_rows = []
        elif sym_single_w <= usable_w:
            sym_rows = [list(zip(sym_items, sym_widths))]
        else:
            best_sp = (len(sym_items) + 1) // 2
            best_df = 1e9
            for sp in range(1, len(sym_items)):
                w1 = prefix_w + sum(sym_widths[:sp]) + sym_gap * max(sp - 1, 0)
                w2 = sum(sym_widths[sp:]) + sym_gap * max(len(sym_items) - sp - 1, 0)
                if w1 <= usable_w + 0.05 and w2 <= usable_w + 0.05:
                    df = abs(w1 - w2)
                    if df < best_df:
                        best_df = df
                        best_sp = sp
            sym_rows = [
                list(zip(sym_items[:best_sp], sym_widths[:best_sp])),
                list(zip(sym_items[best_sp:], sym_widths[best_sp:])),
            ]
        two_sym_rows = (len(sym_rows) >= 2)

        # ---- 四档自适应无挤压垂直坐标标尺（A:1+1, B:2+1, C:1+2, D:2+2）----
        if (not two_leg_rows) and (not two_sym_rows):
            row_ys = [2.44]
            y_sep1 = 2.14
            sym_ys = [1.86]
            y_sep2 = 1.58
            y_abbr = 1.32
            ys_f2, ys_f3, foot_fs, fs_3 = [0.94, 0.56], [0.98, 0.64, 0.30], 8.6, 8.0
        elif two_leg_rows and (not two_sym_rows):
            row_ys = [2.52, 2.13]
            y_sep1 = 1.87
            sym_ys = [1.62]
            y_sep2 = 1.37
            y_abbr = 1.13
            ys_f2, ys_f3, foot_fs, fs_3 = [0.78, 0.42], [0.84, 0.54, 0.24], 8.4, 7.8
        elif (not two_leg_rows) and two_sym_rows:
            row_ys = [2.49]
            y_sep1 = 2.21
            sym_ys = [1.96, 1.62]
            y_sep2 = 1.38
            y_abbr = 1.14
            ys_f2, ys_f3, foot_fs, fs_3 = [0.80, 0.44], [0.85, 0.55, 0.25], 8.4, 7.8
        else:
            row_ys = [2.54, 2.18]
            y_sep1 = 1.94
            sym_ys = [1.70, 1.38]
            y_sep2 = 1.14
            y_abbr = 0.94
            ys_f2, ys_f3, foot_fs, fs_3 = [0.64, 0.32], [0.70, 0.44, 0.18], 8.2, 7.6

        def _draw_one_entry(x0, yc, kind, payload):
            if kind == "nra":
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh, "nra", zorder=5)
                bx = x0 + fw + ic_gap
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw, bh, facecolor="#7DD3FC", edgecolor="#0B4F8A", lw=1.5))
                lax.plot([bx, bx + bw], [yc - bh * 0.5, yc + bh * 0.5], color="#0B4F8A", lw=1.0)
                lax.plot([bx, bx + bw], [yc + bh * 0.5, yc - bh * 0.5], color="#0B4F8A", lw=1.0)
                lax.text(bx + bw + txt_gap, yc, "NRA国军", fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#0B4F8A")

            elif kind == "ccp_patch":
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh, payload, zorder=5)
                bx = x0 + fw + ic_gap
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw, bh, facecolor="#FCA5A5", edgecolor="#B91C1C", lw=1.5))
                lax.plot([bx, bx + bw], [yc - bh * 0.5, yc + bh * 0.5], color="#B91C1C", lw=1.0)
                lax.plot([bx, bx + bw], [yc + bh * 0.5, yc - bh * 0.5], color="#B91C1C", lw=1.0)
                ccp_lbl = _ccp_patch_labels.get(payload, "N4A新四军")
                lax.text(bx + bw + txt_gap, yc, ccp_lbl, fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#B91C1C")

            elif kind == "ccp":
                fx = x0
                for fl in payload:
                    self._draw_flag(lax, fx, yc - fh * 0.5, fw, fh, fl, zorder=5)
                    fx += fw + ic_gap
                bx = fx
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw, bh, facecolor="#FCA5A5", edgecolor="#B91C1C", lw=1.5))
                lax.plot([bx, bx + bw], [yc - bh * 0.5, yc + bh * 0.5], color="#B91C1C", lw=1.0)
                lax.plot([bx, bx + bw], [yc + bh * 0.5, yc - bh * 0.5], color="#B91C1C", lw=1.0)
                ccp_lbl = "N4A/18GA共军" if "patch_18ga" in payload and len(payload) > 1 else ("18GA八路军" if payload == ["patch_18ga"] else "N4A新四军")
                lax.text(bx + bw + txt_gap, yc, ccp_lbl, fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#B91C1C")

            elif kind == "liankang":
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh, "nra", zorder=5)
                self._draw_flag(lax, x0 + fw + ic_gap, yc - fh * 0.5, fw, fh, "patch_liankang", zorder=5)
                bx = x0 + 2 * (fw + ic_gap)
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw * 0.5, bh, facecolor="#7DD3FC", edgecolor="none"))
                lax.add_patch(patches.Rectangle((bx + bw * 0.5, yc - bh * 0.5), bw * 0.5, bh, facecolor="#FCA5A5", edgecolor="none"))
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw, bh, facecolor="none", edgecolor="#1E3A8A", lw=1.5))
                lax.text(bx + bw + txt_gap, yc, "联抗(40.10—43.12)", fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#1E3A8A")

            elif kind == "liankang_post":
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh, "patch_liankang", zorder=5)
                bx = x0 + fw + ic_gap
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw, bh, facecolor="#FCA5A5", edgecolor="#B91C1C", lw=1.5))
                lax.plot([bx, bx + bw], [yc - bh * 0.5, yc + bh * 0.5], color="#B91C1C", lw=1.0)
                lax.plot([bx, bx + bw], [yc + bh * 0.5, yc - bh * 0.5], color="#B91C1C", lw=1.0)
                lax.text(bx + bw + txt_gap, yc, "联抗(43.12—44.10·去国军旗)", fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#B91C1C")

            elif kind == "usaaf":
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh, "usaaf", zorder=5)
                bx = x0 + fw + ic_gap
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bw, bh, facecolor="#A7F3D0", edgecolor="#065F46", lw=1.5))
                lax.text(bx + bw + txt_gap, yc, "USAAF美军陆航", fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#065F46")

            elif kind == "air_badge":
                fseq, blbl, bcol = payload
                fx = x0
                for ft in fseq:
                    if ft in _ROUND_EMBLEMS:
                        self._draw_flag(lax, fx, yc - d_round * 0.5, d_round, d_round, ft, zorder=5)
                        fx += d_round + ic_gap
                    else:
                        self._draw_flag(lax, fx, yc - fh * 0.5, fw, fh, ft, zorder=5)
                        fx += fw + ic_gap
                lax.text(fx - ic_gap + txt_gap, yc, blbl, fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color=bcol)

            elif kind == "jp":
                fx = x0
                for fl in payload:
                    self._draw_flag(lax, fx, yc - fh * 0.5, fw, fh, fl, zorder=5)
                    fx += fw + ic_gap
                d_cx = fx + dr
                lax.add_patch(patches.Polygon(
                    [[d_cx, yc + dr], [d_cx + dr, yc], [d_cx, yc - dr], [d_cx - dr, yc]],
                    facecolor="#FDE047", edgecolor="#92400E", lw=1.5
                ))
                lax.plot([d_cx - dr * 0.52, d_cx + dr * 0.52], [yc - dr * 0.52, yc + dr * 0.52], color="#92400E", lw=1.0)
                lax.plot([d_cx - dr * 0.52, d_cx + dr * 0.52], [yc + dr * 0.52, yc - dr * 0.52], color="#92400E", lw=1.0)
                jp_lbl = "IJA/IJN日军" if len(payload) > 1 else ("IJN日本海军" if payload == ["ijn"] else "IJA日本陆军")
                lax.text(d_cx + dr + txt_gap, yc, jp_lbl, fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#92400E")

            elif kind in ("rng_wuse", "rng_pre43", "rng_post43"):
                fh_r = fh * 0.92 if kind == "rng_pre43" else fh
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh_r, kind, zorder=5)
                p_cx = x0 + fw + ic_gap + dr
                lax.add_patch(patches.Polygon(
                    [[p_cx, yc + dr], [p_cx + dr, yc], [p_cx, yc - dr], [p_cx - dr, yc]],
                    facecolor="#FDE047", edgecolor="#92400E", lw=1.5
                ))
                lax.plot([p_cx - dr * 0.52, p_cx + dr * 0.52], [yc - dr * 0.52, yc + dr * 0.52], color="#92400E", lw=1.0)
                lax.plot([p_cx - dr * 0.52, p_cx + dr * 0.52], [yc + dr * 0.52, yc - dr * 0.52], color="#92400E", lw=1.0)
                r_lbl = {
                    "rng_wuse": "维新绥靖军/维持会(五色旗)",
                    "rng_pre43": "和平军(40.3.30—43.2.4)",
                    "rng_post43": "和平军(43.2.5起废黄三角)",
                }[kind]
                lax.text(p_cx + dr + txt_gap, yc, r_lbl, fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#92400E")

            elif kind == "third":
                self._draw_flag(lax, x0, yc - fh * 0.5, fw, fh, "roc_nat", zorder=5)
                bx = x0 + fw + ic_gap
                lax.add_patch(patches.Rectangle((bx, yc - bh * 0.5), bh, bh, facecolor="#D8B4FE", edgecolor="#6B21A8", lw=1.5))
                lax.text(bx + bh + txt_gap, yc, "民间道门/地方武装", fontproperties=BOLD_FONT, fontsize=fs_leg, va="center", color="#6B21A8")

        for r_items, yc in zip(leg_rows, row_ys):
            n_r = len(r_items)
            tot_r = sum(w for _, w in r_items)
            gap_r = min(0.65, max(0.24, (usable_w - tot_r) / max(n_r - 1, 1))) if n_r > 1 else 0.0
            cx = pad_x
            for (k, p), ew in r_items:
                _draw_one_entry(cx, yc, k, p)
                cx += ew + gap_r

        # 细分割线 1：阵营图例区 与 北约图形化线型图例区
        lax.plot([0.20, W_map - 0.20], [y_sep1, y_sep1], color="#E2E8F0", lw=0.9, zorder=3)

        # ---- 中区：1:1 真实矢量图形化势力色块 + 北约点位与线型样本图例 ----
        def _draw_one_sym(x0, yc, it):
            kind_s, key_s, lbl_s = it
            col_s = "#334155"
            if kind_s == "zone":
                y0_z = yc - zn_h * 0.5
                if key_s == "nra":
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="#38BDF8", edgecolor="none", alpha=0.42, zorder=4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#0369A1", lw=1.4, zorder=5))
                elif key_s == "ccp":
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="#F87171", edgecolor="none", alpha=0.42, zorder=4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#B91C1C", lw=1.4, zorder=5))
                elif key_s == "dual_nra_ccp":
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="#F5F3FF", edgecolor="none", alpha=0.40, zorder=4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#0284C7", hatch="\\\\\\", lw=0.0, alpha=0.82, zorder=4.4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#DC2626", hatch="///", lw=0.0, alpha=0.82, zorder=4.6))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#4338CA", lw=1.4, zorder=5))
                elif key_s == "jp_rng":
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="#FACC15", edgecolor="none", alpha=0.48, zorder=4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#A16207", lw=1.4, zorder=5))
                elif key_s == "liankang":
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="#93C5FD", edgecolor="none", alpha=0.46, zorder=4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#B91C1C", hatch="///", lw=0.0, alpha=0.72, zorder=4.5))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#B91C1C", lw=1.3, zorder=5))
                elif key_s == "third":
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="#C084FC", edgecolor="none", alpha=0.35, zorder=4))
                    lax.add_patch(patches.Rectangle((x0, y0_z), zn_w, zn_h, facecolor="none", edgecolor="#6B21A8", lw=1.3, linestyle=":", zorder=5))
                lax.text(x0 + zn_w + sym_tgap, yc, lbl_s, fontproperties=BOLD_FONT, fontsize=fs_sym,
                         color="#1E293B", va="center")
                return
            if kind_s == "marker":
                rgba = _get_marker_rgba(key_s)
                lax.imshow(rgba, extent=(x0, x0 + mk_sz, yc - mk_sz * 0.5, yc + mk_sz * 0.5),
                           aspect="equal", interpolation="lanczos", zorder=6)
                lax.text(x0 + mk_sz + sym_tgap, yc, lbl_s, fontproperties=BOLD_FONT, fontsize=fs_sym,
                         color="#1E293B", va="center")
                return

            x1 = x0 + ln_w
            if key_s == "main":
                # 实心阵营色 FM 1-02.2 主攻轴线 + 内部纯白 V 双尖
                hw = 0.048
                nx_k = x1 - 0.155
                poly = [
                    (x0, yc + hw), (nx_k, yc + hw),
                    (nx_k, yc + hw * 2.15), (x1, yc), (nx_k, yc - hw * 2.15),
                    (nx_k, yc - hw), (x0, yc - hw),
                ]
                lax.add_patch(patches.Polygon(poly, closed=True, facecolor=col_s, edgecolor=col_s, lw=0.8, alpha=0.88, joinstyle="miter", zorder=5))
                lax.plot([nx_k + 0.025, x1 - 0.048, nx_k + 0.025],
                         [yc + hw * 1.18, yc, yc - hw * 1.18], color="#FFFFFF", lw=1.45, solid_joinstyle="miter", zorder=6)
            elif key_s == "support":
                # 实心阵营色 FM 1-02.2 助攻轴线（较纤细，单尖）
                hw = 0.036
                nx_k = x1 - 0.135
                poly = [
                    (x0, yc + hw), (nx_k, yc + hw),
                    (nx_k, yc + hw * 2.10), (x1, yc), (nx_k, yc - hw * 2.10),
                    (nx_k, yc - hw), (x0, yc - hw),
                ]
                lax.add_patch(patches.Polygon(poly, closed=True, facecolor=col_s, edgecolor=col_s, lw=0.8, alpha=0.86, joinstyle="miter", zorder=5))
            elif key_s == "route":
                # 实心行动路线箭头
                lax.plot([x0, x1 - 0.08], [yc, yc], color=col_s, lw=2.40, solid_capstyle="round", zorder=5)
                lax.add_patch(patches.Polygon([(x1 - 0.14, yc + 0.072), (x1, yc), (x1 - 0.14, yc - 0.072)],
                                              closed=True, facecolor=col_s, edgecolor="none", zorder=6))
            elif key_s == "retreat":
                # FM 1-02.2 Withdraw：起端半圆回钩 + 'W' 字母断口 + 实心三角箭尖
                th_w = np.linspace(math.pi * 0.5, math.pi * 1.5, 16)
                hx_w = x0 + 0.07 + 0.055 * np.cos(th_w)
                hy_w = yc - 0.035 + 0.045 * np.sin(th_w)
                lax.plot(hx_w, hy_w, color=col_s, lw=1.85, zorder=5)
                lax.plot([x0 + 0.07, x0 + 0.22], [yc + 0.01, yc + 0.01], color=col_s, lw=1.85, zorder=5)
                lax.plot([x0 + 0.34, x1 - 0.08], [yc + 0.01, yc + 0.01], color=col_s, lw=1.85, zorder=5)
                lax.add_patch(patches.Polygon([(x1 - 0.13, yc + 0.074), (x1, yc + 0.01), (x1 - 0.13, yc - 0.054)],
                                              closed=True, facecolor=col_s, edgecolor="none", zorder=6))
                lax.text(x0 + 0.28, yc + 0.01, "W", fontsize=8.0, fontweight="bold", family="DejaVu Sans",
                         color=col_s, ha="center", va="center", zorder=7)
            elif key_s == "air_raid":
                # FM 1-02.2 AviationAxisOfAdvance：双线中段交叉 X 航空扭结 + V箭尖
                hw = 0.038
                xm1, xm2 = x0 + 0.16, x0 + 0.30
                nx_k = x1 - 0.12
                lax.plot([x0, xm1, xm2, nx_k, nx_k, x1], [yc + hw, yc + hw, yc - hw, yc - hw, yc - hw * 2.0, yc],
                         color=col_s, lw=1.50, solid_joinstyle="miter", zorder=5)
                lax.plot([x0, xm1, xm2, nx_k, nx_k, x1], [yc - hw, yc - hw, yc + hw, yc + hw, yc + hw * 2.0, yc],
                         color=col_s, lw=1.50, solid_joinstyle="miter", zorder=5)
            elif key_s == "block":
                # FM 1-02.2 TacticalBlock：正交 T 形阻击线 + 居中 'B'
                lax.plot([x0 + 0.04, x1 - 0.04], [yc + 0.062, yc + 0.062], color=col_s, lw=1.9, solid_capstyle="butt", zorder=5)
                xm = 0.5 * (x0 + x1)
                lax.plot([xm, xm], [yc + 0.062, yc + 0.02], color=col_s, lw=1.8, zorder=5)
                lax.plot([xm, xm], [yc - 0.045, yc - 0.088], color=col_s, lw=1.8, zorder=5)
                lax.text(xm, yc - 0.012, "B", fontsize=7.6, fontweight="bold", family="DejaVu Sans",
                         color=col_s, ha="center", va="center", zorder=7)
            elif key_s == "barrier":
                # FM 1-02.2 ObstacleLine：连续三角锯齿障碍线
                sx_b = [x0, x0 + 0.07, x0 + 0.14, x0 + 0.21, x0 + 0.28, x0 + 0.35, x0 + 0.42, x0 + 0.49, x1]
                sy_b = [yc - 0.035, yc + 0.055, yc - 0.035, yc + 0.055, yc - 0.035, yc + 0.055, yc - 0.035, yc + 0.055, yc - 0.035]
                lax.plot(sx_b, sy_b, color=col_s, lw=1.55, solid_joinstyle="miter", zorder=5)
            elif key_s == "leader":
                lax.plot([x0 + 0.04, x1], [yc, yc], color="#64748B", lw=1.20, linestyle=(0, (2.2, 2.2)), zorder=5)
                lax.scatter([x0 + 0.04], [yc], s=22, facecolor="#FFFFFF", edgecolor="#475569", lw=1.1, zorder=6)
            lax.text(x1 + sym_tgap, yc, lbl_s, fontproperties=BOLD_FONT, fontsize=fs_sym, color="#1E293B", va="center")

        if sym_rows:
            for r_idx, (r_items, yc) in enumerate(zip(sym_rows, sym_ys)):
                cx = pad_x
                if r_idx == 0:
                    lax.text(cx, yc, prefix_txt, fontproperties=BOLD_FONT, fontsize=fs_sym, color="#475569", va="center")
                    cx += prefix_w
                for it, ew in r_items:
                    _draw_one_sym(cx, yc, it)
                    cx += ew + sym_gap

        # 细分割线 2：图例区 与 建制/底图/史源注释区
        lax.plot([0.20, W_map - 0.20], [y_sep2, y_sep2], color="#E2E8F0", lw=0.9, zorder=3)

        # 下区 1：建制对照（简洁单排）
        abbr_l1 = "建制对照：XXXX集团军/方面军｜XXX军｜XX D师/师团｜X B/Bs/MBs旅/独混｜III R/i团/日步联队｜II Bn/ibs营/日大队｜I Co/c连/日中队｜Pl排/日小队"
        lax.text(0.22, y_abbr, abbr_l1, fontproperties=SANS_FONT, fontsize=foot_fs, color="#1E293B", va="center")

        # 下区 2：底图、史源与注 —— 按真实物理宽度自动换行（2排，极长3排，绝不强行压扁！）
        clean_src = _re.sub(r"\[[SF]\d+[^\]]*\]", "", str(source_note or "")).strip(" /、,，;；")
        if not clean_src:
            clean_src = "国史馆电档 / 二史馆军档 / 日军联队大队史 / 地方志与将领年谱交叉核校"
        clean_note = _re.sub(r"\[[SF]\d+[^\]]*\]", "", str(extra_notes or "")).strip()
        if clean_note.startswith("注：") or clean_note.startswith("注:"):
            clean_note = clean_note[2:].strip()
        zone_hint = "（柔光县界底色：蓝=国军实控｜红=中共实控｜黄=日伪占领｜蓝红斜纹=联抗区）" if self._has_modern_backdrop else ""
        line_meta = f"底图：{self.basemap_label}{zone_hint} ｜ 史源：{clean_src}"
        line_note = f"注：{clean_note}" if clean_note else ""

        max_line_w = W_map - 0.48

        def _wrap_phys(text_s: str, fs_pt: float) -> list[str]:
            if not text_s:
                return []
            if _txt_w_in(text_s, fs_pt) <= max_line_w:
                return [text_s]
            out_ls = []
            rem = text_s
            while rem and _txt_w_in(rem, fs_pt) > max_line_w:
                cut = len(rem)
                for i in range(1, len(rem) + 1):
                    if _txt_w_in(rem[:i], fs_pt) > max_line_w:
                        cut = i - 1
                        break
                best_bp = -1
                for j in range(cut, max(10, cut - 28), -1):
                    if rem[j - 1] in ("｜", "；", "。", "，", "、", "/", " "):
                        best_bp = j
                        break
                if best_bp == -1:
                    best_bp = max(12, cut)
                out_ls.append(rem[:best_bp].rstrip("｜ "))
                rem = rem[best_bp:].lstrip("｜ ")
            if rem:
                out_ls.append(rem)
            return out_ls

        foot_lines = _wrap_phys(line_meta, foot_fs) + _wrap_phys(line_note, foot_fs)
        if len(foot_lines) <= 2:
            for txt_l, yf in zip(foot_lines, ys_f2):
                lax.text(0.22, yf, txt_l, fontproperties=SANS_FONT, fontsize=foot_fs, color="#475569", va="center")
        else:
            foot_lines = _wrap_phys(line_meta + ((" ｜ " + line_note) if line_note else ""), fs_3)[:3]
            for txt_l, yf in zip(foot_lines, ys_f3):
                lax.text(0.22, yf, txt_l, fontproperties=SANS_FONT, fontsize=fs_3, color="#475569", va="center")

        # v7.5 右侧底栏独立「严苛北约 FM 1-02.2 战术曲线图例框」（与左侧主底栏高度/底缘完全齐平，对齐右侧栏）
        if present_tc:
            tax = self.fig.add_axes([(M_left + W_map_orig + G_side) / W_fig, 0.14 / H_fig, W_side / W_fig, H_card / H_fig])
            H_box = H_card
            tax.set_xlim(0.0, W_side)
            tax.set_ylim(0.0, H_box)
            tax.axis("off")
            tax.add_patch(patches.FancyBboxPatch(
                (0.04, 0.04), W_side - 0.08, H_box - 0.08, boxstyle="round,pad=0.02,rounding_size=0.07",
                facecolor="#FFFFFF", edgecolor="#CBD5E1", lw=1.3, zorder=1,
            ))
            tax.text(0.22, H_box - 0.28, "战术曲线图例（严苛北约 FM 1-02.2）", fontproperties=BOLD_FONT, fontsize=10.4, color="#0F172A", va="center", zorder=4)
            tax.plot([0.20, W_side - 0.20], [H_box - 0.48, H_box - 0.48], color="#E2E8F0", lw=0.9, zorder=3)
            y_cur = H_box - 0.84
            dy_row = min(0.50, (H_box - 0.72) / max(len(present_tc), 1))
            col_s = "#0B4F8A"
            for k in present_tc:
                x0, x1 = 0.26, 1.16
                yc = y_cur
                if k == "defense":
                    t_s = np.linspace(0, 4 * math.pi, 80)
                    sx = np.linspace(x0, x1, 80)
                    sy = yc + 0.068 * np.abs(np.sin(t_s)) - 0.025
                    tax.fill_between(sx, yc - 0.085, yc - 0.015, color=col_s, alpha=0.14, zorder=4)
                    tax.plot(sx, sy, color=col_s, lw=2.35, zorder=5)
                    lbl = "防御战线 / 前沿 (FLOT)"
                elif k == "block":
                    xm = 0.5 * (x0 + x1)
                    tax.plot([x0 + 0.06, x1 - 0.06], [yc + 0.075, yc + 0.075], color=col_s, lw=2.6, zorder=5)
                    tax.plot([xm, xm], [yc + 0.075, yc + 0.028], color=col_s, lw=2.1, zorder=5)
                    tax.plot([xm, xm], [yc - 0.048, yc - 0.105], color=col_s, lw=2.1, zorder=5)
                    tax.text(xm, yc - 0.01, "B", fontsize=8.4, fontweight="bold", family="DejaVu Sans", color=col_s, ha="center", va="center", zorder=6)
                    lbl = "阻击线 (Tactical Block · B)"
                elif k == "encircle":
                    th_e = np.radians(np.linspace(55, 325, 48))
                    xm = 0.5 * (x0 + x1)
                    ex = xm + 0.30 * np.cos(th_e)
                    ey = yc + 0.105 * np.sin(th_e)
                    tax.plot(ex, ey, color="#B91C1C", lw=2.2, zorder=5)
                    for ang_d in (110, 165, 220, 275):
                        ar = math.radians(ang_d)
                        tax.plot([xm + 0.30 * math.cos(ar), xm + 0.21 * math.cos(ar)],
                                 [yc + 0.105 * math.sin(ar), yc + 0.068 * math.sin(ar)],
                                 color="#B91C1C", lw=1.5, zorder=5)
                    lbl = "遏制 / 反包围口袋 (Contain · C)"
                elif k == "barrier":
                    sx_b = np.linspace(x0, x1, 9)
                    sy_b = [yc - 0.042 if i % 2 == 0 else yc + 0.062 for i in range(9)]
                    tax.plot(sx_b, sy_b, color="#1E3A8A", lw=2.1, solid_joinstyle="miter", zorder=5)
                    lbl = "沉船/水雷封锁障碍线"
                tax.text(x1 + 0.14, yc, lbl, fontproperties=BOLD_FONT, fontsize=9.0, color="#1E293B", va="center", zorder=5)
                y_cur -= dy_row

    def _draw_target_faction_badges(self):
        """
        v5.6 在每个交战/空袭/坠机点位圆徽正下方，绘制极其精致的「缩小版各参战势力旗帜」微型托盘：
          - 严格绑定本图实际出场的准确年代旗帜/臂章/航空队徽（中国空军单独行动仅用青天白日机徽，中美混合团带中美国旗）；
          - 每点精选 2–3 面最核心参战方迷你旗，并登记为硬避让框，确保与文字 0 重叠。
        """
        if not self._target_points:
            return
        ax = self.ax

        all_u = self._all_units_meta or self._pending_units
        all_ccp = list(self._present_ccp_flags)
        all_jp = list(self._present_jp_flags)
        all_rng = list(self._present_rng_flags)
        all_facs = set(self._present_factions)
        for rec in all_u:
            all_facs.add(rec["aff"])
            for cf in rec["flag_seq"]:
                if rec["aff"] == "ccp" and cf and cf != "none":
                    nc = "patch_18ga" if cf == "8ra" else ("patch_n4a_1941" if cf == "n4a" else cf)
                    if nc not in all_ccp:
                        all_ccp.append(nc)
                elif rec["aff"] == "jp" and cf in ("ija", "ijn") and cf not in all_jp:
                    all_jp.append(cf)
                elif rec["aff"] == "rng" and cf and cf != "none":
                    nr = "rng_wuse" if cf in ("rng_wuse", "wuse", "weixin") else ("rng_post43" if cf == "rng_post43" else "rng_pre43")
                    if nr not in all_rng:
                        all_rng.append(nr)

        n4a_fl = next((f for f in all_ccp if "n4a" in f), None)
        balu_fl = next((f for f in all_ccp if any(k in f for k in ("balu", "18ga", "shanzong"))), None)
        ccp_default = n4a_fl or balu_fl or "patch_n4a_1941"
        rng_fl = all_rng[0] if all_rng else None
        jp_land = "ija" if "ija" in all_jp else None
        jp_navy = "ijn" if "ijn" in all_jp else None
        has_axis = bool(jp_land or jp_navy or rng_fl)
        has_lk_pre = "liankang" in all_facs
        has_lk_post = "liankang_post" in all_facs

        unit_infos = []
        for rec in all_u:
            fseq = list(rec["flag_seq"])
            if not fseq:
                continue
            if rec["aff"] == "usaaf":
                if any(f.startswith("patch_cacw") for f in fseq):
                    core = ["roc_nat", "us_ww2"]
                else:
                    core = ["us_ww2"]
                    spec = next((f for f in reversed(fseq) if f in _ROUND_EMBLEMS and f != "patch_usaaf_hq"), None)
                    if spec:
                        core.append(spec)
                    elif "patch_usaaf_hq" in fseq:
                        core.append("patch_usaaf_hq")
            elif "jp_roundel" in fseq:
                core = [fseq[0], "jp_roundel"]
            elif rec["aff"] == "liankang":
                core = ["patch_liankang"]
            elif any(f.startswith("patch_cacw") for f in fseq):
                core = ["roc_nat", "us_ww2"]
            elif "rocaf_roundel" in fseq:
                core = ["rocaf_roundel"]
            elif "rocn_jack" in fseq:
                core = ["rocn_jack"]
            else:
                core = [fseq[0]]
            unit_infos.append({
                "aff": rec["aff"],
                "pos": (rec["orig_cx"], rec["orig_cy"]),
                "target": rec["target_merc"],
                "core": core,
                "fseq": fseq,
                "label": rec["label"] + " " + rec["sublabel"],
            })

        def _add_unique(lst, fl):
            if fl and fl != "none":
                rf = _ICON_ALIASES.get(fl, fl)
                if rf not in lst:
                    lst.append(rf)

        def _flag_side(fl: str) -> str:
            if fl in ("ija", "ijn", "jp_roundel", "rng_wuse", "rng_pre43", "rng_post43", "rng"):
                return "axis"
            if fl in ("nra", "roc_nat", "rocaf_roundel", "rocn_jack", "patch_rocn_ww2") or fl.startswith("patch_rocaf"):
                return "nra"
            if fl.startswith("patch_n4a") or fl.startswith("patch_balu") or fl in ("patch_18ga", "patch_shanzong"):
                return "ccp"
            if fl in ("patch_liankang",):
                return "liankang"
            if fl == "us_ww2" or fl.startswith(("patch_usaaf", "patch_14af", "patch_5af", "patch_20af", "patch_cacw", "patch_43bg", "patch_63bs", "patch_308bg", "patch_23fg", "patch_saco")):
                return "ally"
            return "other"

        import re as _re_t
        mr_b = self.span_x * 0.0178
        mr_a = self.span_x * 0.0188
        fw_m = self.span_x * 0.0148
        fh_m = fw_m * 0.67
        gap_m = self.span_x * 0.0024
        pad_x = self.span_x * 0.0026
        pad_y = self.span_x * 0.0020
        placed_badge_boxes = []

        # 明确属于国共磨擦战的历史地名/关键词（仅此类点位或无日伪军图才允许将 nra 与 ccp 配为对手）
        _kmt_ccp_clash_kw = (
            "黄桥", "郭村", "曹甸", "半塔集", "山子头", "郑潭口", "程道口",
            "墩头", "讨陈", "溱潼", "章郭", "李堡", "营溪", "姜堰", "安河",
            "沙二截", "张庄", "陈泰运", "韩德勤", "李守维", "翁达", "王光夏", "张星柄",
            "高邮湖东", "金吾庄", "车逻", "苏北磨擦", "磨擦", "5纵进占", "10.9 5纵"
        )

        for (tx, ty, kind, lbl) in self._target_points:
            # 防御性边界护栏：若目标点位于主视口之外则绝不强行把迷你势力旗托盘压到边框死角
            if not (self.mx_min <= tx <= self.mx_max and self.my_min <= ty <= self.my_max):
                continue
            chosen = []
            # 1) 直接以 target_pt 指向该点的单位
            for ui in unit_infos:
                if ui["target"] is not None:
                    if math.hypot(ui["target"][0] - tx, ui["target"][1] - ty) < self.span_x * 0.042:
                        for f in ui["core"]:
                            _add_unique(chosen, f)

            # 2) 起止端落在该点附近的作战箭头
            for am in self._arrow_meta:
                d_end = math.hypot(am["end"][0] - tx, am["end"][1] - ty)
                d_sta = math.hypot(am["start"][0] - tx, am["start"][1] - ty)
                if min(d_end, d_sta) < self.span_x * 0.052:
                    if am["flags"]:
                        for f in am["flags"]:
                            _add_unique(chosen, f)
                    elif am["flag"]:
                        _add_unique(chosen, am["flag"])
                    else:
                        c_hex = am["color"].upper()
                        if c_hex == "#B91C1C":
                            _add_unique(chosen, ccp_default)
                        elif c_hex == "#0B4F8A":
                            _add_unique(chosen, "nra")
                        elif c_hex == "#065F46":
                            _add_unique(chosen, "us_ww2")
                        elif c_hex == "#92400E":
                            if rng_fl and (not jp_land or any(k in lbl for k in ("和平军", "伪", "王清瀚", "潘干臣", "吴漱泉", "赵云祥", "马佑铭", "谷振之", "孔瑞五", "蔡鑫元", "李长江"))):
                                _add_unique(chosen, rng_fl)
                            elif jp_land:
                                _add_unique(chosen, jp_land)
                            elif rng_fl:
                                _add_unique(chosen, rng_fl)

            # 2.5) 核心地名反查：若本点地名明确出现在出场单位卡片（番号+副标）中，自动精确关联该单位
            base_place = _re_t.split(r"[（(]", lbl)[0].strip()
            place_tokens = [tok.strip() for tok in _re_t.split(r"[/、·—\-\s]+", base_place) if len(tok.strip()) >= 2]
            if place_tokens:
                for ui in unit_infos:
                    if any(tok in ui["label"] for tok in place_tokens):
                        for f in ui["core"]:
                            _add_unique(chosen, f)

            # 3) 精准语义绑定（严格匹配本图年代旗帜 + 空军规则：ROCAF单动用机徽，CACW用中美国旗）
            if any(k in lbl for k in ("5纵", "18GA", "八路", "滨海", "中田", "安东卫", "海头")):
                if balu_fl:
                    _add_unique(chosen, balu_fl)
            if any(k in lbl for k in ("新四军", "N4A", "苏中", "淮北", "盐阜", "两淮", "车桥", "黄桥", "郭村", "曹甸", "刘老庄", "八滩", "七里沟", "三垛河口", "大四套", "林宫渡", "合德", "叶圩", "板闸", "大中集", "三仓", "丰利", "民兵", "救3人", "救5人", "助共")):
                if n4a_fl:
                    _add_unique(chosen, n4a_fl)
            if "联抗" in lbl or "仇湖" in lbl or "墩头" in lbl:
                if has_lk_pre or has_lk_post:
                    _add_unique(chosen, "patch_liankang")
            if "CACW" in lbl:
                _add_unique(chosen, "roc_nat")
                _add_unique(chosen, "us_ww2")
            elif "ROCAF" in lbl or "苏航" in lbl:
                _add_unique(chosen, "rocaf_roundel")
            elif "ROCN" in lbl or "八圩港" in lbl:
                _add_unique(chosen, "rocn_jack")
            elif any(k in lbl for k in ("国军", "89A", "117D", "33D", "57A", "46A", "28D", "111D", "112D", "193R", "194R", "198R", "698R", "702R", "税警", "李守维", "翁达", "韩德勤", "李明扬", "陈泰运", "张星柄", "兴化", "湖垛", "娄夏庄", "石塘", "金吾庄", "程道口", "郑潭口", "山子头")):
                if "nra" in all_facs:
                    _add_unique(chosen, "nra")
            if any(k in lbl for k in ("B-29", "42-6264", "金桥村")):
                _add_unique(chosen, "us_ww2")
                if any("patch_20af" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "patch_20af")
            elif any(k in lbl for k in ("B-24", "宋季港", "5AF", "43BG")):
                _add_unique(chosen, "us_ww2")
                if any("patch_5af" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "patch_5af")
                if any("patch_63bs" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "patch_63bs")
                elif any("patch_43bg" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "patch_43bg")
            elif any(k in lbl for k in ("308BG", "口岸", "天平桥", "须磨")):
                if any("patch_308bg" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "us_ww2")
                    _add_unique(chosen, "patch_308bg")
                if any("ijn" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "ijn")
            elif any(k in lbl for k in ("美机", "盟机", "14AF")):
                _add_unique(chosen, "us_ww2")
            if any(k in lbl for k in ("日军", "日伪", "日坦", "日艇", "日援", "5AA", "3FD", "木更津", "鹿屋", "海航", "陆航", "三泽", "金井", "米森", "杉原", "中田", "清水", "山本", "90MBs", "60ibs", "57ibs")):
                if any(k in lbl for k in ("海航", "木更津", "鹿屋", "须磨", "水机")):
                    _add_unique(chosen, "ijn")
                elif jp_land or any("ija" in u["fseq"] for u in unit_infos):
                    _add_unique(chosen, "ija")
            if any(k in lbl for k in ("和平军", "伪", "绥靖", "维持会", "李长江", "王清瀚", "马佑铭", "潘干臣", "吴漱泉", "赵云祥", "徐继泰", "谷振之", "孔瑞五", "蔡鑫元", "建国号")):
                if rng_fl:
                    _add_unique(chosen, rng_fl)

            # v7.4 空袭点铁律（「空袭的就不用 vs 了，表明是谁炸的就行了！」）：
            # 除明确标注双方空战/防空交火（如扬州空激战、八圩港ROCN防空）外，一切空袭/轰炸/布雷点一律直接标出轰炸实施方，绝不用 vs.！
            is_air_dogfight = (kind == "airstrike") and any(k in lbl for k in ("空激战", "空战", "防空"))
            is_pure_bomb_battle = (kind == "battle") and any(k in lbl for k in ("连炸", "空袭车站", "炸车站机场")) and not any(k in lbl for k in ("被俘", "破城", "攻坚", "伏击", "保卫战"))
            is_axis_infight = any(k in lbl for k in ("诱杀48名和平军", "防600和平军", "日伪内讧"))
            if (kind == "airstrike" and not is_air_dogfight) or is_pure_bomb_battle:
                chosen = []
                if "CACW" in lbl or ("45.1元旦" in lbl) or ("20余波" in lbl) or ("ROCAF/美机" in lbl):
                    _add_unique(chosen, "roc_nat")
                    _add_unique(chosen, "us_ww2")
                elif any(k in lbl for k in ("308BG", "口岸", "天平桥", "须磨")):
                    _add_unique(chosen, "us_ww2")
                    if any("patch_308bg" in u["fseq"] for u in unit_infos):
                        _add_unique(chosen, "patch_308bg")
                    elif any("patch_14af" in u["fseq"] for u in unit_infos):
                        _add_unique(chosen, "patch_14af")
                    else:
                        _add_unique(chosen, "patch_usaaf_hq")
                elif any(k in lbl for k in ("美机", "盟机", "14AF")):
                    _add_unique(chosen, "us_ww2")
                    if any("patch_14af" in u["fseq"] for u in unit_infos):
                        _add_unique(chosen, "patch_14af")
                    else:
                        _add_unique(chosen, "patch_usaaf_hq")
                elif "ROCAF" in lbl or "苏航" in lbl:
                    _add_unique(chosen, "rocaf_roundel")
                elif any(k in lbl for k in ("海航", "水机", "木更津", "鹿屋", "能登吕", "连云港", "高邮", "南通", "海门", "涟水北")):
                    _add_unique(chosen, "ijn")
                    _add_unique(chosen, "jp_roundel")
                else:
                    _add_unique(chosen, "ija")
                    _add_unique(chosen, "jp_roundel")
                is_single_event = True
            else:
                # 4) 严谨跨阵营对手补齐（严防同阵营2图标跳过对手补齐，或 sidebar_only 部队缺席）：
                is_single_event = (kind == "crash") or any(k in lbl for k in ("会师", "起义", "迫降", "坠", "跳伞", "失事", "投汪"))
                is_kmt_ccp_clash = any(k in lbl for k in _kmt_ccp_clash_kw)
                if is_kmt_ccp_clash and not is_single_event:
                    if not any(k in lbl for k in ("日军", "日伪", "毒气", "和平军", "伪", "炸", "机")):
                        chosen = [f for f in chosen if _flag_side(f) != "axis"]
                    cur_sides_kc = {_flag_side(f) for f in chosen}
                    if "ccp" not in cur_sides_kc and "ccp" in all_facs:
                        _add_unique(chosen, ccp_default)
                    if "nra" not in cur_sides_kc and "nra" in all_facs:
                        _add_unique(chosen, "nra")

                def _has_valid_opp(fl_list) -> bool:
                    ss = {_flag_side(f) for f in fl_list}
                    if is_axis_infight:
                        return any(f in ("ija", "ijn") for f in fl_list) and any(f.startswith("rng") for f in fl_list)
                    return (
                        ("axis" in ss and bool(ss & {"nra", "ccp", "liankang", "ally"}))
                        or ({"ccp", "nra"} <= ss)
                        or ({"liankang", "nra"} <= ss)
                    )

                if not _has_valid_opp(chosen) and not is_single_event and not is_axis_infight:
                    sorted_u = sorted(unit_infos, key=lambda u: math.hypot(u["pos"][0] - tx, u["pos"][1] - ty)) if unit_infos else []
                    cur_sides = {_flag_side(f) for f in chosen}
                    has_anti_jp = bool(cur_sides & {"nra", "ccp", "liankang", "ally"})
                    has_axis_chosen = ("axis" in cur_sides)
                    if has_axis and not is_kmt_ccp_clash:
                        if has_anti_jp and not has_axis_chosen:
                            prefer_jp = bool(jp_land or jp_navy) and not any(k in lbl for k in ("和平军", "伪", "维持会", "绥靖", "王清瀚", "潘干臣", "吴漱泉", "赵云祥", "马佑铭", "徐继泰", "李长江", "孙良诚", "孔瑞五", "蔡鑫元", "谷振之"))
                            is_naval_lbl = any(k in lbl for k in ("海航", "水机", "须磨", "炮舰", "舰", "海战", "口岸", "江阴", "八圩港", "木更津", "鹿屋", "能登吕"))
                            for u in sorted_u:
                                if prefer_jp and u["aff"] != "jp":
                                    continue
                                if prefer_jp and not is_naval_lbl and jp_land and u["core"][0] == "ijn":
                                    continue
                                if u["aff"] in ("jp", "rng"):
                                    for f in u["core"]:
                                        _add_unique(chosen, f)
                                    break
                            if not any(_flag_side(f) == "axis" for f in chosen):
                                for u in sorted_u:
                                    if u["aff"] in ("jp", "rng"):
                                        for f in u["core"]:
                                            _add_unique(chosen, f)
                                        break
                            if not any(_flag_side(f) == "axis" for f in chosen):
                                fallback_ax = (jp_land or jp_navy or rng_fl) if prefer_jp else (rng_fl or jp_land or jp_navy)
                                if fallback_ax:
                                    _add_unique(chosen, fallback_ax)
                        elif has_axis_chosen and not has_anti_jp:
                            for u in sorted_u:
                                if u["aff"] in ("nra", "ccp", "liankang", "liankang_post", "usaaf"):
                                    for f in u["core"]:
                                        _add_unique(chosen, f)
                                    break
                            if not any(_flag_side(f) in ("nra", "ccp", "liankang", "ally") for f in chosen):
                                # 兜底：若本图抗日主力全部走 sidebar_only=True 未在图面画兵标，则从 all_facs 补入精确阵营旗
                                if "ccp" in all_facs and ("nra" not in all_facs or any(k in lbl for k in ("伏击", "破城", "盐城", "芦家滩", "淮阴", "车桥", "反扫荡"))):
                                    _add_unique(chosen, ccp_default)
                                elif "nra" in all_facs:
                                    _add_unique(chosen, "nra")
                                elif "ccp" in all_facs:
                                    _add_unique(chosen, ccp_default)
                                elif "liankang" in all_facs:
                                    _add_unique(chosen, "patch_liankang")
                                elif "usaaf" in all_facs:
                                    _add_unique(chosen, "us_ww2")
                    if not _has_valid_opp(chosen):
                        cur_sides = {_flag_side(f) for f in chosen}
                        for u in sorted_u:
                            if _has_valid_opp(chosen):
                                break
                            f0 = u["core"][0]
                            s0 = _flag_side(f0)
                            if has_axis and not is_kmt_ccp_clash:
                                if ("nra" in cur_sides and s0 == "ccp") or ("ccp" in cur_sides and s0 == "nra"):
                                    continue
                                if "axis" in cur_sides and s0 == "axis":
                                    continue
                            if f0 not in chosen:
                                _add_unique(chosen, f0)
                                cur_sides.add(s0)

            if not chosen:
                continue

            # v6.2 严格按用户规范：战斗/空袭点采用「旗帜 vs. 旗帜」格式排版；坠机/会师/起义等单方事件单排显示
            fw_m_u = self.span_x * 0.0172
            fh_m_u = fw_m_u * 0.67
            gap_m_u = self.span_x * 0.0024
            vs_w = self.span_x * 0.0185

            def _dim_of(ft):
                if ft in _ROUND_EMBLEMS:
                    d = fh_m_u * 1.18
                    return (ft, d, d)
                return (ft, fw_m_u, fh_m_u)

            use_vs = False
            left_flags, right_flags = [], []
            if not is_single_event and len(chosen) >= 2:
                axis_fs = [f for f in chosen if _flag_side(f) == "axis"]
                non_axis_fs = [f for f in chosen if _flag_side(f) != "axis"]
                if axis_fs and non_axis_fs:
                    if "roc_nat" in non_axis_fs and "us_ww2" in non_axis_fs:
                        left_flags = ["roc_nat", "us_ww2"]
                    else:
                        left_flags = [non_axis_fs[0]]
                    right_flags = [axis_fs[0]]
                    use_vs = True
                else:
                    # 严禁盟友互打（nra vs ally）或国旗打自身队徽（ally vs other）：仅允许合法对立阵营组画 vs.！
                    if is_axis_infight:
                        jp_f = next((f for f in chosen if f in ("ija", "ijn")), None)
                        rng_f = next((f for f in chosen if f.startswith("rng")), None)
                        if jp_f and rng_f:
                            left_flags = [jp_f]
                            right_flags = [rng_f]
                            use_vs = True
                    if not use_vs:
                        _valid_hostile_pairs = {
                            frozenset(("ccp", "nra")),
                            frozenset(("liankang", "nra")),
                        }
                        s_first = _flag_side(chosen[0])
                        opp = next(
                            (f for f in chosen[1:] if frozenset((s_first, _flag_side(f))) in _valid_hostile_pairs),
                            None,
                        )
                        if opp is not None:
                            left_flags = [chosen[0]]
                            right_flags = [opp]
                            use_vs = True

            if use_vs:
                l_dims = [_dim_of(f) for f in left_flags]
                r_dims = [_dim_of(f) for f in right_flags]
                lw_tot = sum(d[1] for d in l_dims) + gap_m_u * max(len(l_dims) - 1, 0)
                rw_tot = sum(d[1] for d in r_dims) + gap_m_u * max(len(r_dims) - 1, 0)
                tot_w = lw_tot + vs_w + rw_tot
                max_h = max([d[2] for d in l_dims + r_dims])
            else:
                chosen = chosen[:2]
                dims = [_dim_of(f) for f in chosen]
                tot_w = sum(d[1] for d in dims) + gap_m_u * max(len(dims) - 1, 0)
                max_h = max(d[2] for d in dims)

            mr_cur = mr_b if kind == "battle" else mr_a
            pw = tot_w + 2 * pad_x * 1.25
            ph = max_h + 2 * pad_y * 1.25

            # 八方位智能优选防互撞 & 严防贴底挤出 oob（切记不要重叠！）
            x_lo = self.mx_min + pw * 0.5 + self.span_x * 0.014
            x_hi = self.mx_max - pw * 0.5 - self.span_x * 0.014
            y_lo = self.my_min + ph * 0.5 + self.span_y * 0.014
            y_hi = self.my_max - ph * 0.5 - self.span_y * 0.014
            gap_r = self.span_x * 0.0026
            c_bot = (tx, ty - mr_cur - ph * 0.5 - gap_r)
            c_top = (tx, ty + mr_cur + ph * 0.5 + gap_r)
            c_rgt = (tx + mr_cur + pw * 0.5 + gap_r, ty)
            c_lft = (tx - mr_cur - pw * 0.5 - gap_r, ty)
            c_br = (tx + mr_cur * 0.8 + pw * 0.45, ty - mr_cur - ph * 0.5 - gap_r)
            c_bl = (tx - mr_cur * 0.8 - pw * 0.45, ty - mr_cur - ph * 0.5 - gap_r)
            c_tr = (tx + mr_cur * 0.8 + pw * 0.45, ty + mr_cur + ph * 0.5 + gap_r)
            c_tl = (tx - mr_cur * 0.8 - pw * 0.45, ty + mr_cur + ph * 0.5 + gap_r)
            if (ty - mr_cur - ph - gap_r) < (self.my_min + self.span_y * 0.055):
                cand_pos = [c_top, c_rgt, c_lft, c_tr, c_tl, c_bot, c_br, c_bl]
            else:
                cand_pos = [c_bot, c_top, c_rgt, c_lft, c_br, c_bl, c_tr, c_tl]

            avoid_boxes = list(self._hard_data_boxes) + placed_badge_boxes
            best_xy = None
            best_pen = 1e30
            for (ccx, ccy) in cand_pos:
                clx = max(x_lo, min(x_hi, ccx))
                cly = max(y_lo, min(y_hi, ccy))
                cand_b = (clx - pw * 0.5, cly - ph * 0.5, clx + pw * 0.5, cly + ph * 0.5)
                pen = sum(_rect_intersect_area(cand_b, ab) for ab in avoid_boxes)
                pen += math.hypot(clx - ccx, cly - ccy) * 0.5
                if pen < best_pen:
                    best_pen = pen
                    best_xy = (clx, cly)
                if pen <= 1e-6:
                    break

            cx_t, cy_t = best_xy
            px0 = cx_t - pw * 0.5
            py0 = cy_t - ph * 0.5
            ax.add_patch(patches.FancyBboxPatch(
                (px0, py0), pw, ph,
                boxstyle=f"round,pad=0,rounding_size={self.span_x * 0.0030}",
                facecolor=(1, 1, 1, 0.95), edgecolor="#94A3B8", lw=0.85, zorder=19.6
            ))
            cur_x = cx_t - tot_w * 0.5
            if use_vs:
                for ft, iw, ih in l_dims:
                    self._draw_flag(ax, cur_x, cy_t - ih * 0.5, iw, ih, ft, zorder=20.2)
                    cur_x += iw + gap_m_u
                cur_x -= gap_m_u
                ax.text(cur_x + vs_w * 0.5, cy_t, "vs.", fontsize=8.4, fontweight="bold",
                        family="DejaVu Sans", color="#991B1B", ha="center", va="center", zorder=20.5)
                cur_x += vs_w
                for ft, iw, ih in r_dims:
                    self._draw_flag(ax, cur_x, cy_t - ih * 0.5, iw, ih, ft, zorder=20.2)
                    cur_x += iw + gap_m_u
            else:
                for ft, iw, ih in dims:
                    self._draw_flag(ax, cur_x, cy_t - ih * 0.5, iw, ih, ft, zorder=20.2)
                    cur_x += iw + gap_m_u
            b_rect = (px0, py0, px0 + pw, py0 + ph)
            placed_badge_boxes.append(b_rect)
            self._hard_data_boxes.append(b_rect)
            # 同步将战斗点实际绘出的参战旗登记进底栏图例（保证图上出现的每面旗皆有图释）
            drawn_fs = (left_flags + right_flags) if use_vs else [d[0] for d in dims]
            for df in drawn_fs:
                rf = _ICON_ALIASES.get(df, df)
                if rf == "nra":
                    self._present_factions.add("nra")
                elif rf in ("ija", "ijn"):
                    self._present_factions.add("jp")
                    if rf not in self._present_jp_flags:
                        self._present_jp_flags.append(rf)
                elif rf in ("rng_wuse", "rng_pre43", "rng_post43"):
                    self._present_factions.add("rng")
                    if rf not in self._present_rng_flags:
                        self._present_rng_flags.append(rf)
                elif rf == "patch_liankang":
                    self._present_factions.add("liankang")
                elif rf.startswith("patch_n4a") or rf.startswith("patch_balu") or rf in ("patch_18ga", "patch_shanzong"):
                    self._present_factions.add("ccp")
                    if rf not in self._present_ccp_flags:
                        self._present_ccp_flags.append(rf)

    def _draw_city_garrison_flags(self):
        """
        v7.1 全视口民国县城与普通地名实控方 logo 挂载引擎：
          - 为每个非战斗普通地名及所有自动补标的视口县城，精放 1 面当期精确年月的实控方历史真品旗帜/臂章；
          - 自动执行「内圈 8 方位 → 外圈 12 方位(+极细引导线)」双环零碰撞避让，密集区绝不轻言漏挂也绝不硬叠；
          - 每绘制一枚实控方旗帜即同步登记至底栏动态图例，确保图上出现的每一面实控 logo 皆有图释！
        """
        if not self._city_garrison_points or not self.map_year:
            return
        ax = self.ax
        pad_x_base = self.span_x * 0.0022
        pad_y_base = self.span_x * 0.0018

        def _register_legend_flag(rf: str):
            if rf == "nra":
                self._present_factions.add("nra")
            elif rf in ("ija", "ijn"):
                self._present_factions.add("jp")
                if rf not in self._present_jp_flags:
                    self._present_jp_flags.append(rf)
            elif rf in ("rng_wuse", "rng_pre43", "rng_post43"):
                self._present_factions.add("rng")
                if rf not in self._present_rng_flags:
                    self._present_rng_flags.append(rf)
            elif rf == "patch_liankang":
                self._present_factions.add("liankang")
            elif rf.startswith("patch_n4a") or rf.startswith("patch_balu") or rf in ("patch_18ga", "patch_shanzong"):
                self._present_factions.add("ccp")
                if rf not in self._present_ccp_flags:
                    self._present_ccp_flags.append(rf)

        # 手工配置主城优先排位，随后排自动补标背景县城
        ordered = sorted(self._city_garrison_points, key=lambda rec: 1 if rec[2] == "auto_county" else 0)
        placed_city_flags = []
        for rec in ordered:
            x, y, kind, label, r_dot = rec[:5]
            explicit_fl = rec[5] if len(rec) >= 6 else ""
            if not (self.mx_min <= x <= self.mx_max and self.my_min <= y <= self.my_max):
                continue
            fl = explicit_fl or _lookup_place_garrison_flag(
                label, self.map_year,
                present_ccp_flags=self._present_ccp_flags,
                present_rng_flags=self._present_rng_flags,
                map_month=self.map_month,
            )
            if not fl:
                continue
            rf = _ICON_ALIASES.get(fl, fl)
            is_auto = (kind == "auto_county")
            fw_c = self.span_x * (0.0162 if is_auto else 0.0195)
            fh_c = fw_c * 0.68
            pad_x = pad_x_base * (0.85 if is_auto else 1.0)
            pad_y = pad_y_base * (0.85 if is_auto else 1.0)
            if rf in _ROUND_EMBLEMS:
                iw = fh_c * 1.22
                ih = iw
            else:
                iw, ih = fw_c, fh_c
            extra_top = ih * 0.36 if rf in ("rng", "rng_pre43") else 0.0
            pw = iw + 2.0 * pad_x
            ph = ih + extra_top + 2.0 * pad_y

            x_lo = self.mx_min + pw * 0.5 + self.span_x * 0.010
            x_hi = self.mx_max - pw * 0.5 - self.span_x * 0.010
            y_lo = self.my_min + ph * 0.5 + self.span_y * 0.010
            y_hi = self.my_max - ph * 0.5 - self.span_y * 0.010
            gap_c = self.span_x * (0.0024 if is_auto else 0.0030)
            # 内圈 8 方位（紧贴县城圆点）
            ring1 = [
                (x - r_dot - pw * 0.5 - gap_c, y),
                (x, y - r_dot - ph * 0.5 - gap_c),
                (x + r_dot + pw * 0.5 + gap_c, y),
                (x, y + r_dot + ph * 0.5 + gap_c),
                (x - r_dot - pw * 0.5 - gap_c, y - r_dot - ph * 0.42),
                (x + r_dot + pw * 0.5 + gap_c, y - r_dot - ph * 0.42),
                (x - r_dot - pw * 0.5 - gap_c, y + r_dot + ph * 0.42),
                (x + r_dot + pw * 0.5 + gap_c, y + r_dot + ph * 0.42),
            ]
            # 外圈 12 方位（内圈全满时启用）与第三圈 16 方位（极端密集区兜底，确保所有县城 100% 必挂实控 logo）
            r2x = r_dot + pw * 1.05 + gap_c * 2.2
            r2y = r_dot + ph * 1.15 + gap_c * 2.2
            ring2 = [
                (x + r2x * math.cos(math.radians(a)), y + r2y * math.sin(math.radians(a)))
                for a in range(0, 360, 30)
            ]
            r3x = r_dot + pw * 1.75 + gap_c * 3.2
            r3y = r_dot + ph * 1.90 + gap_c * 3.2
            ring3 = [
                (x + r3x * math.cos(math.radians(a)), y + r3y * math.sin(math.radians(a)))
                for a in range(0, 360, 22)
            ]
            avoid_boxes = list(self._hard_data_boxes) + placed_city_flags
            best_xy = None
            best_pen = 1e30
            used_outer = False
            for ring_idx, ring in enumerate((ring1, ring2, ring3)):
                for (ccx, ccy) in ring:
                    clx = max(x_lo, min(x_hi, ccx))
                    cly = max(y_lo, min(y_hi, ccy))
                    cand_b = (clx - pw * 0.5, cly - ph * 0.5, clx + pw * 0.5, cly + ph * 0.5)
                    pen = sum(_rect_intersect_area(cand_b, ab) for ab in avoid_boxes)
                    pen += math.hypot(clx - ccx, cly - ccy) * 0.5
                    if pen < best_pen:
                        best_pen = pen
                        best_xy = (clx, cly)
                        used_outer = (ring_idx >= 1)
                    if pen <= 1e-6:
                        break
                if best_pen <= 1e-6:
                    break
            # 若极端拥挤连三圈 36 方位都严重碰撞硬障碍，宁可跳过也不硬叠破坏版面！
            if best_xy is None or best_pen > (pw * ph * 0.08):
                continue
            cx_f, cy_f = best_xy
            px0 = cx_f - pw * 0.5
            py0 = cy_f - ph * 0.5
            if used_outer and math.hypot(cx_f - x, cy_f - y) > (r_dot + pw * 0.7):
                ax.plot([x, cx_f], [y, cy_f], color="#64748B", lw=0.75, ls=":", alpha=0.80, zorder=18.5)
            ax.add_patch(patches.FancyBboxPatch(
                (px0, py0), pw, ph,
                boxstyle=f"round,pad=0,rounding_size={self.span_x * 0.0022}",
                facecolor=(1, 1, 1, 0.90 if is_auto else 0.93),
                edgecolor="#94A3B8" if is_auto else "#64748B",
                lw=0.62 if is_auto else 0.78, zorder=19.0
            ))
            fy = py0 + pad_y
            self._draw_flag(ax, cx_f - iw * 0.5, fy, iw, ih, rf, zorder=19.5)
            f_rect = (px0, py0, px0 + pw, py0 + ph)
            placed_city_flags.append(f_rect)
            self._hard_data_boxes.append(f_rect)
            _register_legend_flag(rf)

    def _prepare_chronicle_and_labels(self):
        """
        v7.0 时间轴排序 + 地图铭牌编号联动引擎：
          - 对全图所有战斗/空袭/坠机点、箭头行动、含史事括号城池按 (年,月,日) 严格升序排列；
          - 依次分配清晰序号 ①②③④…，自动回填至地图战斗两行铭牌（「① 地名/战斗名\n日期」）与箭头简洁日期胶囊（「② 1940.9.30」），
            确保左图与右侧纯文字纪要栏 100% 一一精准呼应！
        """
        # 从主标题提取本图默认时段（仅在极少数未带具体月日的战斗点/箭头上做兜底，杜绝空日期）
        m_span = _re_mod.search(r"(193[789]|194[0-5])年(\d{1,2}(?:[—–\-]\d{1,2})?月)?", self.title or "")
        if m_span:
            fallback_date = f"{m_span.group(1)}.{m_span.group(2)}" if m_span.group(2) else f"{m_span.group(1)}年"
        else:
            fallback_date = f"{self.map_year}年" if self.map_year else ""

        # 稳定排序：按 (sort_key, 战斗点优先于箭头)
        prio_src = {"battle": 0, "arrow": 1, "city_note": 2}
        self._chronicle_items.sort(key=lambda x: (x["sort_key"], prio_src.get(x["source"], 9)))
        seq = 0
        self._sorted_chronicle = []
        for item in self._chronicle_items:
            seq += 1
            seq_s = _fmt_seq_num(seq)
            ref = item.get("label_ref")
            if item["source"] == "battle" and ref is not None:
                plaque = _build_battle_plaque(item["raw_text"], item.get("city_kind", "battle"), self.map_year, seq)
                if "\n" not in plaque and fallback_date:
                    plaque = f"{plaque}\n{fallback_date}"
                ref["text"] = plaque
            elif item["source"] == "arrow" and ref is not None:
                d_s = item.get("date_str", "") or fallback_date
                ref["text"] = f"{seq_s} {d_s}" if d_s else seq_s
            self._sorted_chronicle.append((seq_s, item))

    def _render_chronicle_sidebar(self):
        """
        v7.0 右侧独立纯文字【战事纪要（按时间排序）】专栏（不遮挡地图一像素！）：
          - 纯干净文字排版（无花哨方框卡片、不重叠、按时间严格升序）；
          - 上段：战事与行动纪要（①②③…与地图战斗点/箭头一一对应）；
          - 下段：参战部队与指挥简录（完整保留地图上省略的指挥官、编制与战果细节，一字不漏！）。
        """
        W_fig, H_fig, M_left, M_right, H_top, H_bot, W_map, H_map, G_side, W_side, W_total = self._layout
        x_side = M_left + W_map + G_side
        sax = self.fig.add_axes([x_side / W_fig, H_bot / H_fig, W_side / W_fig, H_map / H_fig])
        sax.set_xlim(0.0, W_side)
        sax.set_ylim(0.0, H_map)
        sax.set_aspect("equal", adjustable="box")
        sax.axis("off")

        # 素雅纯净淡纸底 + 极细浅灰边界（不喧宾夺主）
        sax.add_patch(patches.FancyBboxPatch(
            (0.02, 0.02), W_side - 0.04, H_map - 0.04,
            boxstyle="round,pad=0.01,rounding_size=0.06",
            facecolor="#FCFBFA", edgecolor="#CBD5E1", lw=1.1, zorder=1
        ))

        def _tw(s: str, fs_pt: float) -> float:
            w = 0.0
            for ch in s:
                if ord(ch) > 127:
                    w += fs_pt / 72.0 * 1.13
                elif ch in " ()[].,-·/:":
                    w += fs_pt / 72.0 * 0.44
                else:
                    w += fs_pt / 72.0 * 0.65
            return w

        def _wrap(s: str, max_w: float, fs_pt: float, indent: str = "   "):
            if not s:
                return []
            out = []
            rem = s
            first = True
            while rem:
                lim = max_w if first else (max_w - _tw(indent, fs_pt))
                if _tw(rem, fs_pt) <= lim:
                    out.append(rem if first else (indent + rem))
                    break
                cut = len(rem)
                for i in range(1, len(rem) + 1):
                    if _tw(rem[:i], fs_pt) > lim:
                        cut = max(4, i - 1)
                        break
                out.append((rem[:cut]) if first else (indent + rem[:cut]))
                rem = rem[cut:].lstrip()
                first = False
            return out

        # 构造纯文字条目列表：若存在势力控制分区说明（势力染色图），置顶清晰呈现，绝不贴在地图内部！
        ev_texts = []
        zone_notes = list(getattr(self, "_zone_notes", []))
        if zone_notes:
            for zn in zone_notes:
                ev_texts.append(zn)
        if not self.map_id.startswith("map_ctrl_"):
            for seq_s, item in getattr(self, "_sorted_chronicle", []):
                raw = item["raw_text"].strip()
                d_s = item.get("date_str", "")
                # 若原文未含年份前缀而 d_s 有日期且不重复，前置简明日期使时间序一目了然（避免双括号）
                if d_s and d_s[:4] not in raw and item["source"] == "battle":
                    line_s = f"{seq_s} {d_s}  {raw}"
                else:
                    line_s = f"{seq_s} {raw}"
                ev_texts.append(line_s)
        else:
            # 势力染色图仅补核心城池态势注记（不含任何战斗序号）
            for _, item in getattr(self, "_sorted_chronicle", []):
                raw = item["raw_text"].strip()
                if raw:
                    ev_texts.append(f"· {raw}")

        unit_texts = []
        seen_u = set()
        for rec in (self._all_units_meta or self._pending_units):
            u_lbl = rec["label"].strip()
            u_sub = rec["sublabel"].strip()
            t_u = f"· {u_lbl}：{u_sub}" if u_sub else f"· {u_lbl}"
            if t_u not in seen_u:
                seen_u.add(t_u)
                unit_texts.append(t_u)

        pad_l = 0.22
        max_w = W_side - 2.0 * pad_l
        # 动态挑选最舒适不溢出的纯文字字号（保证全部内容完整呈现、不拥挤不裁切！）
        chosen_fs = 10.2
        for cand_fs in (10.4, 9.8, 9.2, 8.6, 8.0, 7.5):
            lh = (cand_fs / 72.0) * 1.52
            n_lines = 0
            for t in ev_texts:
                n_lines += len(_wrap(t, max_w, cand_fs))
            n_gap_ev = max(len(ev_texts) - 1, 0) * (lh * 0.28)
            n_u_lines = 0
            for t in unit_texts:
                n_u_lines += len(_wrap(t, max_w, cand_fs * 0.94, indent="  "))
            need_h = 0.62 + n_lines * lh + n_gap_ev + (0.48 + n_u_lines * (lh * 0.94) if unit_texts else 0.0) + 0.24
            chosen_fs = cand_fs
            if need_h <= H_map:
                break

        lh = (chosen_fs / 72.0) * 1.50
        y_cur = H_map - 0.34
        # 顶标题
        if self.map_id.startswith("map_ctrl_"):
            hdr = "势力控制分区说明"
        else:
            hdr = "战事纪要（按时间排序）" if ev_texts else "态势与兵力纪要"
        sax.text(pad_l, y_cur, hdr, fontproperties=BOLD_FONT, fontsize=12.4, color="#0F172A", va="center", zorder=5)
        y_cur -= 0.20
        sax.plot([pad_l, W_side - pad_l], [y_cur, y_cur], color="#94A3B8", lw=1.0, zorder=4)
        y_cur -= 0.22

        # 1) 按时间排序的纯文字事件纪要
        for t in ev_texts:
            w_lines = _wrap(t, max_w, chosen_fs)
            for li, wl in enumerate(w_lines):
                if y_cur < 0.22:
                    break
                sax.text(pad_l, y_cur, wl, fontproperties=SANS_FONT, fontsize=chosen_fs,
                         color="#1E293B", va="top", zorder=5)
                y_cur -= lh
            y_cur -= lh * 0.24

        # 2) 参战部队与指挥纯文字简录（接在时间纪要下方）
        if unit_texts and y_cur > 0.72:
            y_cur -= 0.10
            sax.plot([pad_l, W_side - pad_l], [y_cur, y_cur], color="#CBD5E1", lw=0.85, zorder=4)
            y_cur -= 0.22
            sax.text(pad_l, y_cur, "参战部队与指挥", fontproperties=BOLD_FONT, fontsize=11.0, color="#334155", va="center", zorder=5)
            y_cur -= 0.24
            u_fs = max(7.2, chosen_fs * 0.94)
            u_lh = (u_fs / 72.0) * 1.46
            for t in unit_texts:
                w_lines = _wrap(t, max_w, u_fs, indent="  ")
                for wl in w_lines:
                    if y_cur < 0.16:
                        break
                    sax.text(pad_l, y_cur, wl, fontproperties=SANS_FONT, fontsize=u_fs,
                             color="#475569", va="top", zorder=5)
                    y_cur -= u_lh
                y_cur -= u_lh * 0.16

    def save(self, out_path: Path):
        self._render_tactical_lines(phase="under")
        self._layout_and_draw_arrows()
        self._resolve_blocks_from_rendered_arrows()
        self._render_tactical_lines(phase="over")
        self._layout_and_draw_units()
        self._draw_target_faction_badges()
        self._draw_arrow_unit_badges()
        self._draw_city_garrison_flags()
        self._prepare_chronicle_and_labels()
        self._resolve_and_draw_labels()
        self._render_chronicle_sidebar()
        if self._footer_spec is not None:
            self._render_footer_legend(*self._footer_spec)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.fig.savefig(str(out_path), dpi=210, facecolor=self.fig.get_facecolor())
        plt.close(self.fig)
        gc.collect()
        st = self.last_overlap_stats
        tot = st["hard"] + st["label"] + st["oob"]
        print(f"[MAP SAVED] {out_path} | OVERLAP_AUDIT: total={tot} (hard={st['hard']}, label={st['label']}, oob={st['oob']}) | DISTORTION={self.last_distortion_pct:.3f}%", flush=True)
