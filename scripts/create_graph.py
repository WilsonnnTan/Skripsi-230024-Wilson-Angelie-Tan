"""Membuat ulang Gambar 4.4 - 4.13 dari results/summary.csv.
Pakai:  python buat_grafik.py [path/summary.csv] [folder_keluaran]
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import FuncFormatter

CSV = sys.argv[1] if len(sys.argv) > 1 else "results/summary.csv"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "grafik")

PROTOKOL = [  # nama di CSV, label, warna, arsiran
    ("http1.1", "HTTP/1.1", "#0072B2", ""),
    ("http2", "HTTP/2", "#80C7AD", "//"),
    ("http3", "HTTP/3", "#D55E00", ".."),
]
SKENARIO = ["S1", "S2", "S3", "S4", "S5"]

# nomor, kolom, label sumbu-y, jumlah desimal
GRAFIK = [
    ("4.4", "throughput_rps", "Throughput (request/detik)", 0),
    ("4.5", "latency_p50", "Latency p50 (ms)", 1),
    ("4.6", "latency_p90", "Latency p90 (ms)", 1),
    ("4.7", "latency_p95", "Latency p95 (ms)", 1),
    ("4.8", "latency_p99", "Latency p99 (ms)", 1),
    ("4.9", "error_rate_pct", "Error rate (%)", 1),
    ("4.10", "cpu_caddy_pct", "CPU Caddy (% dari satu core)", 1),
    ("4.11", "cpu_backend_pct", "CPU backend (% dari satu core)", 1),
    ("4.12", "mem_caddy_mb", "Working set Caddy (MiB)", 1),
    ("4.13", "mem_backend_mb", "Working set backend (MiB)", 1),
]

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
    "font.size": 8,
    "axes.labelsize": 10,
    "legend.fontsize": 9,
    "hatch.linewidth": 0.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
})


def angka(x, desimal):
    """Format Indonesia: titik untuk ribuan, koma untuk desimal."""
    teks = f"{x:,.{desimal}f}"
    return teks.translate(str.maketrans(",.", ".,"))


def gambar_batang(ax, mean, std, skenario, desimal):
    x = np.arange(len(skenario))
    lebar = 0.27
    for i, (kunci, label, warna, arsir) in enumerate(PROTOKOL):
        y = mean.loc[kunci, skenario].to_numpy()
        e = std.loc[kunci, skenario].to_numpy()
        pos = x + (i - 1) * lebar
        ax.bar(pos, y, lebar * 0.93, label=label, color=warna, hatch=arsir,
               edgecolor="black", linewidth=0.5,
               yerr=e if e.any() else None,
               error_kw={"elinewidth": 0.8, "capsize": 2, "capthick": 0.8})
        for px, py, pe in zip(pos, y, e):
            ax.annotate(angka(py, desimal), (px, py + pe), xytext=(0, 2),
                        textcoords="offset points", ha="center", va="bottom")
    ax.set_xticks(x, skenario)
    ax.set_xlabel("Skenario jaringan")
    ax.grid(axis="y", color="#d9d9d9", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: angka(v, 0)))
    atas = (mean[skenario] + std[skenario]).to_numpy().max()
    ax.set_ylim(0, atas * 1.12 if atas > 0 else 5)


df = pd.read_csv(CSV)
OUT.mkdir(parents=True, exist_ok=True)

for nomor, kolom, label_y, desimal in GRAFIK:
    g = df.groupby(["protocol", "scenario"])[kolom]
    mean, std = g.mean().unstack(), g.std().unstack()  # simpangan baku sampel

    if kolom == "throughput_rps":  # S1 dipisah karena skalanya jauh lebih besar
        fig, axes = plt.subplots(1, 2, figsize=(5.51, 3.4),
                                 gridspec_kw={"width_ratios": [1, 3.6]})
        gambar_batang(axes[0], mean, std, ["S1"], desimal)
        gambar_batang(axes[1], mean, std, SKENARIO[1:], desimal)
    else:
        fig, ax = plt.subplots(figsize=(5.51, 3.4))
        axes = [ax]
        gambar_batang(ax, mean, std, SKENARIO, desimal)

    axes[0].set_ylabel(label_y)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center",
               ncol=3, frameon=False)
    nama = OUT / f"Gambar_{nomor.replace('.', '_')}.png"
    fig.savefig(nama, dpi=300)
    plt.close(fig)
    print("dibuat:", nama)