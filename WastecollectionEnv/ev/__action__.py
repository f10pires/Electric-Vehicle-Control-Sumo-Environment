import traci
import itertools

class Action:
    def __init__(self, ev):
        self.ev = ev
        self.stop_duration = 43200
        self.charging_stop_flag = 1
        self.hold_duration = 1e7       # Wait for the next action (s, float: TraCI warns on large ints)
        self.hold_stop_flag = 1        # Parking: leaves the lane free
        self.verbose = False           # Print the action messages (slow when training)

        self.action_dict = {
        0:  "Continue Travel",  # 00000
        1:  "New Route",        # 00001
        2:  "Return to Dest",   # 00010
        3:  "Stop",             # 00011
        4:  "Back normal speed",# 00100
        5:  "Bin collection",   # 00101
        6:  "Recharge",         # 00110
        7:  "Parking",          # 00111
        8:  "Skip stop",        # 01000
        }


    def _print(self, *args):
        if self.verbose:
            print(*args)

    # -----------------------------
    # Route control
    # -----------------------------
    def continue_travel(self):
        return


    def find_optimal_bincollection(self,destination_id: str, bins_edges: list):
        combinations = list(itertools.permutations(bins_edges))

        routes = []

        for route in combinations : 
            routes.append(list(route))

        for i in range(len(routes)):
            routes[i] = [self.ev.edge] + routes[i] + [destination_id]

        travel_times = {}
        distances = {}
        dic_routes = {}
        
        for p_route in routes :
            travel_times[tuple(p_route)] = 0
            distances[tuple(p_route)] = 0
            dic_routes[tuple(p_route)] = []
            
            for i in range(len(p_route)):
                if i == len(p_route) - 1:
                    break
                route = traci.simulation.findRoute(p_route[i], p_route[i + 1], vType=self.ev.vehicle_type)

                if not route.edges:
                    raise RuntimeError(
                        f"No route found from '{p_route[i]}' to '{p_route[i + 1]}'."
                    )

                travel_times[tuple(p_route)] += route.travelTime
                distances[tuple(p_route)] += route.length
                dic_routes[tuple(p_route)].append(list(route.edges))

        # Find the route with the minimum travel time
        min_travel_time_route = min(travel_times, key=travel_times.get)

        # Get the corresponding route edges
        
        route_edges = []

        for route in dic_routes[min_travel_time_route]:
            for edge in route:
                if not route_edges or route_edges[-1] != edge:
                    route_edges.append(edge)


        # Route metrics
        self._print("\n========== New Route ==========")
        self._print(f"Vehicle ID     : {self.ev.vehicle_id}")
        self._print(f"Simulation Time: {traci.simulation.getTime():.1f} s")
        self._print(f"Origin Edge    : {self.ev.edge}")
        self._print(f"Destination    : {destination_id}")
        self._print(f"Edges          : {route_edges}")
        self._print(f"Number of Edges: {len(route_edges)}")
        self._print(f"Length         : {distances[min_travel_time_route]:.2f} m")
        self._print(f"Travel Time    : {travel_times[min_travel_time_route]:.2f} s")
        self._print(f"Cost           : {0:.2f}")  # Placeholder for cost calculation
        self._print("===============================\n")

        traci.vehicle.setRoute(self.ev.vehicle_id, route_edges)

    def new_route(self, destination_id: str):
            """Recalculate and assign a new route to the vehicle."""
            route = traci.simulation.findRoute(self.ev.edge, destination_id, vType=self.ev.vehicle_type)

            if not route.edges:
                raise RuntimeError(
                    f"No route found from '{self.ev.edge}' to '{destination_id}'."
                )

            if self.ev.vehicle_id not in traci.vehicle.getIDList():
                raise RuntimeError(
                    f"Vehicle '{self.ev.vehicle_id}' is not in the simulation."
                )
        
            # Route metrics
            self._print("\n========== New Route ==========")
            self._print(f"Vehicle ID     : {self.ev.vehicle_id}")
            self._print(f"Simulation Time: {traci.simulation.getTime():.1f} s")
            self._print(f"Origin Edge    : {self.ev.edge}")
            self._print(f"Destination    : {destination_id}")
            self._print(f"Edges          : {route.edges}")
            self._print(f"Number of Edges: {len(route.edges)}")
            self._print(f"Length         : {route.length:.2f} m")
            self._print(f"Travel Time    : {route.travelTime:.2f} s")
            self._print(f"Cost           : {route.cost:.2f}")
            self._print("===============================\n")

            traci.vehicle.setRoute(self.ev.vehicle_id, route.edges)

    def set_target(self, destination_id: str):
        """Change the vehicle destination and let SUMO recalculate the route."""
        self._print("\n========= Change Target =========")
        self._print(f"Simulation Time : {traci.simulation.getTime():.1f} s")
        self._print(f"Vehicle ID      : {self.ev.vehicle_id}")
        self._print(f"Old destination : {self.ev.dest}")
        self._print(f"New Target      : {destination_id}")

        traci.vehicle.changeTarget(self.ev.vehicle_id, destination_id)

        self._print("=================================\n")

    # -----------------------------
    # Vehicle dynamic control
    # -----------------------------
    def slow_down(self):
        if self.ev.dist_to_dest <= 0:
            return

        # acceleration
        a = (-self.ev.speed ** 2) / (2 * self.ev.dist_to_dest)

        a = max(-self.ev.max_decel, a)

        if abs(a) < 1e-6:
            return

        traci.vehicle.setAcceleration(self.ev.vehicle_id, a, self.ev.step_length)

    def stop_car(self):
        traci.vehicle.setSpeed(self.ev.vehicle_id, 0)

    def resume_speed_control(self):
        traci.vehicle.setSpeed(self.ev.vehicle_id, -1)

    # -----------------------------
    # State control and logistics
    # -----------------------------
    def recharge_substation(self, station_edge: str, station_id: str, change_target: bool = True):
        """Route the vehicle to a charging station and schedule a charging stop."""
        self._print("\n====== Charging Request ======")
        self._print(f"Vehicle ID      : {self.ev.vehicle_id}")
        self._print(f"Station ID      : {station_id}")
        self._print(f"Station Edge    : {station_edge}")
        self._print(f"Simulation Time : {traci.simulation.getTime():.1f} s")
        self._print("==============================")

        if change_target:
            traci.vehicle.changeTarget(self.ev.vehicle_id, station_edge)
        traci.vehicle.setChargingStationStop(
            self.ev.vehicle_id,
            station_id,
            duration=self.stop_duration,
            flags=self.charging_stop_flag
        )

    def stop_parking(self, parking_edge: str, parking_id: str):
        
        self._print("\n======= Parking Request =======")
        self._print(f"Vehicle ID      : {self.ev.vehicle_id}")
        self._print(f"Parking ID      : {parking_id}")
        self._print(f"Parking Edge    : {parking_edge}")
        self._print(f"Simulation Time : {traci.simulation.getTime():.1f} s")
        self._print("===============================")
        
        traci.vehicle.changeTarget(self.ev.vehicle_id, parking_edge)
        traci.vehicle.setParkingAreaStop(
            self.ev.vehicle_id,
            parking_id,
            duration=self.stop_duration
        )
    
    def waste_collection(self, bin_edge: str, bin_id: str, duration: float = 90.0, change_target: bool = True):

        self._print("\n======= Collection Request =======")
        self._print(f"Vehicle ID      : {self.ev.vehicle_id}")
        self._print(f"Bin ID      : {bin_id}")
        self._print(f"Bin Edge    : {bin_edge}")
        self._print(f"Simulation Time : {traci.simulation.getTime():.1f} s")
        self._print("===============================")

        if change_target:
            traci.vehicle.changeTarget(self.ev.vehicle_id, bin_edge)
        traci.vehicle.setParkingAreaStop(
            self.ev.vehicle_id,
            bin_id,
            duration=float(duration)
        )

        collection_flag = True
        
        return collection_flag

    def go_to_landfill(self, landfill_edge: str, landfill_id: str, duration: float = None, change_target: bool = True):

        """Route the vehicle to the landfill (stop = unloading time)."""
        duration = self.stop_duration if duration is None else duration
        self._print("\n======= Landfill Request =======")
        self._print(f"Vehicle ID      : {self.ev.vehicle_id}")
        self._print(f"Landfill ID      : {landfill_id}")
        self._print(f"Landfill Edge    : {landfill_edge}")
        self._print(f"Simulation Time : {traci.simulation.getTime():.1f} s")
        self._print("===============================")

        if change_target:
            traci.vehicle.changeTarget(self.ev.vehicle_id, landfill_edge)
        traci.vehicle.setParkingAreaStop(
            self.ev.vehicle_id,
            landfill_id,
            duration=float(duration)
        )

    def route_end(self):
        """Last edge of the current route."""
        return traci.vehicle.getRoute(self.ev.vehicle_id)[-1]

    def loop_route(self, target_edge: str):
        """Route that leaves the current edge and comes back to target_edge.
        Used when the place is on the current edge but already behind the vehicle
        (SUMO refuses a stop that is not downstream the route)."""
        current = traci.vehicle.getRoadID(self.ev.vehicle_id)
        if current == "" or current.startswith(":"):
            raise traci.TraCIException(f"Vehicle '{self.ev.vehicle_id}' is not on a normal edge.")

        # Shortest way back to target_edge through each edge reachable from the current one
        best = None
        for lane_index in range(traci.edge.getLaneNumber(current)):
            for link in traci.lane.getLinks(f"{current}_{lane_index}"):
                next_edge = traci.lane.getEdgeID(link[0])
                route = traci.simulation.findRoute(next_edge, target_edge, vType=self.ev.vehicle_type)
                if route.edges and (best is None or route.travelTime < best.travelTime):
                    best = route

        if best is None:
            raise traci.TraCIException(f"No loop route from '{current}' back to '{target_edge}'.")

        traci.vehicle.setRoute(self.ev.vehicle_id, [current] + list(best.edges))
        self._print(f"Loop route to {target_edge}: {len(best.edges) + 1} edges")

    def hold_at_end(self, lane_id: str, pos: float = None):
        """Park on the lane (default: at its end) and wait there for the next action,
        so SUMO does not remove the vehicle at the end of the route.
        pos just after the place makes SUMO put the wait after the place stop,
        also when the route passes twice on the same edge (loop route)."""
        edge_id = traci.lane.getEdgeID(lane_id)
        lane_index = int(lane_id.rsplit("_", 1)[1])
        lane_length = traci.lane.getLength(lane_id)
        pos = lane_length if pos is None else min(pos, lane_length)

        # A stop at the same lane and position as an existing one only modifies it
        # in SUMO (e.g. the wait where the vehicle is stopped now): shift the new one
        for stop in traci.vehicle.getStops(self.ev.vehicle_id):
            if stop.lane == lane_id and abs(stop.endPos - pos) < 1.0:
                pos = pos + 2.0 if pos + 2.0 <= lane_length else pos - 2.0

        traci.vehicle.setStop(
            self.ev.vehicle_id,
            edge_id,
            pos=pos,
            laneIndex=lane_index,
            duration=self.hold_duration,
            flags=self.hold_stop_flag
        )

    def is_busy(self, service_places: dict):
        """True while the vehicle is stopped at a service place (e.g. collecting a bin)."""
        if not traci.vehicle.isStopped(self.ev.vehicle_id):
            return False

        stops = traci.vehicle.getStops(self.ev.vehicle_id)
        return bool(stops) and stops[0].stoppingPlaceID in service_places

    def is_free(self, service_places: dict):
        """True when the vehicle is stopped and ready for a new action
        (waiting, charging or at the landfill), i.e. not collecting."""
        if not traci.vehicle.isStopped(self.ev.vehicle_id):
            return False

        return not self.is_busy(service_places)

    def clear_stops(self):
        """Remove pending stops (keeps the stop the vehicle is currently at)."""
        stops = traci.vehicle.getStops(self.ev.vehicle_id)
        first = 1 if traci.vehicle.isStopped(self.ev.vehicle_id) else 0

        # Remove from last to first so the indexes stay valid
        for i in reversed(range(first, len(stops))):
            traci.vehicle.replaceStop(self.ev.vehicle_id, i, "")

    def skip_stop(self):
        """Resume the vehicle after a scheduled stop."""
        traci.vehicle.resume(self.ev.vehicle_id)


