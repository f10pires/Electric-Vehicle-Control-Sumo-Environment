"""Example: one week of operation (consecutive shifts) with the heuristic policy.

    .venv\\Scripts\\python.exe week.py

Edit the global variables below to change the run.
Between shifts (week mode): the bins keep filling overnight, the truck goes back to
the garage (the load left is unloaded, without reward) and is recharged.
Saturday and Sunday have their own shift, traffic and waste profile (config.json, "week").
"""
import os

# -----------------------------
# Run settings
# -----------------------------
SCENARIO  = "data/week1"
DAYS      = 7       # Shifts in the episode (consecutive days)
START_DAY = 0       # Monday = 0 ... Sunday = 6
LEVEL     = None    # Difficulty level (None: config.json)
SEED      = 42
LIBSUMO   = True    # True: SUMO inside Python (faster, no GUI) | False: TraCI

if LIBSUMO:
    os.environ["LIBSUMO_AS_TRACI"] = "1"   # must be set before traci is imported

from WastecollectionEnv.vector import load_scenario
from WastecollectionEnv.environment.WasteCollectionEnv import EVGarbageTruck, DAY_NAMES
from TruckControl.rule_based import RuleBased
from datetime import datetime
from pathlib import Path
import time


def main():
    data   = load_scenario(SCENARIO)
    config = {**data["config"], "gui": False}
    config["week"] = {**config["week"], "mode": "week", "days_per_episode": DAYS, "start_day": START_DAY}
    if LEVEL is not None:
        config["level"] = LEVEL

    env = EVGarbageTruck(
        config=config, vehicles=data["vehicles"], start=datetime(2026, 1, 1),
        additional=data["additional"], bins=data["bins"], evses=data["evses"],
        landfills=data["landfills"], results_path=Path("Results") / Path(SCENARIO).name,
    )
    policy = RuleBased(env.action_decoder, env.bins, env.evses, env.landfills, min_fill=0.6)

    t0 = time.time()
    obs, info = env.reset(seed=SEED)

    # -----------------------------
    # Week
    # -----------------------------
    keys  = ("reward", "collected", "overflow", "energy", "cost")
    shift = dict.fromkeys(keys, 0.0)
    week  = dict.fromkeys(keys, 0.0)
    day   = info["day_name"]
    print(f"{'Shift':10s} {'Reward':>8s} {'Collected':>10s} {'Overflow':>9s} {'Energy':>9s} {'SOC end':>8s} {'Load left':>10s}")

    terminated = truncated = False
    while not (terminated or truncated):
        obs, reward, terminated, truncated, info = env.step(policy.get_action(obs))

        values = (reward, info["collected_kg"], info["overflow_kg"], info["energy_kwh"], info["cost"])
        for k, v in zip(keys, values):
            shift[k] += v
            week[k]  += v

        # End of a shift: summary (the night overflow is counted in the step that ends it)
        if info["new_shift"] or terminated or truncated:
            soc_end  = "-" if info["new_shift"] else f"{info['soc']:.1f}%"
            load_end = info["overnight_unloaded_kg"] if info["new_shift"] else info["waste_load_kg"]
            print(f"{day:10s} {shift['reward']:8.2f} {shift['collected'] / 1000:8.2f} t {shift['overflow'] / 1000:7.2f} t "
                  f"{shift['energy']:6.1f} kWh {soc_end:>8s} {load_end / 1000:8.2f} t")
            shift = dict.fromkeys(keys, 0.0)
            day   = info["day_name"]

    env.close()

    # -----------------------------
    # Summary
    # -----------------------------
    print("\n========== Week ==========")
    print(f"Shifts         : {DAYS} (from {DAY_NAMES[START_DAY]})")
    print(f"End            : {'battery empty' if terminated else 'end of the week'}")
    print(f"Reward         : {week['reward']:.2f}")
    print(f"Collected      : {week['collected'] / 1000:.2f} t")
    print(f"Overflow       : {week['overflow'] / 1000:.2f} t")
    print(f"Energy         : {week['energy']:.1f} kWh")
    print(f"Cost (CMDP)    : {week['cost']:.3f} h with SOC < {env.soc_min:.0f}%")
    print(f"Run time       : {time.time() - t0:.0f} s")
    print("==========================")


if __name__ == "__main__":
    main()
