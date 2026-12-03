import traci
import numpy as np
from .__action__ import Action
from .__interpreter_and_set__ import InterpreterAndSet

class EV:
    def __init__(self, vehicles: dict, vehicle_id : str, bins = None, evses = None, landfills = None):
        # -----------------------------
        # Vehicle identification
        # -----------------------------
        self.vehicle_id     = vehicle_id
        self.vehicle_type   = vehicles[self.vehicle_id]["type"]

        # -----------------------------
        # Vehicle state
        # -----------------------------
        self.remaining_bins = 0
        self.arrived        = False # True when SUMO removed the vehicle (end of route)
        self.free           = False # True when stopped and ready for a new action
        self.served         = False # True when the service at the current target was done (or is charging)
        self.stop_place     = None  # Stopping place where the vehicle is stopped ("" = waiting stop, None = moving)

        # -----------------------------
        # Waste state
        # -----------------------------
        self.waste_capacity = float(vehicles[self.vehicle_id]["waste_capacity_kg"]) # Max waste load (kg)
        self.waste_load     = 0.0                                                   # Current waste load (kg)
        self.empty_mass     = None  # Empty truck mass (kg). If set, the SUMO mass follows the load

        # -----------------------------
        # Vehicle controllers
        # -----------------------------
        self.action      = Action(self)
        self.int_and_set = InterpreterAndSet(self)

        # -----------------------------
        # Places
        # -----------------------------
        self.bins = bins or {}
        self.evses = evses or {}
        self.landfills = landfills or {}
        
        # -----------------------------
        # Add the vehicle
        # -----------------------------
        self._add_vehicle(
            vehicles[self.vehicle_id]["destination_id"],
            vehicles[self.vehicle_id]["initial_edge"],
            vehicles[self.vehicle_id]["route_id"])

        # -----------------------------
        # Energy state
        # -----------------------------
        self.energy         = 0.0 # Current battery charge (kWh)
        self.energy_loaded  = 0.0 # Total energy charged over time (kWh)
        self.energy_regen   = 0.0 # Total regenerated energy (kWh)
        self.capacity       = 0.0 # Total battery capacity (kWh)
        self.soc            = 0.0 # State of charge (%)
        self.energy_used    = 0.0 # Total energy consumed (kWh)

        # -----------------------------
        # Location and route
        # -----------------------------
        self.edge           = None # Current edge
        self.dest           = None # Current intermediate destination
        self.final_dest     = None # Final trip destination
        self.target         = None # Place chosen by the last action (bin, evse or landfill id)

        # -----------------------------
        # Motion
        # -----------------------------
        self.speed          = 0.0 # Current speed (m/s)
        self.consumption    = 0.0 # Instantaneous electric consumption (kWh/s)
        self.speedKm        = 0.0 # Current speed (km/h)
        self.acceleration   = 0.0 # current aceleration (m/s²)
        self.max_speed = traci.vehicle.getMaxSpeed(self.vehicle_id)   # Max speed (m/s)
        self.max_accel = traci.vehicle.getAccel(self.vehicle_id)      # Max aceleration (m/s²)
        self.max_decel = traci.vehicle.getDecel(self.vehicle_id)      # Max deceleration (m/s²)

        # -----------------------------
        # Distances
        # -----------------------------
        self.dist_to_dest  = np.inf  # Distance to current destination (m)
        self.dist_to_final = np.inf  # Distance to final destination (m)
        self.total_dist    = np.inf  # Total distance traveled (m)
        self.current_pos   = np.inf  # Vehicle position in lane
        self.dist_to_local = np.inf  # Distance to specific location(m)  
        self.distance_memory = {     # Dictionary to store distances to specific locations
            "bins": {place: np.inf for place in self.bins},
            "evses": {place: np.inf for place in self.evses},
            "landfills": {place: np.inf for place in self.landfills}
        }

        # -----------------------------
        # Initial initialization
        # -----------------------------
        self.all_up()
        pass
    
    # -----------------------------
    # Information update
    # -----------------------------
    def update_energy(self):
        self.energy = round(float(traci.vehicle.getParameter(self.vehicle_id, "device.battery.chargeLevel")) / 1000, 2)
        self.energy_loaded = round(float(traci.vehicle.getParameter(self.vehicle_id, "device.battery.energyCharged")) / 1000, 2)
        self.capacity = round(float(traci.vehicle.getParameter(self.vehicle_id, "device.battery.capacity")) / 1000, 2)
        self.soc = round(100 * self.energy / self.capacity, 2)
        self.energy_used = round(float(traci.vehicle.getParameter(self.vehicle_id, "device.battery.totalEnergyConsumed")) / 1000, 4)

    def update_route(self):
        self.edge = traci.vehicle.getRoadID(self.vehicle_id)
        self.dest = self._get_route_edges()[-1]

    def update_finalroute(self):
        edges = self._get_route_edges()
        self.final_dest = edges[-1]
         
    def _get_route_edges(self):
        # getRoute reads the vehicle's current route (also after changeTarget)
        return traci.vehicle.getRoute(self.vehicle_id)
    
    def update_motion(self):
        self.speed = round(traci.vehicle.getSpeed(self.vehicle_id), 2)
        self.consumption = round(traci.vehicle.getElectricityConsumption(self.vehicle_id) / 1000, 2)
        self.speedKm = round(self.speed * 3.6, 2)
        self.acceleration= round(traci.vehicle.getAcceleration(self.vehicle_id),2)

    def update_distances(self):
        if self.edge == "" or self.edge.startswith(":"):
            return
        
        self.dist_to_dest = round(
            traci.vehicle.getDrivingDistance(
                self.vehicle_id,
                self.dest,
                traci.lane.getLength(f"{self.dest}_0")
            ),
            2
        )

        self.dist_to_final = round(
            traci.vehicle.getDrivingDistance(
                self.vehicle_id,
                self.final_dest,
                traci.lane.getLength(f"{self.final_dest}_0")
            ),
            2
        )

        self.total_dist = round(traci.vehicle.getDistance(self.vehicle_id), 2)

        self.current_pos = traci.vehicle.getLanePosition(self.vehicle_id)

        return

    def update_distance_to_location(self, target_edge: str, target_pos: float = 0.0):
        if self.edge == "" or self.edge.startswith(":"):
                self.dist_to_local = np.inf
                return
        
        dist = traci.simulation.getDistanceRoad(
                self.edge,
                self.current_pos,
                target_edge,
                target_pos,
                isDriving=True
            )
        
        if dist < 0:
                self.dist_to_local = np.inf
        else:
                self.dist_to_local = dist

        return
    
    def distances_to_places(self, places, place_type):

        # If vehicle is inside an intersection, use previous distances
        if self.edge == "" or self.edge.startswith(":"):
            return self.distance_memory[place_type].copy()

        distances = {}

        for place, data in places.items():

            edge_id = traci.lane.getEdgeID(data["lane"])
            pos = data["startPos"]

            dist = traci.simulation.getDistanceRoad(
                self.edge,
                self.current_pos,
                edge_id,
                pos,
                isDriving=True
            )

            distances[place] = np.inf if dist < 0 else round(dist, 2)

        # Update specific distance memory
        self.distance_memory[place_type] = distances.copy()

        return distances

    def distances_to_bins(self):
        self.distance_to_bins = self.distances_to_places(
            self.bins, "bins"
        )
        return self.distance_to_bins


    def distances_to_evses(self):
        self.distance_to_evses = self.distances_to_places(
            self.evses, "evses"
        )
        return self.distance_to_evses


    def distances_to_landfills(self):
        self.distance_to_landfills = self.distances_to_places(
            self.landfills, "landfills"
        )
        return self.distance_to_landfills

    def general_up(self):
        # Vehicle left the simulation: keep the last known values
        if self.arrived:
            return

        self.update_energy()
        self.update_motion()
        self.update_route()
        self.update_finalroute()
        self.update_distances()
        return

    def all_up(self):
        self.update_energy()
        self.update_motion()
        self.update_route()
        self.update_finalroute()
        self.update_distances()
        return

    def update_stop(self):
        """Update where the vehicle is stopped. Returns the place if it just stopped there."""
        place = None

        if traci.vehicle.isStopped(self.vehicle_id):
            stops = traci.vehicle.getStops(self.vehicle_id)
            place = stops[0].stoppingPlaceID if stops else ""

        new_place = place if place != self.stop_place else None
        self.stop_place = place
        return new_place
    
    """Create a route and add the vehicle to the simulation."""
    def _add_vehicle(self,destination_id: str, initial_edge: str, route_id: str ):
        
        route = traci.simulation.findRoute(
            initial_edge,
            destination_id,
            vType=self.vehicle_type
        )

        if not route.edges:
            raise RuntimeError(
                f"No route found from '{initial_edge}' to '{destination_id}'."
            )

        traci.route.add(route_id, route.edges)

        traci.vehicle.add(
                    vehID=self.vehicle_id,
                    routeID=route_id,
                    typeID=self.vehicle_type,
                    depart=traci.simulation.getTime()
        )

    # -----------------------------
    # Waste and battery control
    # -----------------------------
    def load_waste(self, amount: float):
        self.waste_load = min(self.waste_load + amount, self.waste_capacity)
        self.update_mass()
        return

    def unload_waste(self):
        """Empty the truck. Returns the unloaded amount (kg)."""
        unloaded = self.waste_load
        self.waste_load = 0.0
        self.update_mass()
        return unloaded

    def update_mass(self):
        """Vehicle mass = empty mass + waste load (changes the energy consumption)."""
        if self.empty_mass is not None:
            traci.vehicle.setMass(self.vehicle_id, self.empty_mass + self.waste_load)
        return

    def free_capacity(self):
        return self.waste_capacity - self.waste_load

    def set_soc(self, soc: float):
        """Set the battery state of charge (0 to 1)."""
        capacity = float(traci.vehicle.getParameter(self.vehicle_id, "device.battery.capacity"))
        traci.vehicle.setParameter(self.vehicle_id, "device.battery.chargeLevel", str(soc * capacity))
        self.update_energy()
        return

