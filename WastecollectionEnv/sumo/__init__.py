import traci
import random
from sumolib import checkBinary
import subprocess
from WastecollectionEnv.Tools.convert_fleet import convert_fleet
from WastecollectionEnv.Tools.random_vehicles import RandomVeh
from WastecollectionEnv.Tools.additionalxml import AdditionalXML


class Sumo:

    def __init__(self, config, *, additional, bins, evses, landfills):
        
        # "gui": true -> sumo-gui (visual) | false -> sumo (sem interface, mais rápido)
        gui = str(config.get("gui", True)).strip().lower() in ("true", "1", "yes")
        self.sumoBinary = checkBinary('sumo-gui' if gui else 'sumo')
        self.max_time = 0
         
        self.config = config 
        self.additional = AdditionalXML(additional, bins, evses, landfills)

        # Bins and landfills are parking areas with one place: background vehicles
        # must not park there (they would block the truck)
        self.no_parking = set(bins) | set(landfills)

        # Fix random seed for reproducibility
        random.seed(int(self.config["seed"]))
        pass

    def run(self): 
        #Control
        self.uptime()
        self.additional.additional_fileupdate(self.config["additional-files"])

        # Parallel environments: the routes are generated once before (prepare_routes)
        # and the workers only read them (generate_routes = false)
        if self.config.get("generate_routes", True):
            self.prepare_routes()

        self.startSim()

        #Surface
        self.randomveh = RandomVeh(self.config, exclude=self.no_parking)

        return
    
    def uptime(self):
        self.max_time = self.config["Max_time"]
        return self.max_time
    
    def generate_activity_trips(self):
        
        # activitygen is usually located in the same directory as SUMO
        # If 'activitygen' is not in the PATH, use the full path
        activitygen_bin = "activitygen" 

        cmd = [
            activitygen_bin,
            "--net-file", self.config["net-file"],
            "--stat-file",  self.config["stat"], 
            "--output-file", self.config["route-files"],
            #"--random", 
            "--seed", self.config["seed"]
        ]
        
        try:
            print(f"Executing: {' '.join(cmd)}")
            subprocess.run(cmd, check=True)
            print("[OK] Activity-based routes generated successfully!")
        except subprocess.CalledProcessError as e:
            print(f"Error while executing activitygen: {e}")
        except FileNotFoundError:
            print("Error: 'activitygen' executable not found in PATH.")

    def prepare_routes(self):
        """Generate the background traffic routes (activitygen + fleet conversion)."""
        self.generate_activity_trips()
        self.apply_fleet_conversion()
        return

    def apply_fleet_conversion(self):
        """Convert the fleet using the configuration received from the entry point."""
        convert_fleet(self.config)

    #Starts the simulation
    def startSim(self):
        port = self.config.get("traci_port")   # Fixed port per parallel environment (optional)
        if port and not getattr(traci, "isLibsumo", lambda: False)():
            traci.start([self.sumoBinary] + self.sim_args(), port=int(port))
        else:
            traci.start([self.sumoBinary] + self.sim_args())

    # Restarts the simulation from the beginning (new episode), without
    # generating the routes again. seed: new seed for SUMO and the background traffic
    def reload(self, seed=None):
        if seed is not None:
            self.config["seed"] = str(seed)

        # With TraCI (socket), a load with an earlier --begin than the previous load
        # starts at the previous --begin (e.g. Sunday 7:30 -> Monday 5:30 started at
        # 7:30). Loading again with the same options works: check the clock and retry
        begin = float(self.config.get("sim_begin", 0))
        for attempt in range(3):
            traci.load(self.sim_args())
            if abs(traci.simulation.getTime() - begin) < 1e-6:
                break
        else:
            raise RuntimeError(
                f"SUMO started at {traci.simulation.getTime()} s instead of --begin {begin} s."
            )

        #Surface
        self.randomveh = RandomVeh(self.config, exclude=self.no_parking)
        return

    # SUMO command line options
    def sim_args(self):
        args = [
                '--net-file', self.config["net-file"],
                '--route-files', self.config["route-mista"],
                '--additional-files', self.config["additional-files"],
                '--step-length', self.config["step"], 
                '--delay', self.config["delay"],
                '--gui-settings-file', self.config["gui-settings-file"],
                '--seed', self.config["seed"],
                '--time-to-teleport', self.config["time-to-teleport"],
                '--no-step-log', 'true',
                '--begin', str(self.config.get("sim_begin", 0)),   # Simulation start (s of the day)
                '--scale', str(self.config.get("traffic_scale", 1.0)),   # Traffic of the day (e.g. weekend)
                '--start',
                '--quit-on-end'
            ]

        # SUMO warnings (e.g. background vehicles teleported out of jams)
        if not self.config.get("sumo_warnings", False):
            args += ['--no-warnings', 'true']

        # Output files (off when training: faster and no files per worker)
        if self.config.get("sim_outputs", True):
            args += [
                '--statistic-output', self.config["statistic-output"],
                '--duration-log.statistics', 'true',
                '--tripinfo-output', self.config["tripinfo-output"],
            ]
        return args

    # Run the simulation until time t (warm-up: fills the streets with traffic)
    def run_until(self, t: float):
        while traci.simulation.getTime() < t:
            traci.simulationStep()
        return
    
    # Advance the simulation
    def step(self):
        traci.simulationStep()
        return
    

