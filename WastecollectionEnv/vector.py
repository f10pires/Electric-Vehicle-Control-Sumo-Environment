"""Parallel environments: one SUMO per process.

Usage (training script):

    from WastecollectionEnv.vector import make_vector_env

    if __name__ == "__main__":            # required on Windows (processes are spawned)
        envs = make_vector_env(8, "data/example1", level=2)
        obs, info = envs.reset(seed=0)    # env i uses seed 0 + i

The background routes are generated once (prepare_scenario) in the main process;
the workers only read them and write their outputs to Results/<scenario>/env_<rank>.

This module does not import traci at the top: with libsumo=True the variable
LIBSUMO_AS_TRACI must be set in the worker before traci is imported.
"""
import json
import os
from pathlib import Path
from datetime import datetime


def load_scenario(scenario_dir):
    """Read the JSON files of a scenario folder (data/<scenario>)."""
    scenario_dir = Path(scenario_dir)
    names = ("config", "vehicles", "additional", "bins", "evses", "landfills")
    data = {}
    for name in names:
        with open(scenario_dir / f"{name}.json", encoding="utf-8") as f:
            data[name] = json.load(f)
    return data


def prepare_scenario(scenario_dir, results_root=None):
    """Generate the background traffic routes once, before starting the workers."""
    from WastecollectionEnv.sumo import Sumo

    data = load_scenario(scenario_dir)
    results_root = Path(results_root or Path("Results") / Path(scenario_dir).name)
    results_root.mkdir(parents=True, exist_ok=True)

    simulation = Sumo(
        data["config"], additional=data["additional"], bins=data["bins"],
        evses=data["evses"], landfills=data["landfills"]
    )
    simulation.prepare_routes()

    if not Path(data["config"]["route-mista"]).exists():
        raise RuntimeError(f"Routes were not generated: {data['config']['route-mista']}")
    return


class EnvFactory:
    """Creates one environment inside a worker process (picklable for spawn)."""
    def __init__(self, scenario_dir, rank, results_root=None, level=None,
                 overrides=None, libsumo=False, port_base=None):
        self.scenario_dir = str(scenario_dir)
        self.rank         = rank
        self.results_root = str(results_root or Path("Results") / Path(scenario_dir).name)
        self.level        = level
        self.overrides    = overrides or {}
        self.libsumo      = libsumo
        self.port_base    = port_base

    def __call__(self):
        # libsumo: SUMO inside the Python process (faster). Must be set before traci is imported
        if self.libsumo:
            os.environ["LIBSUMO_AS_TRACI"] = "1"

        from WastecollectionEnv.environment.WasteCollectionEnv import EVGarbageTruck

        data   = load_scenario(self.scenario_dir)
        config = {
            **data["config"],
            "gui": False,               # no GUI in the workers
            "generate_routes": False,   # routes generated once by prepare_scenario
            "sim_outputs": False,       # no SUMO output files when training
            **self.overrides,
        }
        if self.level is not None:
            config["level"] = self.level
        if self.port_base:
            config["traci_port"] = self.port_base + self.rank

        return EVGarbageTruck(
            config=config, vehicles=data["vehicles"], start=datetime(2026, 1, 1),
            additional=data["additional"], bins=data["bins"], evses=data["evses"],
            landfills=data["landfills"],
            results_path=Path(self.results_root) / f"env_{self.rank}",
        )


def make_env(scenario_dir, rank, **kwargs):
    """Environment constructor for gymnasium / Stable-Baselines3 vector envs."""
    return EnvFactory(scenario_dir, rank, **kwargs)


def make_vector_env(n_envs, scenario_dir, prepare=True, **kwargs):
    """n_envs environments, each in its own process (gymnasium AsyncVectorEnv)."""
    import gymnasium as gym

    if prepare:
        prepare_scenario(scenario_dir, kwargs.get("results_root"))

    return gym.vector.AsyncVectorEnv(
        [make_env(scenario_dir, rank, **kwargs) for rank in range(n_envs)],
        context="spawn",
    )
