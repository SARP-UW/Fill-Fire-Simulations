from dataclasses import dataclass, field

@dataclass
class General:
    temp_F: float = 52.5
    g: float = 9.81               # m/s^2
    P_ambient: float = 101325.0   # Pa
    final_t: float = 9.0          # s
    dt: float = 0.01              # s

@dataclass
class Engine:
    A_e: float = 0.006077645841   # m^2
    A_t: float = 0.001228232392   # m^2
    N2O_inj_a: float = 0.000113901
    e_inj_a: float = 0.000018683
    dry_mass: float = 31.0        # kg
    P_chamber_0: float = 1e5      # Pa

@dataclass
class Tank:
    N2O_volume: float = 0.005913230789      # m^3
    ethanol_volume: float = 0.002069564179  # m^3
    N2O_vapor_fraction: float = 0.1         # initial ullage
    R_outer_ID: float = 0.073025            # m
    R_inner_OD: float = 0.0381
    t_inner_wall: float = 0.00127
    piston_position: float = 0.516382
    piston_thickness: float = 0.0762
    piston_mass: float = 0.4535925          # kg
    ullage_offset: float = 220632.233       # Pa, initial only
    piston_friction: float = 0.0            # Pa

@dataclass
class Propellant:
    N2O_mass: float = 4.967113863       # kg
    ethanol_mass: float = 1.632886137   # kg
    ethanol_conc: float = 0.9           # label only, doesn't affect the sim
    ethanol_density: float = 789.45     # kg/m^3
    ethanol_viscosity: float = 0.00104  # Pa-s

@dataclass
class Lines:
    N2O_length: float = 0.2032        # m
    N2O_id: float = 0.015875
    N2O_K: float = 0.3562911503 + 0.3487562189 + 0.5 + 1
    ethanol_length: float = 0.2032
    ethanol_id: float = 0.0127
    ethanol_K: float = 0.9943489899 + 0.4278688525 + 0.5 + 1
    roughness_mm: float = 0.015

@dataclass
class FlowModel:
    N2O_Cd: float = 0.7
    N2O_Cd_HEM: float = 0.7
    e_Cd: float = 0.9
    void_fraction: float = 1.0
    c_star_factor: float = 0.9
    thrust_coeff_factor: float = 0.95
    N2O_inj_stiffness: float = 0.37
    initial_mdot_factor: float = 0.1
    liquid_pressure_floor: float = 0.7
    vapor_decay_rate: float = 0.8
    min_mdot: float = 0.02      # kg/s, stops sim
    min_of_ratio: float = 0.12  # stops sim

@dataclass
class Config:
    general: General = field(default_factory=General)
    engine: Engine = field(default_factory=Engine)
    tank: Tank = field(default_factory=Tank)
    propellant: Propellant = field(default_factory=Propellant)
    lines: Lines = field(default_factory=Lines)
    flow: FlowModel = field(default_factory=FlowModel)