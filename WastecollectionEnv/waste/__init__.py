import numpy as np

class Waste:
    """Waste in the bins, tracked as volume (m³). Mass = volume · loose density.

    Fill models:
        linear  : V_i(t) = V_i(0) + r_i · t   (deterministic, level 0)
        poisson : V_i(t) = V_i(0) + Σ_{k=1}^{N_i(t)} v_k   (compound Poisson)
                  N_i(t) ~ Poisson with rate λ_i(t) = λ̄_i · s_d · p_d(hour(t)) · ε_i
                  v_k    ~ LogNormal (deposit volume)
                  p_d(h) = daily profile of the day d (weekday / weekend, mean 1)
                  s_d    = demand factor of the day d
                  ε_i    ~ LogNormal (day factor, mean 1, drawn every day)

    Time t is the week time: seconds since Monday 00:00 (day = t // 86400 % 7).
    Sensors: fill level only. The fill rate is not measured: the agent has to learn it.
    """
    def __init__(self, bins: dict, config: dict, initial_fill: list):
        model = config.get("waste_model", {})

        # -----------------------------
        # Model parameters
        # -----------------------------
        self.fill_model    = config.get("fill_model", "linear")
        self.density       = float(model.get("loose_density_kg_m3", 100))   # Loose waste density (kg/m³)
        self.initial_fill  = initial_fill                                    # Initial fill range (fraction of capacity)
        self.day_sigma     = float(model.get("day_factor_sigma", 0.2))       # Day-to-day variation of the rates
        self.demand_scale  = float(config.get("demand_scale", 1.0))          # Multiplies the fill rates of all bins (level)

        # Deposit volume: LogNormal with mean deposit_mean (m³) and log std deposit_sigma
        deposit_mean, self.deposit_sigma = model.get("deposit_volume_m3", [0.05, 0.5])
        self.deposit_mu   = np.log(deposit_mean) - self.deposit_sigma ** 2 / 2
        self.deposit_mean = float(deposit_mean)

        # Daily profiles normalized to mean 1 (by name: "daily_profile", "weekend_profile", ...)
        self.profiles = {
            name: np.array(values, dtype=float) / np.mean(values)
            for name, values in model.items() if name.endswith("_profile")
        }
        if "daily_profile" not in self.profiles:
            self.profiles["daily_profile"] = np.ones(24)

        # Profile and demand factor of each day of the week (set_week)
        self.day_profile = [self.profiles["daily_profile"]] * 7
        self.day_demand  = [1.0] * 7

        # -----------------------------
        # Bins parameters
        # -----------------------------
        self.ids = list(bins)                                     # Bins order (same as the observation)
        self.capacity    = {}                                     # Capacity (m³)
        self.linear_rate = {}                                     # Linear model fill rate (m³/s)
        self.deposit_rate = {}                                    # Poisson model mean deposit rate λ̄ (deposits/s)
        self.containers  = {}                                     # Containers per bin (service time)

        for b in self.ids:
            data = bins[b]
            if self.fill_model == "poisson":
                self.containers[b]   = int(data["containers"])
                self.capacity[b]     = self.containers[b] * float(data["container_volume_m3"])
                self.deposit_rate[b] = float(data["deposit_rate_h"]) * self.demand_scale / 3600
            else:
                self.containers[b]   = 1
                self.capacity[b]     = float(data["max_capacity_kg"]) / self.density
                self.linear_rate[b]  = float(data["fill_rate_kg_h"]) * self.demand_scale / self.density / 3600

        # -----------------------------
        # Bins state
        # -----------------------------
        self.volume     = {b: 0.0 for b in self.ids}  # Current waste (m³)
        self.overflow   = {b: 0.0 for b in self.ids}  # Waste that did not fit in the bin (m³)
        self.day_factor = {b: 1.0 for b in self.ids}  # ε_i of the current day
        self.rng        = np.random.default_rng()

    def set_week(self, profiles: list, demand: list):
        """Profile name and demand factor of each day (Monday = 0)."""
        self.day_profile = [self.profiles[name] for name in profiles]
        self.day_demand  = [float(d) for d in demand]
        return

    def reset(self, rng: np.random.Generator):
        """Random initial fill for each bin (start of an episode)."""
        self.rng = rng
        low, high = self.initial_fill

        for b in self.ids:
            self.volume[b]   = rng.uniform(low, high) * self.capacity[b]
            self.overflow[b] = 0.0
        return

    def new_day(self):
        """Day factor ε_i of a new day, with mean 1: LogNormal(-σ²/2, σ)."""
        for b in self.ids:
            if self.fill_model == "poisson" and self.day_sigma > 0:
                self.day_factor[b] = self.rng.lognormal(-self.day_sigma ** 2 / 2, self.day_sigma)
            else:
                self.day_factor[b] = 1.0
        return

    # -----------------------------
    # Dynamics
    # -----------------------------
    @staticmethod
    def hour_and_day(t: float):
        """Hour of the day and day of the week (Monday = 0) of the week time t (s)."""
        return int(t // 3600) % 24, int(t // 86400) % 7

    def expected_rate(self, b: str, t: float):
        """Expected fill rate at the week time t (m³/s)."""
        if self.fill_model == "poisson":
            hour, day = self.hour_and_day(t)
            return (self.deposit_rate[b] * self.day_demand[day] * self.day_profile[day][hour]
                    * self.day_factor[b] * self.deposit_mean)
        return self.linear_rate[b]

    def update(self, dt: float, t: float):
        """Fill the bins during dt seconds (t = week time).
        Returns the overflow in this period (kg)."""
        overflow = 0.0
        hour, day = self.hour_and_day(t)

        for b in self.ids:
            if self.fill_model == "poisson":
                rate = self.deposit_rate[b] * self.day_demand[day] * self.day_profile[day][hour] * self.day_factor[b]
                n = self.rng.poisson(rate * dt)
                added = self.rng.lognormal(self.deposit_mu, self.deposit_sigma, n).sum() if n else 0.0
            else:
                added = self.linear_rate[b] * dt

            self.volume[b] += added

            # Waste above the capacity overflows
            if self.volume[b] > self.capacity[b]:
                extra = self.volume[b] - self.capacity[b]
                self.volume[b]    = self.capacity[b]
                self.overflow[b] += extra
                overflow         += extra * self.density

        return overflow

    def fill_between(self, t_start: float, t_end: float, dt: float = 60.0):
        """Fill the bins from t_start to t_end (week times), e.g. overnight between
        two shifts. Returns the overflow in this period (kg)."""
        overflow = 0.0
        t = t_start
        while t < t_end:
            step = min(dt, t_end - t)
            overflow += self.update(step, t)
            t += step
        return overflow

    def collect(self, bin_id: str, free_capacity: float):
        """Move waste from the bin to the truck. Returns the collected amount (kg)."""
        collected = min(self.volume[bin_id] * self.density, max(free_capacity, 0.0))
        self.volume[bin_id] -= collected / self.density
        return collected

    # -----------------------------
    # Information (sensors)
    # -----------------------------
    def fill_ratio(self):
        """Fill level of each bin (0 to 1), in the order of self.ids."""
        return [self.volume[b] / self.capacity[b] for b in self.ids]

    def mass(self, b: str):
        return self.volume[b] * self.density
