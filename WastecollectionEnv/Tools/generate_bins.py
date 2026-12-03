"""Generates the collection points (bins.json) of a scenario: N points spread over
the network, reachable both ways from the garage.

    .venv\\Scripts\\python.exe -m WastecollectionEnv.Tools.generate_bins

Edit the global variables below. The base fill rate fills each point in
DAYS_TO_FULL days; the demand is then scaled by "demand_scale" of the level.
"""
import json
import numpy as np
import sumolib
import traci
from sumolib import checkBinary


# -----------------------------
# Settings
# -----------------------------
NET_FILE       = "data/example1/xml/net.net.xml"
PLACES_DIR     = "data/example1"         # additional.json, evses.json, landfills.json (places to avoid)
OUTPUT         = "data/week1/bins.json"
GARAGE         = "landfill1"
N_POINTS       = 30
SEED           = 7
MIN_EDGE_M     = 45                      # Place (5-15 m) + wait after it + margin
CONTAINERS     = (2, 4)                  # Containers per point (min, max)
CONTAINER_M3   = 3.0                     # Volume of one container (m³)
DENSITY        = 100.0                   # Loose waste density (kg/m³)
DEPOSIT_KG     = 0.05 * 100.0            # Mean deposit: 0.05 m³ · density (kg)
DAYS_TO_FULL   = (1.2, 3.0)              # Base fill rate: empty to full in these days


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    rng = np.random.default_rng(SEED)
    net = sumolib.net.readNet(NET_FILE)

    # -----------------------------
    # Candidate streets: truck allowed, long enough, without other places
    # -----------------------------
    additional = load(f"{PLACES_DIR}/additional.json")
    evses      = load(f"{PLACES_DIR}/evses.json")
    landfills  = load(f"{PLACES_DIR}/landfills.json")

    used = set()
    for group in (additional["PLACES"]["Parking"], additional["BUSSTOP"], evses, landfills):
        for place in group.values():
            used.add(place["lane"].rsplit("_", 1)[0])
    garage_edge = landfills[GARAGE]["lane"].rsplit("_", 1)[0]

    candidates = [
        e for e in net.getEdges()
        if e.getFunction() != "internal" and e.getLane(0).allows("truck")
        and e.getLength() >= MIN_EDGE_M and e.getID() not in used
    ]

    # Reachable both ways from the garage
    traci.start([checkBinary("sumo"), "-n", NET_FILE, "--no-warnings", "true"])
    reachable = []
    for e in candidates:
        go   = traci.simulation.findRoute(garage_edge, e.getID(), vType="DEFAULT_VEHTYPE")
        back = traci.simulation.findRoute(e.getID(), garage_edge, vType="DEFAULT_VEHTYPE")
        if go.edges and back.edges:
            reachable.append(e)
    traci.close()

    # -----------------------------
    # Farthest point sampling (spread over the city), one point per street
    # -----------------------------
    middle = {e.getID(): np.mean(e.getShape(), axis=0) for e in reachable}
    street = lambda edge_id: edge_id.lstrip("-")

    chosen = [reachable[int(rng.integers(len(reachable)))].getID()]
    while len(chosen) < N_POINTS:
        streets = {street(c) for c in chosen}
        rest = [e.getID() for e in reachable if e.getID() not in chosen and street(e.getID()) not in streets]
        distance = [min(np.linalg.norm(middle[r] - middle[c]) for c in chosen) for r in rest]
        chosen.append(rest[int(np.argmax(distance))])

    # -----------------------------
    # Containers and base fill rates
    # -----------------------------
    bins = {}
    for k, edge_id in enumerate(chosen):
        containers   = int(rng.integers(CONTAINERS[0], CONTAINERS[1] + 1))
        capacity_kg  = containers * CONTAINER_M3 * DENSITY
        days_to_full = rng.uniform(*DAYS_TO_FULL)
        daily_kg     = capacity_kg / days_to_full

        bins[f"BIN-{k + 1:02d}"] = {
            "lane": f"{edge_id}_0",
            "startPos": 5.0,
            "endPos": 15.0,
            "roadsideCapacity": 1,
            "angle": 0,
            "max_capacity_kg": round(capacity_kg, 1),
            "fill_rate_kg_h": round(daily_kg / 24, 2),
            "containers": containers,
            "container_volume_m3": CONTAINER_M3,
            "deposit_rate_h": round(daily_kg / 24 / DEPOSIT_KG, 3),
        }

    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(bins, f, indent=4)

    daily_t    = sum(b["deposit_rate_h"] for b in bins.values()) * 24 * DEPOSIT_KG / 1000
    capacity_t = sum(b["max_capacity_kg"] for b in bins.values()) / 1000
    print(f"{len(bins)} points -> {OUTPUT} | base generation {daily_t:.1f} t/day | capacity {capacity_t:.1f} t")


if __name__ == "__main__":
    main()
