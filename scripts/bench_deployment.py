"""How does the demo behave on a small host? (REPORT.md §6.7)

Starts the Docker image with a CPU and memory limit, then times a fixed workload:
start-up, the runtime model becoming ready, one live analysis and one race of a
40-vertex weighted vertex cover, 6 practice races, and a Learning-tab retrain. Peak
memory is sampled once a second. The container is removed afterwards.

    docker build -t aacp .
    python scripts/bench_deployment.py --cpus 0.1 --memory 512m    # Render's free plan
    python scripts/bench_deployment.py --cpus 1 --memory 1g        # e.g. an Azure B1s
    python scripts/bench_deployment.py --cpus 2 --memory 4g        # e.g. an Azure B2als_v2

Docker's --cpus gives a steady share of the host's CPU, so a faster or slower host
changes the numbers, and burstable cloud VMs only match them while they have CPU
credits (see REPORT.md §6.7).
"""
import argparse
import json
import re
import subprocess
import threading
import time
import urllib.request

import networkx as nx

NAME = "aacp-bench"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cpus", default="1")
    ap.add_argument("--memory", default="1g")
    ap.add_argument("--image", default="aacp")
    ap.add_argument("--port", type=int, default=8810)
    args = ap.parse_args()
    base = f"http://localhost:{args.port}"

    def post(path, body):
        req = urllib.request.Request(base + path, json.dumps(body).encode(), {"content-type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=1800))

    def get(path):
        return json.load(urllib.request.urlopen(base + path, timeout=1800))

    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    t0 = time.time()
    subprocess.run(["docker", "run", "-d", "--name", NAME, f"--cpus={args.cpus}", f"--memory={args.memory}",
                    f"--memory-swap={args.memory}", "-p", f"{args.port}:8000", args.image],
                   check=True, capture_output=True)
    peak = [0.0]
    running = threading.Event()
    running.set()

    def sample():
        while running.is_set():
            out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", NAME],
                                 capture_output=True, text=True).stdout
            m = re.match(r"([\d.]+)\s*([KMG]i?B)", out.strip())
            if m:
                mib = float(m.group(1)) * {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024}.get(m.group(2), 1)
                peak[0] = max(peak[0], mib)
            time.sleep(1)

    threading.Thread(target=sample, daemon=True).start()
    res = {"cpus": args.cpus, "memory": args.memory}
    try:
        while True:
            try:
                get("/healthz")
                break
            except OSError:
                time.sleep(0.5)
        res["up_s"] = round(time.time() - t0, 1)
        while not get("/healthz")["runtime_model_ready"]:
            time.sleep(0.5)
        res["model_ready_s"] = round(time.time() - t0, 1)

        g = nx.gnp_random_graph(40, 0.12, seed=3)
        body = {"kind": "vertex_cover", "n": 40, "edges": [list(e) for e in g.edges()],
                "weights": [1 + i % 7 for i in range(40)]}
        t = time.time()
        post("/api/analyze", body)
        res["analyze_s"] = round(time.time() - t, 2)
        t = time.time()
        jid = post("/api/race", {**body, "budget": 2})["id"]
        while get(f"/api/race/{jid}")["status"] == "running":
            time.sleep(0.3)
        res["race_s"] = round(time.time() - t, 1)

        t = time.time()
        post("/api/learning/collect", {"count": 6, "weights": "weighted", "kinds": "all", "budget": 1})
        while get("/api/learning")["collect"]["status"] == "running":
            time.sleep(1)
        res["collect_6_races_s"] = round(time.time() - t, 1)
        res["races_recorded"] = get("/api/learning")["summary"]["complete"]  # the race above counts too

        t = time.time()
        post("/api/learning/retrain", {"emphasis": 3})
        while (st := get("/api/learning"))["train"]["status"] == "running":
            time.sleep(2)
        res["retrain_s"] = round(time.time() - t, 1)
        res["retrain_status"] = st["train"]["status"]
    finally:
        running.clear()
        oom = subprocess.run(["docker", "inspect", "-f", "{{.State.OOMKilled}}", NAME],
                             capture_output=True, text=True).stdout.strip()
        res["peak_memory_mib"] = round(peak[0])
        res["oom_killed"] = oom == "true"
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
