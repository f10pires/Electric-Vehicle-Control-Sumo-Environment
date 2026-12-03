from datetime import datetime, timedelta
from pathlib import Path
from WastecollectionEnv.sumo import Sumo
from WastecollectionEnv.ev import EV
from WastecollectionEnv.waste import Waste
import gymnasium as gym
import numpy as np
import random
import traci

# Fix random seed for reproducibility
random.seed(42)

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

class Initgeneral:
    def __init__(self, config, start):
        self.start = start
        self.Δt = float(config["step"])
        self.time = start

    def step(self):
        self.time = self.time + timedelta(seconds=self.Δt)



class EVGarbageTruck(gym.Env):
    def __init__(
        self, config, vehicles, start, additional, bins, evses, landfills, results_path
    ):
        super().__init__()

        # -----------------------------
        # Difficulty level: its values override the base config
        # -----------------------------
        self.level = str(config.get("level", 0))
        config = {**config, **config.get("levels", {}).get(self.level, {})}

        self.additional = additional
        self.bins       = bins
        self.evses      = evses
        self.landfills  = landfills
        self.destinations = {**bins, **evses, **landfills}
        self.action_decoder = list(bins) + list(evses) + list(landfills)
        self.results_path   = Path(results_path)
        self.config         = config.copy()
        self.config["additional-files"] = (
            self.results_path / "additional.add.xml"
        ).as_posix()

        # SUMO outputs in the results folder of this environment (one per parallel worker)
        self.results_path.mkdir(parents=True, exist_ok=True)
        self.config["statistic-output"] = (self.results_path / "project.statistics.xml").as_posix()
        self.config["tripinfo-output"]  = (self.results_path / "triping.xml").as_posix()
        self.vary_traffic = bool(config.get("vary_traffic", True))   # New SUMO / background traffic seed per episode

        # -----------------------------
        # Episode length and SUMO maximum time
        # -----------------------------
        self.max_time     = float(config["Max_time"])                                   # End of the SUMO day (s)
        self.episode_time = min(float(config.get("episode_time", self.max_time)), self.max_time)  # Weekday shift (s)
        self.warmup       = float(config.get("warmup_s", 1800))                         # Traffic warm-up (s)

        # -----------------------------
        # Week: shift of each day (weekday, saturday, sunday)
        # -----------------------------
        week = config.get("week", {})
        self.episode_mode     = week.get("mode", "shift")             # shift: 1 shift per episode | week: consecutive shifts
        self.days_per_episode = int(week.get("days_per_episode", 7))  # Shifts per episode (week mode)
        self.start_day        = int(week.get("start_day", 0))         # First day (Monday = 0)
        self.random_day       = bool(week.get("random_day", True))    # Shift mode: day drawn at reset
        self.overnight_soc    = float(week.get("overnight_soc", 1.0)) # SOC after the night at the garage (week mode)

        day_types = ["weekday"] * 5 + ["saturday", "sunday"]
        self.day_settings = []
        for day_type in day_types:
            s = week.get(day_type, {})
            self.day_settings.append({
                "type":          day_type,
                "shift_start":   float(s.get("shift_start_h", 6)) * 3600,                            # (s of the day)
                "shift_time":    self.episode_time * float(s.get("shift_hours_factor", 1.0)),        # (s)
                "traffic_scale": float(s.get("traffic_scale", 1.0)),
                "demand_factor": float(s.get("demand_factor", 1.0)),
                "profile":       s.get("profile", "daily_profile"),
            })

        # Day state of the episode
        self.episode_day0 = self.start_day   # Day of the week of the first shift
        self.days_done    = 0                # Shifts already finished in the episode
        self.new_shift    = False            # The last step started a new shift (week mode)
        self.overnight_unloaded_kg = 0.0     # Load left in the truck at the end of the shift (not rewarded)

        # -----------------------------
        # Clock: SUMO starts before the shift and warms up, so the traffic and
        # the waste daily profile use the same time of day
        # -----------------------------
        first = self.day_settings[self.start_day]
        self.config["sim_begin"]     = int(max(first["shift_start"] - self.warmup, 0))
        self.config["traffic_scale"] = first["traffic_scale"]
        simulation = Sumo(
            self.config, additional=additional, bins=bins, evses=evses, landfills=landfills
        )
        self.simulation = simulation
        simulation.run()                              # Start simulation

        self.vehicles   = vehicles
        self.ids        = vehicles.keys()
        self.general    = Initgeneral(config, start)   # Time control and global parameters
        self.evs        = []                           # Created at the start of each shift
        self.first_reset = True                        # The first shift can use the simulation started above

        # Gym interface supports one truck for now
        if len(self.ids) != 1:
            raise ValueError(f"EVGarbageTruck supports one truck for now, got {len(self.ids)}.")

        # Garage: at a landfill. The truck starts each shift waiting there
        self.garage = config.get("garage", next(iter(landfills), None))
        if self.garage is not None and self.garage not in landfills:
            raise ValueError(f"Garage '{self.garage}' must be a landfill: {list(landfills)}.")

        self.done       = False                                  # Episode termination flag

        # -----------------------------
        # Shift
        # -----------------------------
        self.step_length   = float(config["step"])                # Simulation step (s)
        self.episode_start = 0.0                                  # Simulation time at the start of the shift (s)
        self.shift_time    = self.episode_time                    # Length of the current shift (s)
        self.initial_soc   = config.get("initial_soc", [0.5, 1.0])  # Initial SOC range (0 to 1)

        # -----------------------------
        # Decision points
        # -----------------------------
        self.decision_interval = float(config.get("decision_interval", 120))  # Max time between decisions (s)
        self.decision_dt       = 0.0                                          # Time elapsed in the last step (s)

        # -----------------------------
        # Waste
        # -----------------------------
        self.waste = Waste(bins, config, config.get("initial_fill", [0.2, 0.6]))
        self.waste.set_week(
            [s["profile"] for s in self.day_settings],
            [s["demand_factor"] for s in self.day_settings],
        )
        self.service_places = {**bins, **landfills}   # Stops that cannot be interrupted (collection / unloading)

        # Service times (s): collection per container (if given) or fixed, unloading at the landfill
        if "service_time_container_s" in config:
            self.collection_time = {
                b: float(config["service_time_container_s"]) * self.waste.containers[b] for b in bins
            }
        else:
            self.collection_time = {b: float(config.get("collection_time_s", 90)) for b in bins}
        self.unload_time = float(config.get("unload_time_s", 60))
        self.hold_gap    = 10.0   # Wait stop position after the end of the place (m)

        # -----------------------------
        # Truck
        # -----------------------------
        self.truck_model = config.get("truck_model", "weight")              # weight | compacted
        self.load_mass   = bool(config.get("load_mass", False))             # SUMO mass follows the load
        self.empty_mass  = float(config.get("empty_mass_kg", 0)) or None    # Empty truck mass (kg)
        self.battery_capacity = config.get("battery_capacity_kwh")          # Overrides the vType battery (kWh)
        self.charging_power   = config.get("charging_power_kw")             # Overrides the chargers power (kW)

        # -----------------------------
        # Step accumulators (info and reward)
        # -----------------------------
        self.collected_kg = 0.0   # Waste collected in the last step (kg)
        self.unloaded_kg  = 0.0   # Waste unloaded at the landfill in the last step (kg)
        self.overflow_kg  = 0.0   # Waste that overflowed the bins in the last step (kg)
        self.energy_kwh   = 0.0   # Energy consumed in the last step (kWh)
        self.low_soc_s    = 0.0   # Time with SOC below soc_min in the last step (s)
        self.switched     = False # Destination changed on the way in the last step
        self.battery_empty = False # Battery reached zero in the last step
        self.action_failed = False # SUMO refused the last action (previous plan kept)
        self.last_action   = None  # Last action: "CONTINUE" or a destination
        self.teleports     = 0     # Times the truck was teleported by SUMO in the last step

        # -----------------------------
        # Reward and cost (CMDP)
        # -----------------------------
        # reward = sum of the weighted components (registered separately in info)
        # cost   = hours with SOC below soc_min (constraint for a CMDP algorithm)
        self.reward_weights = {
            "collected": 0.5,       # per tonne collected at a bin
            "unloaded": 0.5,        # per tonne unloaded at the landfill
            "overflow": 2.0,        # per tonne that overflowed the bins
            "energy": 0.05,         # per kWh consumed
            "switch": 0.1,          # per destination change on the way
            "battery_empty": 100,   # battery reached zero (end of episode)
            **config.get("reward_weights", {})
        }
        self.soc_min     = float(config.get("soc_min", 20))     # SOC constraint (%)
        self.cost_weight = float(config.get("cost_weight", 0))  # > 0: cost also subtracted from the reward (no CMDP)
        self.reward_components = {}
        self.cost              = 0.0

        # -----------------------------
        # Spaces
        # -----------------------------
        # Action: index of the destination in action_decoder (bins + evses + landfills),
        # or CONTINUE (last index): keep going to the current destination / keep waiting
        n_places = len(self.action_decoder)
        self.CONTINUE = n_places
        self.action_space = gym.spaces.Discrete(n_places + 1)

        # Observation (all values between 0 and 1):
        #   time, soc, waste load, free             -> 4
        #   current target (one-hot)                -> n_places
        #   distance to each place                  -> n_places
        #   fill level of each bin (sensor)         -> n_bins
        #   time of day: sin and cos (in [0, 1])    -> 2
        #   occupancy of each charger               -> n_evses
        #   day of the week: sin, cos, weekend      -> 3
        # The fill rate is not given: the agent has to learn it (bin, time of day, day)
        # Distances above max_obs_dist are 1 (m). "auto": longest road distance between
        # two places of the network, with a margin (fits the scale of each scenario)
        max_obs_dist = config.get("max_obs_dist", "auto")
        self.max_obs_dist = (
            self._longest_place_distance(vehicles) * float(config.get("obs_dist_margin", 1.25))
            if max_obs_dist == "auto" else float(max_obs_dist)
        )
        obs_size = 4 + 2 * n_places + len(bins) + 2 + len(evses) + 3

        # Charger places: station length / space of one vehicle (at least 1)
        self.charger_slot_m = 7.5   # Vehicle length + gap (m)
        self.charger_slots  = {
            e: max(1, int((float(evses[e]["endPos"]) - float(evses[e]["startPos"])) // self.charger_slot_m))
            for e in evses
        }
        self.observation_space = gym.spaces.Box(0.0, 1.0, shape=(obs_size,), dtype=np.float32)

    # -----------------------------
    # Calendar
    # -----------------------------
    @property
    def day(self):
        """Day of the week of the current shift (Monday = 0)."""
        return (self.episode_day0 + self.days_done) % 7

    def week_time(self, now: float):
        """Time since Monday 00:00 of the first week of the episode (s)."""
        return (self.episode_day0 + self.days_done) * 86400 + now


    def step(self, action: int):

        if self.done:
            raise RuntimeError("Episode finished: call reset() before step().")

        reward = 0

        # 1. Decode action: CONTINUE or a destination (a new request, also if it is
        #    the current destination: e.g. collect the same bin again)
        action = int(action)
        destination = None if action == self.CONTINUE else self.action_decoder[action]
        self.last_action = "CONTINUE" if destination is None else destination

        self.switched      = False
        self.action_failed = False
        for ev in self.evs:
            # EV já saiu da simulação (chegou ao fim da rota)
            if ev.arrived:
                continue

            # CONTINUAR: segue para o destino atual ou continua esperando
            if destination is None:
                continue

            # Troca de destino com o EV a caminho (não parado esperando, recarregando ou no aterro)
            on_the_way = ev.target is not None and not ev.free
            applied    = self._apply_action(ev, destination)
            if applied and on_the_way:
                self.switched = True

        # 2. Simulation steps until the next decision point:
        #    - an EV got free (arrived at its destination / finished a collection)
        #    - or decision_interval elapsed (lets the agent change route on the way)
        #    - or the shift ended (week mode: the next shift starts after the night)
        start_time = traci.simulation.getTime()
        start_week = self.week_time(start_time)
        wait_free  = False   # Interval elapsed during a collection: wait for the EV to get free
        terminated = False
        truncated  = False

        self.collected_kg  = 0.0
        self.unloaded_kg   = 0.0
        self.overflow_kg   = 0.0
        self.low_soc_s     = 0.0
        self.battery_empty = False
        self.teleports     = 0
        self.new_shift     = False
        self.overnight_unloaded_kg = 0.0
        energy_start       = sum(ev.energy_used for ev in self.evs)
        energy_shifts      = 0.0   # Energy of shifts already finished in this step (week mode)

        while True:
            traci.simulationStep()

            # Mark EVs removed by SUMO at the end of their route
            arrived_ids = traci.simulation.getArrivedIDList()
            for ev in self.evs:
                if ev.vehicle_id in arrived_ids:
                    ev.arrived = True

            # Truck teleported by SUMO (gridlock resolved after time-to-teleport)
            teleported = traci.simulation.getStartingTeleportIDList()
            self.teleports += sum(1 for ev in self.evs if ev.vehicle_id in teleported)

            # Bins fill up
            now = traci.simulation.getTime()
            self.overflow_kg += self.waste.update(self.step_length, self.week_time(now))

            # Event: EV just got free
            event = False
            busy  = False
            for ev in self.evs:
                if ev.arrived:
                    continue

                # Collection / unloading when the EV arrives at the place
                new_place = ev.update_stop()
                if new_place in self.bins:
                    collected = self.waste.collect(new_place, ev.free_capacity())
                    ev.load_waste(collected)
                    self.collected_kg += collected
                elif new_place in self.landfills:
                    self.unloaded_kg += ev.unload_waste()

                # Service of the current destination done (or in progress: charging)
                if new_place is not None and new_place == ev.target:
                    ev.served = True

                # Free: stopped and not in service (waiting or charging)
                free = ev.stop_place is not None and ev.stop_place not in self.service_places
                if free and not ev.free:
                    event = True
                ev.free = free

                if ev.stop_place in self.service_places:
                    busy = True

                # Battery empty / below the SOC constraint
                ev.update_energy()
                if ev.energy <= 0:
                    self.battery_empty = True
                    terminated = True
                if ev.soc < self.soc_min:
                    self.low_soc_s += self.step_length

            # All EVs left the simulation
            if all(ev.arrived for ev in self.evs):
                terminated = True

            if terminated:
                self.done = True
                break

            # End of the shift
            if now - self.episode_start >= self.shift_time or now >= self.max_time:
                last_shift = self.episode_mode != "week" or self.days_done + 1 >= self.days_per_episode
                if last_shift:
                    truncated = True
                    self.done = True
                    break

                # Week mode: night at the garage and next shift (a decision point)
                energy_shifts += sum(ev.energy_used for ev in self.evs) - energy_start
                self.overflow_kg += self._next_shift(self.week_time(now))
                energy_start = sum(ev.energy_used for ev in self.evs)
                break

            if event:
                break

            # Interval: not during a collection (the action would be ignored).
            # If it elapses during one, the next decision is when the EV gets free
            elapsed = now - start_time
            if elapsed >= self.decision_interval:
                if busy:
                    wait_free = True
                elif not wait_free:
                    break

        # Time between decisions (week time: includes the night in week mode)
        self.decision_dt = self.week_time(traci.simulation.getTime()) - start_week

        # 3. Observation, reward and information
        obs = self.get_obs()
        self.energy_kwh = energy_shifts + sum(ev.energy_used for ev in self.evs) - energy_start

        reward = self._compute_reward()

        return obs, reward, terminated, truncated and not terminated, self._get_info()

    def _compute_reward(self):
        """Reward = sum of the weighted components. Each component is kept in
        self.reward_components (and in info) to allow multi-objective methods."""
        w = self.reward_weights

        self.reward_components = {
            "collected":     w["collected"] * self.collected_kg / 1000,
            "unloaded":      w["unloaded"] * self.unloaded_kg / 1000,
            "overflow":     -w["overflow"] * self.overflow_kg / 1000,
            "energy":       -w["energy"] * self.energy_kwh,
            "switch":       -w["switch"] * (1.0 if self.switched else 0.0),
            "battery_empty": -w["battery_empty"] * (1.0 if self.battery_empty else 0.0),
        }

        # CMDP cost: hours with SOC below soc_min
        self.cost = self.low_soc_s / 3600

        reward = sum(self.reward_components.values())

        # Without a CMDP algorithm, the cost can be added to the reward as a fixed penalty
        if self.cost_weight > 0:
            reward -= self.cost_weight * self.cost

        return float(reward)

    # -----------------------------
    # Actions
    # -----------------------------
    def _apply_action(self, ev, destination: str):
        # Mesmo destino: só é um novo pedido se o EV já terminou o serviço e está
        # esperando depois do lugar (coletar de novo, descarregar de novo).
        # A caminho dele ou dentro dele (ex.: recarregando) não muda nada
        if ev.target == destination and ev.stop_place != "":
            return False

        # Coleta ou descarga em andamento: a nova ação é aplicada quando ela terminar
        elif ev.action.is_busy(self.service_places):
            return False

        # O EV tem que ir para o outro destino
        previous, previous_served = ev.target, ev.served
        was_stopped = traci.vehicle.isStopped(ev.vehicle_id)

        try:
            self._plan_destination(ev, destination, was_stopped)

        except traci.TraCIException as e:
            # Ação não aplicada: volta ao plano anterior, para a observação
            # (destino atual) continuar igual à rota executada
            print(f"[{ev.vehicle_id}] Action '{destination}' not applied: {e}")
            self.action_failed = True
            self._restore_plan(ev, previous, previous_served, was_stopped)
            return False

        ev.target = destination
        ev.served = False
        ev.update_finalroute()
        return True

    def _plan_destination(self, ev, destination: str, was_stopped: bool):
        """Route and stops to the destination: place stop (service) and the wait after it.
        Raises traci.TraCIException if SUMO refuses it."""
        dest_edge = traci.lane.getEdgeID(self.destinations[destination]["lane"])

        # Cancel the stops of the previous destination
        ev.action.clear_stops()

        place     = self.destinations[destination]
        place_end = float(place["endPos"])
        hold_pos  = place_end + self.hold_gap   # Espera logo depois da vaga

        try:
            self._schedule_place(ev, destination, dest_edge)

        except traci.TraCIException:
            # O lugar está na edge atual, mas já ficou para trás:
            # dá a volta na quadra e retorna
            ev.action.clear_stops()
            ev.action.loop_route(dest_edge)
            self._schedule_place(ev, destination, dest_edge, change_target=False)

            # A espera também precisa ficar atrás do EV na primeira passagem pela
            # edge (o SUMO usa a primeira passagem à frente), entre a vaga e o EV
            vehicle_pos = traci.vehicle.getLanePosition(ev.vehicle_id)
            if vehicle_pos - place_end < 2.0:
                raise traci.TraCIException(f"Vehicle is inside the place '{destination}'.")
            hold_pos = (place_end + vehicle_pos) / 2

        # Depois do destino, espera parado pela próxima ação
        ev.action.hold_at_end(place["lane"], hold_pos)

        # Sai da parada atual (espera, recarga ou aterro)
        if was_stopped:
            ev.action.skip_stop()
        return

    def _restore_plan(self, ev, previous: str, previous_served: bool, was_stopped: bool):
        """After a refused action: route and stops of the previous destination again."""
        if previous is None:
            ev.target = None
            self._keep_in_simulation(ev)
            return

        try:
            if previous_served or was_stopped:
                # Serviço já feito (esperando, recarregando ou indo para a espera):
                # só a rota até o lugar e a espera depois dele
                place     = self.destinations[previous]
                dest_edge = traci.lane.getEdgeID(place["lane"])
                ev.action.clear_stops()                       # keeps the stop where it is now
                traci.vehicle.changeTarget(ev.vehicle_id, dest_edge)
                if not (was_stopped and ev.stop_place == ""):  # not already at the wait
                    ev.action.hold_at_end(place["lane"], float(place["endPos"]) + self.hold_gap)
            else:
                # A caminho do lugar: serviço e espera de novo
                self._plan_destination(ev, previous, was_stopped=False)

            ev.target = previous
            ev.served = previous_served

        except traci.TraCIException as e:
            print(f"[{ev.vehicle_id}] Previous plan '{previous}' not restored: {e}")
            ev.target = None
            self._keep_in_simulation(ev)
        return

    def _schedule_place(self, ev, destination: str, dest_edge: str, change_target: bool = True):
        """Stop at the destination: collection, charging or unloading."""
        if destination in self.bins:
            ev.action.waste_collection(dest_edge, destination, self.collection_time[destination], change_target)
        elif destination in self.evses:
            ev.action.recharge_substation(dest_edge, destination, change_target)
        elif destination in self.landfills:
            # Empty truck (e.g. going to the garage to wait): no unloading time
            unload_time = self.unload_time if ev.waste_load > 0 else 1.0
            ev.action.go_to_landfill(dest_edge, destination, unload_time, change_target)
        return

    def _keep_in_simulation(self, ev):
        """After a failed action: wait at the end of the current route, so SUMO
        does not remove the vehicle (if it is stopped, it stays where it is)."""
        try:
            ev.action.clear_stops()
            last_edge = ev.action.route_end()
            ev.action.hold_at_end(f"{last_edge}_0")
        except traci.TraCIException as e:
            print(f"[{ev.vehicle_id}] Could not keep the vehicle waiting: {e}")
        return

    # -----------------------------
    # Observation and information
    # -----------------------------
    def get_obs(self):
        # observation: what the agent can "see" - EV position, velocity, soc, etc.
        ev = self.evs[0]
        ev.general_up()
        now = traci.simulation.getTime()

        # Time encoder: fraction of the shift
        time_encoder = (now - self.episode_start) / self.shift_time

        # Distances to every place, in the action order (inf -> 1)
        distances = {
            **ev.distances_to_bins(),
            **ev.distances_to_evses(),
            **ev.distances_to_landfills()
        }

        obs = [
            time_encoder,                                   # time encoder
            ev.soc / 100,                                   # soc
            ev.waste_load / ev.waste_capacity,              # truck trash capacity
            1.0 if ev.free else 0.0,                        # ready for a new action
        ]
        obs += [1.0 if place == ev.target else 0.0 for place in self.action_decoder]      # current target
        obs += [min(distances[place] / self.max_obs_dist, 1.0) for place in self.action_decoder]  # distance to bins, evses and landfills
        obs += self.waste.fill_ratio()                      # fill level of each bin

        # Time of day as a circle (23h and 0h are close), mapped to [0, 1]
        day_angle = 2 * np.pi * (now % 86400) / 86400
        obs += [(np.sin(day_angle) + 1) / 2, (np.cos(day_angle) + 1) / 2]

        # Occupancy of each charger by other vehicles (background EVs)
        obs += self.charger_occupancy(ev)

        # Day of the week as a circle (Sunday and Monday are close) and weekend flag
        week_angle = 2 * np.pi * self.day / 7
        obs += [(np.sin(week_angle) + 1) / 2, (np.cos(week_angle) + 1) / 2,
                1.0 if self.day >= 5 else 0.0]

        return np.clip(np.array(obs, dtype=np.float32), 0.0, 1.0)

    def _longest_place_distance(self, vehicles: dict):
        """Longest road distance between two places (bins, chargers, landfills) (m)."""
        vehicle_type = next(iter(vehicles.values()))["type"]
        edges = [traci.lane.getEdgeID(place["lane"]) for place in self.destinations.values()]

        longest = 0.0
        for a in edges:
            for b in edges:
                if a != b:
                    route = traci.simulation.findRoute(a, b, vType=vehicle_type)
                    if route.edges:
                        longest = max(longest, route.length)
        return longest

    def charger_occupancy(self, ev):
        """Vehicles charging at each charger (without the truck) / places of the charger."""
        occupancy = []
        for evse in self.evses:
            others = [v for v in traci.chargingstation.getVehicleIDs(evse) if v != ev.vehicle_id]
            occupancy.append(min(len(others) / self.charger_slots[evse], 1.0))
        return occupancy

    def _get_info(self):
        ev = self.evs[0]
        info = {
            "level": self.level,
            "day": self.day,
            "day_name": DAY_NAMES[self.day],
            "weekend": self.day >= 5,
            "shift": self.days_done,
            "new_shift": self.new_shift,
            "time": traci.simulation.getTime(),
            "action": self.last_action,
            "decision_dt": self.decision_dt,
            "target": ev.target,
            "soc": ev.soc,
            "waste_load_kg": ev.waste_load,
            "collected_kg": self.collected_kg,
            "unloaded_kg": self.unloaded_kg,
            "overflow_kg": self.overflow_kg,
            "overnight_unloaded_kg": self.overnight_unloaded_kg,
            "energy_kwh": self.energy_kwh,
            "low_soc_s": self.low_soc_s,
            "switched": self.switched,
            "action_failed": self.action_failed,
            "teleports": self.teleports,
            "bins_fill": dict(zip(self.waste.ids, self.waste.fill_ratio())),
            "reward_components": dict(self.reward_components),  # weighted, sum = reward (without cost)
            "cost": self.cost,                                  # CMDP constraint: hours with SOC < soc_min
        }
        return info

    # -----------------------------
    # Episode and shifts
    # -----------------------------
    def reset(self, seed=None, options=None):
        # termo aleatório de inicialização
        super().reset(seed=seed)
        options = options or {}

        # Day of the first shift: given, drawn (shift mode) or the start day of the week
        if "day" in options:
            self.episode_day0 = int(options["day"]) % 7
        elif self.episode_mode == "shift" and self.random_day:
            self.episode_day0 = int(self.np_random.integers(0, 7))
        else:
            self.episode_day0 = self.start_day
        self.days_done = 0

        # Random initial state: bins and battery
        self.waste.reset(self.np_random)
        self._start_shift(self.np_random.uniform(*self.initial_soc))

        self.done          = False
        self.decision_dt   = 0.0
        self.collected_kg  = 0.0
        self.unloaded_kg   = 0.0
        self.overflow_kg   = 0.0
        self.energy_kwh    = 0.0
        self.low_soc_s     = 0.0
        self.switched      = False
        self.battery_empty = False
        self.action_failed = False
        self.teleports     = 0
        self.new_shift     = False
        self.overnight_unloaded_kg = 0.0
        self.last_action   = None
        self.reward_components = {name: 0.0 for name in self.reward_weights}
        self.cost          = 0.0

        return self.get_obs(), self._get_info()

    def _start_shift(self, soc: float):
        """Start the shift of self.day: SUMO with the traffic of the day, warm-up,
        truck waiting at the garage with the given SOC (0 to 1)."""
        settings = self.day_settings[self.day]

        # Traffic seed of the shift: drawn from the episode seed (vary_traffic)
        # or fixed in the config
        traffic_seed = (
            int(self.np_random.integers(0, 2**31 - 1)) if self.vary_traffic
            else int(self.config["seed"])
        )
        begin = int(max(settings["shift_start"] - self.warmup, 0))

        # Restart SUMO (the first shift can use the simulation from __init__,
        # if it has the same settings)
        same = (
            self.first_reset
            and traffic_seed == int(self.simulation.config["seed"])
            and begin == self.simulation.config["sim_begin"]
            and settings["traffic_scale"] == self.simulation.config["traffic_scale"]
        )
        self.first_reset = False
        if not same:
            self.simulation.config["sim_begin"]     = begin
            self.simulation.config["traffic_scale"] = settings["traffic_scale"]
            self.simulation.reload(seed=traffic_seed)

        # Warm-up until the shift starts (traffic already on the streets)
        self.simulation.run_until(settings["shift_start"])

        # The shift must start at its time (same traffic for every strategy)
        now = traci.simulation.getTime()
        if abs(now - settings["shift_start"]) > self.step_length:
            raise RuntimeError(
                f"{DAY_NAMES[self.day]} shift started at {now / 3600:.2f} h "
                f"instead of {settings['shift_start'] / 3600:.2f} h."
            )

        # The truck starts at the garage (instead of the initial_edge of vehicles.json)
        vehicles = self.vehicles
        if self.garage is not None:
            garage_edge = traci.lane.getEdgeID(self.landfills[self.garage]["lane"])
            vehicles = {
                vid: {**data, "initial_edge": garage_edge, "destination_id": garage_edge}
                for vid, data in self.vehicles.items()
            }

        self.evs = [
            EV(vehicles, vehicle_id, self.bins, self.evses, self.landfills)
            for vehicle_id in self.ids
        ]

        # Waiting at the garage for the first action
        if self.garage is not None:
            garage = self.landfills[self.garage]
            for ev in self.evs:
                ev.action.hold_at_end(garage["lane"], float(garage["endPos"]) + self.hold_gap)
                ev.target = self.garage
                ev.served = True

        # Chargers power (all the chargers of the scenario)
        if self.charging_power:
            for evse in self.evses:
                traci.chargingstation.setChargingPower(evse, float(self.charging_power) * 1000)

        # Truck capacity, battery and mass
        for ev in self.evs:
            ev.waste_capacity = self._truck_capacity(self.vehicles[ev.vehicle_id])
            if self.battery_capacity:
                traci.vehicle.setParameter(ev.vehicle_id, "device.battery.capacity", str(float(self.battery_capacity) * 1000))
            if self.load_mass:
                ev.empty_mass = self.empty_mass or traci.vehicle.getMass(ev.vehicle_id)
                ev.update_mass()
            ev.set_soc(soc)

        # Day factor of the bins (day-to-day variation)
        self.waste.new_day()

        self.episode_start = traci.simulation.getTime()
        self.shift_time    = settings["shift_time"]
        return

    def _next_shift(self, end_week_time: float):
        """Week mode: night between two shifts. The truck goes back to the garage
        (the load left is unloaded, without reward) and is recharged; the bins keep
        filling until the next shift. Returns the overflow of the night (kg)."""
        self.overnight_unloaded_kg = sum(ev.waste_load for ev in self.evs)

        next_day  = (self.day + 1) % 7
        next_week = (self.episode_day0 + self.days_done + 1) * 86400 + self.day_settings[next_day]["shift_start"]
        overflow  = self.waste.fill_between(end_week_time, next_week)

        self.days_done += 1
        self._start_shift(self.overnight_soc)
        self.new_shift = True
        return overflow

    def _truck_capacity(self, vehicle: dict):
        """Waste capacity (kg).
            weight    : waste_capacity_kg
            compacted : min(max payload, body volume · compacted density)"""
        if self.truck_model == "compacted":
            return min(
                float(vehicle["max_payload_kg"]),
                float(vehicle["body_volume_m3"]) * float(vehicle["compaction_density_kg_m3"])
            )
        return float(vehicle["waste_capacity_kg"])

    def close(self):
        traci.close()
        pass

    def updateinfo(self):
        info = {
            "speedKm": self.ev.speedKm,
            "edge": self.ev.edge,
            "total_dist": self.ev.total_dist,
            "dest": self.ev.dest,
            "dist_to_dest": self.ev.dist_to_dest,
            "vType": self.ev.vehicle_type,
            "soc": self.ev.soc
        }
        self.registration.accumulate_information(info, self.general.time)

        return
