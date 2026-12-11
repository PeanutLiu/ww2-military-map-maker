# -*- coding: utf-8 -*-
"""
民国陆地测量局 1:50,000 苏北实测地形图 · 高精度薄板样条 (TPS) 实时 Web Mercator 切片引擎
零重型依赖（仅 numpy + PIL），支持 19 城池 GCP 亚公里级配准与 <1s 局部高清重采样。
"""
import json, math, os, pathlib
import numpy as np
from PIL import Image, ImageEnhance

Image.MAX_IMAGE_PIXELS = None

GEOREF_PATH = pathlib.Path(os.environ.get("WW2_GEOREF_PATH", "./georef.json"))
_CACHE = {}


def _lonlat_to_merc(lon, lat):
    r = 6378137.0
    x = r * math.radians(lon)
    y = r * math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0))
    return x, y


def _tps_phi(r):
    # Thin-plate spline radial basis function r^2 * log(r)
    out = np.zeros_like(r, dtype=np.float64)
    m = r > 1e-12
    out[m] = (r[m] ** 2) * np.log(r[m])
    return out


class RocBasemapLoader:
    def __init__(self, georef_path=GEOREF_PATH, smoothing=0.002):
        cfg = json.loads(pathlib.Path(georef_path).read_text(encoding='utf-8'))
        self.cfg = cfg
        self.src_path = pathlib.Path(cfg['source_mosaic_1_8'])
        self.img = None  # lazy load as numpy array
        gcps = cfg['gcps']
        n = len(gcps)
        self.x0 = cfg['merc_norm']['x0']
        self.y0 = cfg['merc_norm']['y0']
        self.scale = cfg['merc_norm']['scale']

        pts_m = np.array([_lonlat_to_merc(g['lon'], g['lat']) for g in gcps], dtype=np.float64)
        self.ctrl = np.column_stack([
            (pts_m[:, 0] - self.x0) / self.scale,
            (pts_m[:, 1] - self.y0) / self.scale,
        ])
        px = np.array([g['px'] for g in gcps], dtype=np.float64)
        py = np.array([g['py'] for g in gcps], dtype=np.float64)

        # Solve regularized TPS: [K + lam*I, P; P^T, 0] [w; a] = [v; 0]
        diff = self.ctrl[:, None, :] - self.ctrl[None, :, :]
        dist = np.hypot(diff[:, :, 0], diff[:, :, 1])
        K = _tps_phi(dist) + smoothing * np.eye(n)
        P = np.column_stack([np.ones(n), self.ctrl])
        M = np.zeros((n + 3, n + 3), dtype=np.float64)
        M[:n, :n] = K
        M[:n, n:] = P
        M[n:, :n] = P.T

        self.wx = np.linalg.solve(M, np.concatenate([px, np.zeros(3)]))
        self.wy = np.linalg.solve(M, np.concatenate([py, np.zeros(3)]))

    def _ensure_img(self):
        if self.img is None:
            im = Image.open(self.src_path).convert('RGB')
            self.img = np.asarray(im, dtype=np.uint8)

    def merc_to_px(self, mx, my):
        xn = (mx - self.x0) / self.scale
        yn = (my - self.y0) / self.scale
        # shape of mx/my can be 1D or 2D
        orig_shape = mx.shape
        xf = xn.ravel()
        yf = yn.ravel()
        dx = xf[:, None] - self.ctrl[None, :, 0]
        dy = yf[:, None] - self.ctrl[None, :, 1]
        phi = _tps_phi(np.hypot(dx, dy))
        n = len(self.ctrl)
        px = phi @ self.wx[:n] + self.wx[n] + self.wx[n + 1] * xf + self.wx[n + 2] * yf
        py = phi @ self.wy[:n] + self.wy[n] + self.wy[n + 1] * xf + self.wy[n + 2] * yf
        return px.reshape(orig_shape), py.reshape(orig_shape)

    def build_basemap(self, lon_min, lon_max, lat_min, lat_max, max_w=2000, lighten=0.22):
        self._ensure_img()
        mx0, my0 = _lonlat_to_merc(lon_min, lat_min)
        mx1, my1 = _lonlat_to_merc(lon_max, lat_max)
        aspect = (my1 - my0) / (mx1 - mx0)
        out_w = max_w
        out_h = max(400, int(round(out_w * aspect)))

        # 用 48x36 粗网格算 TPS，并用纯 numpy 双线性精确映射至像素网格（零边缘拉伸！）
        gw, gh = 49, max(25, int(round(48 * aspect)) + 1)
        gx = np.linspace(mx0, mx1, gw)
        gy = np.linspace(my1, my0, gh)  # top=my1, bottom=my0
        gxx, gyy = np.meshgrid(gx, gy)
        cpx, cpy = self.merc_to_px(gxx, gyy)

        # 纯 numpy 网格双线性插值（精准对齐角点 0..gw-1, 0..gh-1）
        u = np.linspace(0, gw - 1, out_w, dtype=np.float64)
        v = np.linspace(0, gh - 1, out_h, dtype=np.float64)
        ui = np.minimum(np.floor(u).astype(np.int32), gw - 2)
        vi = np.minimum(np.floor(v).astype(np.int32), gh - 2)
        uf = (u - ui)[None, :]
        vf = (v - vi)[:, None]
        px_map = (
            cpx[vi[:, None], ui[None, :]] * (1 - vf) * (1 - uf)
            + cpx[vi[:, None], ui[None, :] + 1] * (1 - vf) * uf
            + cpx[vi[:, None] + 1, ui[None, :]] * vf * (1 - uf)
            + cpx[vi[:, None] + 1, ui[None, :] + 1] * vf * uf
        )
        py_map = (
            cpy[vi[:, None], ui[None, :]] * (1 - vf) * (1 - uf)
            + cpy[vi[:, None], ui[None, :] + 1] * (1 - vf) * uf
            + cpy[vi[:, None] + 1, ui[None, :]] * vf * (1 - uf)
            + cpy[vi[:, None] + 1, ui[None, :] + 1] * vf * uf
        )

        H, W, _ = self.img.shape
        x0 = np.floor(px_map).astype(np.int32)
        y0 = np.floor(py_map).astype(np.int32)
        fx = (px_map - x0)[..., None]
        fy = (py_map - y0)[..., None]

        valid = (x0 >= 0) & (x0 < W - 1) & (y0 >= 0) & (y0 < H - 1)
        x0c = np.clip(x0, 0, W - 2)
        y0c = np.clip(y0, 0, H - 2)

        c00 = self.img[y0c, x0c].astype(np.float32)
        c10 = self.img[y0c, x0c + 1].astype(np.float32)
        c01 = self.img[y0c + 1, x0c].astype(np.float32)
        c11 = self.img[y0c + 1, x0c + 1].astype(np.float32)

        top = c00 * (1.0 - fx) + c10 * fx
        bot = c01 * (1.0 - fx) + c11 * fx
        res = top * (1.0 - fy) + bot * fy

        # 宣纸暖底填补出界区
        bg = np.array([242.0, 237.0, 224.0], dtype=np.float32)
        res[~valid] = bg

        # 柔和提亮以突出顶层彩色军标与标注文字
        if lighten > 0:
            res = res * (1.0 - lighten) + np.array([248.0, 245.0, 238.0], dtype=np.float32) * lighten

        rgb = np.clip(res, 0, 255).astype(np.uint8)
        pil_im = Image.fromarray(rgb)
        pil_im = ImageEnhance.Contrast(pil_im).enhance(1.06)
        return np.asarray(pil_im), (mx0, mx1, my0, my1)


def get_roc_loader():
    if 'loader' not in _CACHE:
        _CACHE['loader'] = RocBasemapLoader()
    return _CACHE['loader']


if __name__ == '__main__':
    import time
    t0 = time.time()
    ldr = get_roc_loader()
    # 自检 19 个 GCP 拟合残差
    errs = []
    for g in ldr.cfg['gcps']:
        mx, my = _lonlat_to_merc(g['lon'], g['lat'])
        px, py = ldr.merc_to_px(np.array([mx]), np.array([my]))
        err_km = math.hypot(px[0] - g['px'], py[0] - g['py']) * 0.042
        errs.append(err_km)
    print(f'TPS Fit (N={len(errs)}): RMS={np.sqrt(np.mean(np.array(errs)**2)):.3f} km, MAX={np.max(errs):.3f} km')
    # 测试渲染一个黄桥视野底图
    arr, ext = ldr.build_basemap(119.82, 120.72, 32.15, 32.68, max_w=1800)
    out_p = pathlib.Path('./test_roc_basemap.jpg')
    Image.fromarray(arr).save(out_p, quality=90)
    print(f'Rendered test ROC basemap {arr.shape} in {time.time()-t0:.2f}s -> {out_p}')
