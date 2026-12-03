"""Assisted test: opens sumo-gui to watch the heuristic policy acting.

    .venv\\Scripts\\python.exe test.py

Edit the global variables below to change the run.
In sumo-gui: Locate -> Vehicles -> ev1, right click -> Start Tracking to follow the truck.
The simulation starts at 5:30 (30 min of traffic warm-up); the truck appears at 6:00.
"""
from WastecollectionEnv.vector import load_scenario
from WastecollectionEnv.environment import WasteCollectionEnv
from TruckControl.rule_based import RuleBased
from datetime import datetime
from pathlib import Path


# -----------------------------
# Run settings
# -----------------------------
SCENARIO = Path("data/example1")
HOURS    = 1.0     # Episode length (h)
DELAY    = 20      # GUI delay per simulation step (ms); 0 = as fast as possible
LEVEL    = None    # Difficulty level (None: config.json)
SEED     = 42


def main():
    data   = load_scenario(SCENARIO)
    config = data["config"]

    # -----------------------------
    # GUI and a short episode
    # -----------------------------
    config["gui"]   = True
    config["delay"] = str(DELAY)
    if LEVEL is not None:
        config["level"] = LEVEL
    level = str(config["level"])
    config["levels"][level]["episode_time"] = int(HOURS * 3600)

    env = WasteCollectionEnv.EVGarbageTruck(
        config=config, vehicles=data["vehicles"], start=datetime(2026, 1, 1),
        additional=data["additional"], bins=data["bins"], evses=data["evses"],
        landfills=data["landfills"], results_path=Path("Results") / SCENARIO.name,
    )
    policy = RuleBased(env.action_decoder, env.bins, env.evses, env.landfills, min_fill=0.6)

    obs, info = env.reset(seed=SEED)
    env.evs[0].action.verbose = True   # print each action (collection, charging, landfill)
    print(f"Level {env.level} | {HOURS:.1f} h | bins: "
          + ", ".join(f"{b} {f:.0%}" for b, f in info["bins_fill"].items()))

    terminated = truncated = False
    while not (terminated or truncated):
        obs, reward, terminated, truncated, info = env.step(policy.get_action(obs))

        print(
            f"t={info['time'] / 3600:5.2f} h  target={info['target']:13s} "
            f"soc={info['soc']:5.1f}%  load={info['waste_load_kg']:7.1f} kg  "
            f"collected={info['collected_kg']:6.0f} kg  reward={reward:6.3f}  bins: "
            + " ".join(f"{f:.0%}" for f in info["bins_fill"].values())
        )

    env.close()


if __name__ == "__main__":
    main()
