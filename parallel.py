"""Example: heuristic policy in parallel environments (one SUMO per process).

    .venv\\Scripts\\python.exe parallel.py

Edit the global variables below to change the run.
The background routes are generated once; each worker writes to Results/<scenario>/env_<k>.
"""
from WastecollectionEnv.vector import make_vector_env, load_scenario
from TruckControl.rule_based import RuleBased
import numpy as np
import time


# -----------------------------
# Run settings
# -----------------------------
SCENARIO = "data/example1"
N_ENVS   = 8       # Parallel environments (processes)
EPISODES = 1       # Episodes (shifts) per environment
LEVEL    = None    # Difficulty level (None: config.json)
SEED     = 0       # Environment i uses SEED + i
LIBSUMO  = True    # True: SUMO inside Python (faster, no GUI) | False: TraCI


def main():
    # Heuristic policy (same action order as the environment)
    data = load_scenario(SCENARIO)
    action_decoder = list(data["bins"]) + list(data["evses"]) + list(data["landfills"])
    policy = RuleBased(action_decoder, data["bins"], data["evses"], data["landfills"], min_fill=0.6)

    # -----------------------------
    # Parallel environments
    # -----------------------------
    t0 = time.time()
    envs = make_vector_env(N_ENVS, SCENARIO, level=LEVEL, libsumo=LIBSUMO)
    obs, info = envs.reset(seed=SEED)
    print(f"{N_ENVS} environments ready in {time.time() - t0:.1f} s "
          f"({'libsumo' if LIBSUMO else 'TraCI'})")

    # Per environment accumulators
    reward    = np.zeros(N_ENVS)
    collected = np.zeros(N_ENVS)
    overflow  = np.zeros(N_ENVS)
    energy    = np.zeros(N_ENVS)
    episodes  = np.zeros(N_ENVS, dtype=int)
    reset_next = np.zeros(N_ENVS, dtype=bool)   # autoreset: the next step only resets
    results = []

    t1 = time.time()
    decisions = 0
    while episodes.min() < EPISODES:
        actions = np.array([policy.get_action(o) for o in obs])
        obs, r, terminated, truncated, info = envs.step(actions)

        # Steps that only reset an environment do not count
        active = ~reset_next
        decisions += int(active.sum())
        reward    += np.where(active, r, 0.0)
        collected += np.where(active, info["collected_kg"], 0.0)
        overflow  += np.where(active, info["overflow_kg"], 0.0)
        energy    += np.where(active, info["energy_kwh"], 0.0)

        done = (terminated | truncated) & active
        for i in np.flatnonzero(done):
            if episodes[i] < EPISODES:
                results.append((i, reward[i], collected[i], overflow[i], energy[i], bool(terminated[i])))
                print(f"env {i:2d} episode {episodes[i]}: reward={reward[i]:6.2f}  "
                      f"collected={collected[i] / 1000:5.2f} t  overflow={overflow[i] / 1000:5.2f} t  "
                      f"energy={energy[i]:6.1f} kWh  {'battery empty' if terminated[i] else 'end of shift'}")
            episodes[i] += 1
            reward[i] = collected[i] = overflow[i] = energy[i] = 0.0

        reset_next = terminated | truncated

    elapsed = time.time() - t1
    envs.close()

    # -----------------------------
    # Summary
    # -----------------------------
    res = np.array([row[1:5] for row in results])
    print("\n========== Summary ==========")
    print(f"Episodes       : {len(results)}")
    print(f"Reward         : {res[:, 0].mean():.2f} +/- {res[:, 0].std():.2f}")
    print(f"Collected      : {res[:, 1].mean() / 1000:.2f} t")
    print(f"Overflow       : {res[:, 2].mean() / 1000:.2f} t")
    print(f"Energy         : {res[:, 3].mean():.1f} kWh")
    print(f"Speed          : {decisions / elapsed:.1f} decisions/s ({elapsed:.0f} s)")
    print("=============================")


# Required on Windows: the workers are new processes that import this file
if __name__ == "__main__":
    main()
