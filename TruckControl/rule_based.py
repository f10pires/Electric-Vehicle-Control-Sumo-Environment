import numpy as np

class RuleBased:
    """Heuristic policy (baseline). Uses only the observation vector, like an agent.

    Priority:
        1. Battery: SOC below soc_low -> nearest charger, stays until soc_high
        2. Truck full: load above load_full -> nearest landfill
        3. Collection: fullest bin with fill level above min_fill
        4. Nothing to do: unload if carrying waste, else wait where it is
    On the way to a destination it keeps the destination (no switch), except
    when the battery gets low.
    """
    def __init__(self, action_decoder: list, bins: dict, evses: dict, landfills: dict,
                 soc_low=0.30, soc_high=0.80, load_full=0.90, min_fill=0.30):
        # -----------------------------
        # Places
        # -----------------------------
        self.action_decoder = action_decoder
        self.n_places       = len(action_decoder)
        self.CONTINUE       = self.n_places   # Last action of the environment
        self.bins           = [p for p in action_decoder if p in bins]
        self.evses          = [p for p in action_decoder if p in evses]
        self.landfills      = [p for p in action_decoder if p in landfills]

        # -----------------------------
        # Rule thresholds (fractions)
        # -----------------------------
        self.soc_low   = soc_low     # Go charge below this SOC
        self.soc_high  = soc_high    # Leave the charger above this SOC
        self.load_full = load_full   # Go to the landfill above this load
        self.min_fill  = min_fill    # Only collect bins above this fill level

    # -----------------------------
    # Observation decoding
    # -----------------------------
    def decode(self, obs):
        n, nb = self.n_places, len(self.bins)
        target_vec = obs[4:4 + n]       # obs: time, soc, load, free, target, distances, fill, ...
        fill_start = 4 + 2 * n

        state = {
            "soc":    obs[1],
            "load":   obs[2],
            "free":   obs[3] > 0.5,
            "target": self.action_decoder[int(np.argmax(target_vec))] if target_vec.max() > 0.5 else None,
            "dist":   dict(zip(self.action_decoder, obs[4 + n:4 + 2 * n])),
            "fill":   dict(zip(self.bins, obs[fill_start:fill_start + nb])),
        }
        return state

    def nearest(self, places, dist):
        return min(places, key=lambda p: dist[p])

    # -----------------------------
    # Decision
    # -----------------------------
    def get_action(self, obs):
        s = self.decode(obs)
        destination = self.choose(s)

        # CONTINUE: keep going / keep waiting or charging. A destination is always
        # a new request, also the current one (e.g. collect the same bin again)
        if destination == "CONTINUE":
            return self.CONTINUE
        return self.action_decoder.index(destination)

    def choose(self, s):
        """A destination or "CONTINUE"."""
        target, dist, fill = s["target"], s["dist"], s["fill"]

        # 1. Battery: keep charging until soc_high, go charge below soc_low
        if target in self.evses and s["soc"] < self.soc_high:
            return "CONTINUE"
        if s["soc"] < self.soc_low:
            return self.nearest(self.evses, dist)

        # On the way: keep the destination (avoids switch penalties)
        if target is not None and not s["free"]:
            return "CONTINUE"

        # 2. Truck full
        if s["load"] >= self.load_full:
            return self.nearest(self.landfills, dist)

        # 3. Fullest bin worth collecting (ties: nearest). If it is the current
        #    target (the truck is waiting after it and it filled again), collect again
        candidates = [b for b in self.bins if fill[b] >= self.min_fill]
        if candidates:
            return max(candidates, key=lambda b: (fill[b], -dist[b]))

        # 4. Nothing to collect: unload what it has, else wait
        if s["load"] > 0:
            return self.nearest(self.landfills, dist)

        return "CONTINUE" if target is not None else max(self.bins, key=lambda b: fill[b])
