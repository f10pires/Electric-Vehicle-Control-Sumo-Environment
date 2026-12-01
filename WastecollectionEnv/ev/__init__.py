import traci
import numpy as np
from .__action__ import Action
from .__interpreter_and_set__ import InterpreterAndSet

class EV:
    def __init__(self, vehicles: dict, vehicle_id : str, bins = dict, evses = dict, landfills = dict):
        # -----------------------------
        # Vehicle identification
        # -----------------------------
        self.vehicle_id     = vehicle_id
        self.vehicle_type   = vehicles[self.vehicle_id]["type"]

        # -----------------------------
        # Vehicle state
        # -----------------------------
        self.remaining_bins = 0

        # -----------------------------
        # Vehicle controllers
        # -----------------------------
        self.action      = Action(self)
        self.int_and_set = InterpreterAndSet(self)

        # -----------------------------
        # Places
        # -----------------------------
        self.bins = bins
        self.evses = evses
        self.landfills = landfills
        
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

        # -----------------------------
        # Location and route
        # -----------------------------
        self.edge           = None # Current edge
        self.dest           = None # Current intermediate destination
        self.final_dest     = None # Final trip destination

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
            "bins": {},
            "evses": {},
            "landfills": {}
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

    def update_route(self):
        self.edge = traci.vehicle.getRoadID(self.vehicle_id)
        self.dest = self._get_route_edges()[-1]

    def update_finalroute(self):
        edges = self._get_route_edges()
        self.final_dest = edges[-1]
         
    def _get_route_edges(self):
        route_id = traci.vehicle.getRouteID(self.vehicle_id)
        return traci.route.getEdges(route_id)
    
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
        self.update_energy()
        self.update_motion()
        self.update_route()
        self.update_distances()
        self.update_capacity() 
        return
    
    def all_up(self): 
        self.update_energy()
        self.update_motion()
        self.update_route()
        self.update_finalroute()
        self.update_distances()
        self.update_capacity() 
        return
    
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

    def update_capacity(self):
        self.current_capacity = 50
        return 

