"""Example: one environment (no GUI) controlled by the heuristic policy.

    .venv\\Scripts\\python.exe main.py

Prints each decision and a summary of the episode (shift).
"""
from WastecollectionEnv.environment import WasteCollectionEnv
from TruckControl.rule_based import RuleBased
from datetime import datetime
from pathlib import Path
import json


FILE_PATH = Path("data/example1")
RESULTS_PATH = Path("Results") / FILE_PATH.name


# Load config and data file
with open(FILE_PATH / "config.json", encoding="utf-8") as config_file:
    config = json.load(config_file)


with open(FILE_PATH / "vehicles.json", encoding="utf-8") as f:
    vehicles = json.load(f)


with open(FILE_PATH / "additional.json", encoding="utf-8") as f:
    additional = json.load(f)

with open(FILE_PATH / "bins.json", encoding="utf-8") as f:
    bins = json.load(f)

with open(FILE_PATH / "evses.json", encoding="utf-8") as f:
    evses = json.load(f)

with open(FILE_PATH / "landfills.json", encoding="utf-8") as f:
    landfills = json.load(f)


config["gui"] = False   # test.py shows the simulation in the GUI

start = datetime.strptime("2026-01-01 00:00:00", "%Y-%m-%d %H:%M:%S")

# Create enviromnent
env = WasteCollectionEnv.EVGarbageTruck(
    config=config,
    vehicles=vehicles,
    start=start,
    additional=additional,
    bins=bins,
    evses=evses,
    landfills=landfills,
    results_path=RESULTS_PATH,
)

# Heuristic policy (baseline): collects bins above 60% of fill level
policy = RuleBased(env.action_decoder, env.bins, env.evses, env.landfills, min_fill=0.6)


obs, info = env.reset(seed=42)
print(f"Level {env.level} | shift starts at {info['time'] / 3600:.1f} h | SOC {info['soc']:.1f}%")

# -----------------------------
# Episode
# -----------------------------
total = {"reward": 0.0, "collected": 0.0, "overflow": 0.0, "energy": 0.0, "cost": 0.0}

terminated = truncated = False
while not (terminated or truncated):
    action = policy.get_action(obs)
    obs, reward, terminated, truncated, info = env.step(action)

    total["reward"]    += reward
    total["collected"] += info["collected_kg"]
    total["overflow"]  += info["overflow_kg"]
    total["energy"]    += info["energy_kwh"]
    total["cost"]      += info["cost"]

    print(
        f"t={info['time'] / 3600:5.2f} h  dt={info['decision_dt']:6.1f} s  "
        f"target={info['target']:13s} soc={info['soc']:5.1f}%  "
        f"load={info['waste_load_kg']:7.1f} kg  reward={reward:7.3f}"
    )

env.close()

# -----------------------------
# Summary
# -----------------------------
print("\n========== Episode ==========")
print(f"End            : {'battery empty' if terminated else 'end of the shift'}")
print(f"Reward         : {total['reward']:.2f}")
print(f"Collected      : {total['collected'] / 1000:.2f} t")
print(f"Overflow       : {total['overflow'] / 1000:.2f} t")
print(f"Energy         : {total['energy']:.1f} kWh")
print(f"Final SOC      : {info['soc']:.1f}%")
print(f"Cost (CMDP)    : {total['cost']:.3f} h with SOC < {env.soc_min:.0f}%")
print("=============================")
