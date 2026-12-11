# -*- coding: utf-8 -*-
"""
任意底图视觉定点网格生成器（VLM-in-the-Loop 辅助工具）
功能：
  在用户指定的任意本地地图图片（PNG/JPG/TIFF）上叠加一层极清透的 0..100 百分比定位网格
  （左上角为 (0, 0)，右下角为 (100, 100)），直接对应 TacticalMap.from_image() 的 m.uv(u, v) 坐标！
  制图前先看网格图读出真实河岸、公路、铁路、山脊、桥梁与城池的 (u, v)，彻底根治“盲画曲线穿河/压城”。

用法：
  python basemap_grid_helper.py <input_image> [output_grid_image] [--step 5] [--max-w 1600]
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None


def make_uv_grid_image(input_path, output_path=None, step: int = 5, max_w: int = 1600) -> Path:
    in_p = Path(input_path)
    out_p = Path(output_path) if output_path else in_p.with_name(f"{in_p.stem}_uv_grid.png")
    im = Image.open(in_p).convert("RGB")
    w0, h0 = im.size
    if w0 > max_w:
        scale = max_w / float(w0)
        im = im.resize((max_w, max(100, int(round(h0 * scale)))), Image.LANCZOS)
    arr = np.asarray(im)
    h, w, _ = arr.shape

    dpi = 140
    fig_w = max(8.0, w / dpi + 0.9)
    fig_h = max(6.0, h / dpi + 0.9)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi, facecolor="#FFFFFF")
    ax.imshow(arr, extent=(0.0, 100.0, 100.0, 0.0), aspect="equal", origin="upper", zorder=1)
    ax.set_xlim(0.0, 100.0)
    ax.set_ylim(100.0, 0.0)

    # 每 step% 画淡细线，每 10% 画主网格线
    for g in range(0, 101, step):
        is_major = (g % 10 == 0)
        lw = 0.95 if is_major else 0.45
        al = 0.55 if is_major else 0.28
        col = "#DC2626" if is_major else "#2563EB"
        ax.axvline(g, color=col, lw=lw, alpha=al, linestyle="-" if is_major else ":", zorder=3)
        ax.axhline(g, color=col, lw=lw, alpha=al, linestyle="-" if is_major else ":", zorder=3)

    # 每 20% 交叉点轻印 (u,v) 提示（半透明白描边不遮地貌）
    for u in range(10, 100, 20):
        for v in range(10, 100, 20):
            ax.text(
                u + 0.5, v - 0.6, f"({u},{v})",
                fontsize=7.2, fontweight="bold", color="#991B1B", alpha=0.82,
                ha="left", va="bottom", zorder=4,
                path_effects=[pe.withStroke(linewidth=2.2, foreground="#FFFFFF")],
            )

    ticks = list(range(0, 101, 5))
    ax.set_xticks(ticks)
    ax.set_yticks(ticks)
    ax.tick_params(axis="both", labelsize=7.8, colors="#0F172A", top=True, right=True, labeltop=True, labelright=True)
    ax.set_xlabel(f"u (0 -> 100%, orig width={w0}px)", fontsize=9.0, fontweight="bold", color="#0F172A")
    ax.set_ylabel(f"v (0 -> 100%, orig height={h0}px)", fontsize=9.0, fontweight="bold", color="#0F172A")
    ax.set_title(f"UV Coordinate Grid: {in_p.name} ({w0}x{h0}px) - use with TacticalMap.from_image().uv(u, v)", fontsize=10.5, pad=18)

    out_p.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_p), dpi=dpi, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)
    return out_p


def main():
    ap = argparse.ArgumentParser(description="为任意底图生成 0..100 UV 视觉定位网格图")
    ap.add_argument("input_image", help="原始底图路径（PNG/JPG/TIFF）")
    ap.add_argument("output_image", nargs="?", default=None, help="输出网格图路径（可选）")
    ap.add_argument("--step", type=int, default=5, help="网格步长（百分比，默认 5）")
    ap.add_argument("--max-w", type=int, default=1600, help="输出网格图最大像素宽（默认 1600）")
    args = ap.parse_args()
    out = make_uv_grid_image(args.input_image, args.output_image, step=args.step, max_w=args.max_w)
    print(f"[UV GRID SAVED] {out}")


if __name__ == "__main__":
    main()
