#!/usr/bin/env python3
# =============================================================================
# verify_isolation.py  (letakkan di scripts/, jalankan setelah kampanye selesai)
# -----------------------------------------------------------------------------
# Memeriksa kompetisi sumber daya pada satu host (laptop + WSL2)
#
# Untuk setiap eksekusi berstatus success di results/run_index.csv, skrip
# mengambil dari Prometheus (data cAdvisor, scrape 1 detik) pada JENDELA
# SUSTAINED YANG SAMA dengan export_results.sh
# (sustained_start_epoch .. sustained_end_epoch):
#   - CPU dan memori VM WSL2          (id="/")
#   - throttling CFS per layanan      (caddy, backend, h2load)
#   - CPU dan memori proses pengujian (h2load, docker-tc, cadvisor, dst.)
#   - CPU di luar container
#   - paket drop dan galat pada Caddy dan backend
# Jika results/raw/<run_id>/ tersedia, skrip juga menghitung jumlah request
# sustained yang selesai lebih cepat dari setengah RTT skenario (indikasi
# emulasi belum terpasang).
#
# Keluaran:
#   results/isolation_check.csv    satu baris per eksekusi
#   results/isolation_summary.csv  rata-rata dan maksimum per protokol x skenario
#
# Pemakaian:  python3 scripts/verify_isolation.py
# Opsi env :  PROM_URL (default http://localhost:9090), RATE_WINDOW (5s)
# =============================================================================
import csv
import glob
import json
import os
import statistics
import sys
import urllib.parse
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RESULTS = os.path.join(ROOT, "results")
INDEX = os.path.join(RESULTS, "run_index.csv")
PROM = os.environ.get("PROM_URL", "http://localhost:9090")
RW = os.environ.get("RATE_WINDOW", "5s")
STEP = os.environ.get("QUERY_STEP", "5s")
WARMUP_S = 10.0
SUSTAINED_S = 60.0

# RTT skenario (ms) = 2 x delay per arah pada scenarios.conf
RTT_MS = {"S1": 4, "S2": 70, "S3": 100, "S4": 150, "S5": 230}

SVC = 'container_label_com_docker_compose_service="{}"'
CORE_SERVICES = ["caddy", "backend", "h2load"]
PROC_SERVICES = ["h2load", "docker-tc", "cadvisor", "prometheus", "grafana", "h2load-exporter"]


def q(expr, at):
    """Prometheus instant query -> float atau None."""
    url = PROM + "/api/v1/query?" + urllib.parse.urlencode({"query": expr, "time": at})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            res = json.load(r)["data"]["result"]
        if not res:
            return None
        v = float(res[0]["value"][1])
        return None if v != v else v
    except Exception as e:  # noqa: BLE001
        print("  query gagal:", e, file=sys.stderr)
        return None


def cores(sel):
    return "sum(rate(container_cpu_usage_seconds_total{%s}[%s]))" % (sel, RW)


def avg_over(expr, win, at):
    return q("avg_over_time((%s)[%ds:%s])" % (expr, win, STEP), at)


def max_over(expr, win, at):
    return q("max_over_time((%s)[%ds:%s])" % (expr, win, STEP), at)


def throttle(svc, win, at):
    s = SVC.format(svc)
    thr = q("sum(increase(container_cpu_cfs_throttled_periods_total{%s}[%ds]))" % (s, win), at)
    per = q("sum(increase(container_cpu_cfs_periods_total{%s}[%ds]))" % (s, win), at)
    sec = q("sum(increase(container_cpu_cfs_throttled_seconds_total{%s}[%ds]))" % (s, win), at)
    pct = (100.0 * thr / per) if (thr is not None and per) else None
    return pct, sec


def fast_requests(run_dir, scenario):
    """Jumlah request sustained dengan durasi < RTT/2 (None bila log tidak ada)."""
    if scenario not in RTT_MS or scenario == "S1":
        return None
    files = glob.glob(os.path.join(run_dir, "h2load_*.log"))
    if not files:
        return None
    recs = []
    for p in files:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 3:
                    try:
                        recs.append((int(parts[0]), int(parts[2])))
                    except ValueError:
                        pass
    if not recs:
        return None
    t0 = min(r[0] for r in recs)
    lo, hi = t0 + WARMUP_S * 1e6, t0 + (WARMUP_S + SUSTAINED_S) * 1e6
    limit_us = RTT_MS[scenario] * 1000 / 2
    return sum(1 for s, d in recs if lo <= s < hi and d < limit_us)


def fmt(v, nd=2):
    return "" if v is None else round(v, nd)


def main():
    if not os.path.isfile(INDEX):
        sys.exit("run_index.csv tidak ditemukan")
    rows_out = []
    with open(INDEX, newline="") as fh:
        runs = [r for r in csv.DictReader(fh) if r["status"] == "success"]
    for i, r in enumerate(runs, 1):
        at = int(r["sustained_end_epoch"])
        win = at - int(r["sustained_start_epoch"]) or int(SUSTAINED_S)
        print("[%d/%d] %s" % (i, len(runs), r["run_id"]), file=sys.stderr)
        vm = 'id="/"'
        vm_cpu = "(%s / scalar(machine_cpu_cores)) * 100" % cores(vm)
        vm_mem = "container_memory_working_set_bytes{%s} / scalar(machine_memory_bytes) * 100" % vm
        all_c = cores('container_label_com_docker_compose_service!=""')
        row = {
            "protocol": r["protocol"], "scenario": r["scenario"],
            "repetition": r["repetition"], "run_id": r["run_id"],
            "vm_cpu_avg_pct": fmt(avg_over(vm_cpu, win, at)),
            "vm_cpu_peak_pct": fmt(max_over(vm_cpu, win, at)),
            "vm_mem_avg_pct": fmt(avg_over(vm_mem, win, at)),
            "vm_cpu_cores_avg": fmt(avg_over(cores(vm), win, at), 3),
            "containers_cpu_cores_avg": fmt(avg_over(all_c, win, at), 3),
        }
        vmc, cc = row["vm_cpu_cores_avg"], row["containers_cpu_cores_avg"]
        row["outside_container_cores"] = fmt(vmc - cc, 3) if vmc != "" and cc != "" else ""
        for svc in CORE_SERVICES:
            pct, sec = throttle(svc, win, at)
            row["throttle_%s_pct_periods" % svc] = fmt(pct)
            row["throttle_%s_seconds" % svc] = fmt(sec, 3)
        for svc in PROC_SERVICES:
            s = SVC.format(svc)
            row["cpu_%s_cores_avg" % svc] = fmt(avg_over(cores(s), win, at), 3)
            row["mem_%s_mib_avg" % svc] = fmt(avg_over(
                "sum(container_memory_working_set_bytes{%s}) / 1048576" % s, win, at))
        # Beban per loader (batas 0,25 vCPU = 0,25 core)
        s = SVC.format("h2load")
        per_loader = "rate(container_cpu_usage_seconds_total{%s}[%s])" % (s, RW)
        row["h2load_cpu_per_loader_avg_cores"] = fmt(avg_over("avg(%s)" % per_loader, win, at), 3)
        row["h2load_cpu_per_loader_peak_cores"] = fmt(max_over("max(%s)" % per_loader, win, at), 3)
        for svc in ("caddy", "backend"):
            s = SVC.format(svc)
            drops = q("sum(increase(container_network_receive_packets_dropped_total{%s}[%ds])) + "
                      "sum(increase(container_network_transmit_packets_dropped_total{%s}[%ds])) + "
                      "sum(increase(container_network_receive_errors_total{%s}[%ds])) + "
                      "sum(increase(container_network_transmit_errors_total{%s}[%ds]))"
                      % (s, win, s, win, s, win, s, win), at)
            row["net_drop_err_%s" % svc] = fmt(drops, 0)
        row["fast_requests_lt_half_rtt"] = fast_requests(r.get("log_dir", "").replace(
            "/results", RESULTS, 1), r["scenario"])
        rows_out.append(row)

    if not rows_out:
        sys.exit("tidak ada eksekusi success")
    cols = list(rows_out[0].keys())
    with open(os.path.join(RESULTS, "isolation_check.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows_out)

    num_cols = [c for c in cols if c not in ("protocol", "scenario", "repetition", "run_id")]
    groups = {}
    for row in rows_out:
        groups.setdefault((row["protocol"], row["scenario"]), []).append(row)
    with open(os.path.join(RESULTS, "isolation_summary.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["protocol", "scenario", "n"] + [c + s for c in num_cols for s in ("_mean", "_max")])
        for (p, s), g in groups.items():
            line = [p, s, len(g)]
            for c in num_cols:
                vals = [x[c] for x in g if x[c] != "" and x[c] is not None]
                line += [round(statistics.mean(vals), 3), max(vals)] if vals else ["", ""]
            w.writerow(line)
    print("selesai: results/isolation_check.csv dan results/isolation_summary.csv", file=sys.stderr)


if __name__ == "__main__":
    main()