/**
 * FM 1-02.2 / MIL-STD-2525E / NATO APP-6(E) 官方标准战术图形几何桥接器（常驻 JSONL IPC · v2）
 * 严格调用 @zaes/tactical-graphics 官方生成器与纯平面 EPSG:3857 符号绘制层：
 *   1. 支持 LineString / Polygon / MultiPoint 等全部几何类型；
 *   2. 透传真实画布米/像素 resolution，杜绝波浪/锯齿/字母比例失真；
 *   3. 保留 stroke.color 与 stroke.dashPx（供双色接触线与虚线防线使用）；
 *   4. 支持 hideText 按需过滤冗余英文端标（如中文战史图保留核心单字母 B/C）。
 */
'use strict';

const readline = require('readline');
const path = require('path');

const MILSYM_ROOT = process.env.WW2_MILSYMBOL_PKG || path.resolve(__dirname, '..');
const tg = require(path.join(MILSYM_ROOT, 'node_modules/@zaes/tactical-graphics'));
const reg = require(path.join(MILSYM_ROOT, 'node_modules/@zaes/tactical-graphics/dist/cjs/symbology/registry'));
const { decorationMeters } = require(path.join(MILSYM_ROOT, 'node_modules/@zaes/tactical-graphics/dist/cjs/core/decorationSizes'));

tg.configureTacticalGraphics({
  smoothLines: true,
  fullSizeDecorations: true,
  standards: ['MIL-STD-2525E', 'FM 1-02.2', 'APP-6(E)'],
});

const HALF_CIRC = 20037508.342789244;

function toMerc(lon, lat) {
  const x = (lon * HALF_CIRC) / 180.0;
  const clamped = Math.max(-85.05112878, Math.min(85.05112878, lat));
  const y = (Math.log(Math.tan(((90.0 + clamped) * Math.PI) / 360.0)) / (Math.PI / 180.0)) * (HALF_CIRC / 180.0);
  return [x, y];
}

function geomToMerc(g) {
  if (!g) return g;
  if (g.type === 'Point') return { type: 'Point', coordinates: toMerc(g.coordinates[0], g.coordinates[1]) };
  if (g.type === 'MultiPoint' || g.type === 'LineString') {
    return { type: g.type, coordinates: g.coordinates.map((p) => toMerc(p[0], p[1])) };
  }
  if (g.type === 'MultiLineString' || g.type === 'Polygon') {
    return { type: g.type, coordinates: g.coordinates.map((r) => r.map((p) => toMerc(p[0], p[1]))) };
  }
  if (g.type === 'MultiPolygon') {
    return {
      type: g.type,
      coordinates: g.coordinates.map((po) => po.map((r) => r.map((p) => toMerc(p[0], p[1])))),
    };
  }
  return g;
}

function handleReq(req) {
  const {
    name,
    geomType = 'LineString',
    coords,
    resolution = 60.0,
    halfWidthM = 0,
    radiusM = 0,
    extra = {},
    hideText = false,
  } = req;
  const props = Object.assign({ name, hostility: 'Friend' }, extra || {});

  let finalCoords = coords;
  if (halfWidthM > 0 && tg.carriesWidthPointInBase && tg.carriesWidthPointInBase(name)) {
    finalCoords = tg.axisWithWidthPoint(name, coords, halfWidthM);
  }
  if (radiusM > 0) {
    props.radius = radiusM;
  }
  if (!props.size) {
    const sm = decorationMeters(name, resolution);
    if (sm > resolution * 1.5) props.size = sm;
  }

  const res = tg.renderTacticalGraphic({
    type: 'Feature',
    geometry: { type: geomType, coordinates: finalCoords },
    properties: { tacticalGraphic: props },
  });

  const pf = reg.getPaintFunction(name);
  const gf = {
    type: 'Feature',
    geometry: geomToMerc(res.graphic.geometry),
    properties: Object.assign(
      { name, hostility: 'Friend' },
      res.graphic.properties.tacticalGraphic || {},
      res.graphic.properties
    ),
  };
  const ctx = {
    resolution,
    measureText: (txt) => (txt ? txt.length * 10.5 : 0),
    viewExtent: null,
    decorationBounds: null,
  };
  let paints = pf && pf.graphic ? pf.graphic(gf, ctx) : [{ geometry: gf.geometry, stroke: { widthPx: 2.0 } }];
  if (hideText) {
    paints = paints.filter((p) => !(p && p.geometry && p.geometry.type === 'Point' && p.text));
  }
  return { ok: true, paints };
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on('line', (line) => {
  const s = line.trim();
  if (!s) return;
  try {
    const req = JSON.parse(s);
    const out = handleReq(req);
    process.stdout.write(JSON.stringify(out) + '\n');
  } catch (err) {
    process.stdout.write(JSON.stringify({ ok: false, err: String(err && err.message ? err.message : err) }) + '\n');
  }
});
