import math
from pathlib import Path

import numpy as np
import pandas as pd
from CoolProp.CoolProp import PropsSI

from functions import mSPI, get_pressuredrop, lookup_property

HERE = Path(__file__).resolve().parent  # folder holding the .xlsx files


def load_table(name):
    df = pd.read_excel(HERE / name).apply(pd.to_numeric, errors="coerce")
    return df.dropna(how="all").to_numpy(dtype=float)


class Simulation:
    pa2psi = 6894.76  # Pa per psi

    def __init__(self, cfg):
        self.cfg = cfg
        self.N = int(cfg.general.final_t / cfg.general.dt) + 1

        self.t = np.zeros(self.N)

        # N2O tank
        self.N2O_tank_pressure = np.zeros(self.N)
        self.N2O_tank_density = np.zeros(self.N)
        self.N2O_tank_density_V = np.zeros(self.N)
        self.N2O_mass = np.zeros(self.N)
        self.N2O_int_energy = np.zeros(self.N)
        self.N2O_tank_temp = np.zeros(self.N)
        self.N2O_vapor_volume = np.zeros(self.N)
        self.N2O_liquid_volume = np.zeros(self.N)
        self.N2O_COM = np.zeros(self.N)

        # Tank COM
        self.pistonPosition = np.zeros(self.N)
        self.tankCOM = np.zeros(self.N)

        # N2O injector
        self.N2O_inj_P = np.zeros(self.N)
        self.N2O_inj_dP = np.zeros(self.N)
        self.N2O_mdot = np.zeros(self.N)
        self.mdot_SPI = np.zeros(self.N)
        self.mdot_SPC = np.zeros(self.N)
        self.mdot_HEM = np.zeros(self.N)
        self.N2O_ldot = np.zeros(self.N)

        # Ethanol tank
        self.ethanol_mass = np.zeros(self.N)
        self.n2_ullage_pressure = np.zeros(self.N)
        self.ethanol_tank_volume = np.zeros(self.N)
        self.ethanol_COM = np.zeros(self.N)
        self.N2O_inj_stiffness = np.zeros(self.N)

        # Ethanol injector
        self.ethanol_inj_P = np.zeros(self.N)
        self.ethanol_mdot = np.zeros(self.N)
        self.ethanol_ldot = np.zeros(self.N)
        self.ethanol_inj_dP = np.zeros(self.N)

        # Feed lines
        self.raw_N2O_line_dP = np.zeros(self.N)
        self.N2O_line_dP = np.zeros(self.N)
        self.N2O_line_v = np.zeros(self.N)
        self.ethanol_line_dP = np.zeros(self.N)

        # Thrust chamber
        self.mdot_total = np.zeros(self.N)
        self.chamber_pressure = np.zeros(self.N)
        self.chamber_temp = np.zeros(self.N)
        self.of_ratio = np.zeros(self.N)
        self.thrust = np.zeros(self.N)
        self.thrust_C = np.zeros(self.N)
        self.total_mass = np.zeros(self.N)
        self.TWR = np.zeros(self.N)
        self.impulse = np.zeros(self.N)
        self.ISP = np.zeros(self.N)
        self.vFracstorage = np.zeros(self.N)
        self.manifolddelta = np.zeros(self.N)

        # Text values
        self.phase = np.full(self.N, "", dtype=object)
        self.choke_condition = np.full(self.N, "", dtype=object)

        self.liq_props = load_table("liquid_properties.xlsx")
        self.vap_props = load_table("vapor_properties.xlsx")
        self.props_matrix = self.liq_props

        # Values the loop updates as it goes
        self.den_tran = 0
        self.phase_change_i = 0
        self.Q = 0

        # Initial conditions (index 0)
        self._init_tanks()
        self._init_flow()

    def _init_tanks(self):
        tank = self.cfg.tank
        prop = self.cfg.propellant
        temp_K = (self.cfg.general.temp_F - 32) * 5 / 9 + 273.15

        # N2O tank
        P = lookup_property(temp_K, 1, 2, matrix=self.liq_props) * 1e6  # Pa
        self.N2O_tank_pressure[0] = P
        self.startPSI = P / self.pa2psi
        self.N2O_tank_density[0] = PropsSI("D", "P", P, "Q", 0, "NitrousOxide")
        self.N2O_tank_density_V[0] = PropsSI("D", "P", P, "Q", 1, "NitrousOxide")
        self.N2O_mass[0] = prop.N2O_mass
        self.N2O_vapor_volume[0] = tank.N2O_vapor_fraction * tank.N2O_volume
        self.N2O_liquid_volume[0] = (1 - tank.N2O_vapor_fraction) * tank.N2O_volume
        self.phase[0] = "liquid"

        # Concentric tank areas
        R_inner_ID = tank.R_inner_OD - tank.t_inner_wall
        self.A_ethanol = math.pi * R_inner_ID**2
        self.A_N2O = math.pi * (tank.R_outer_ID**2 - tank.R_inner_OD**2)

        # Ethanol tank
        self.ethanol_mass[0] = prop.ethanol_mass
        self.ethanol_tank_volume[0] = tank.ethanol_volume
        self.n2_ullage_pressure[0] = P - tank.ullage_offset
        self.pistonPosition[0] = tank.piston_position

        # Centers of mass
        vapor_mass = self.N2O_vapor_volume[0] * self.N2O_tank_density_V[0]
        liquid_mass = self.N2O_liquid_volume[0] * self.N2O_tank_density[0]
        liquid_height = self.N2O_liquid_volume[0] / self.A_N2O
        vapor_height = self.N2O_vapor_volume[0] / self.A_N2O
        n2o_mass = vapor_mass + liquid_mass

        self.N2O_COM[0] = (
            vapor_mass * (liquid_height + vapor_height / 2)
            + liquid_mass * liquid_height / 2
        ) / n2o_mass

        self.ethanol_COM[0] = (
            tank.piston_position
            - tank.piston_thickness / 2
            - (tank.ethanol_volume / self.A_ethanol) / 2
        )

        ethanol_liquid_mass = tank.ethanol_volume * prop.ethanol_density
        self.tankCOM[0] = (
            self.N2O_COM[0] * n2o_mass
            + tank.piston_position * tank.piston_mass
            + self.ethanol_COM[0] * ethanol_liquid_mass
        ) / (n2o_mass + tank.piston_mass + ethanol_liquid_mass)

    def _init_flow(self):
        eng = self.cfg.engine
        flow = self.cfg.flow
        prop = self.cfg.propellant
        lines = self.cfg.lines

        self.N2O_CdA = flow.N2O_Cd * eng.N2O_inj_a
        self.N2O_CdA_HEM = flow.N2O_Cd_HEM * eng.N2O_inj_a
        self.e_CdA = flow.e_Cd * eng.e_inj_a
        self.chamber_pressure[0] = eng.P_chamber_0

        # N2O injector
        self.N2O_inj_P[0] = self.N2O_tank_pressure[0]
        self.N2O_mdot[0] = mSPI(
            self.N2O_CdA, self.N2O_inj_P[0], eng.P_chamber_0, "liquid", "nitrous"
        ) * flow.initial_mdot_factor
        self.N2O_ldot[0] = self.N2O_mdot[0] / self.N2O_tank_density[0] * 1000
        self.N2O_inj_stiffness[0] = flow.N2O_inj_stiffness  # not used by the loop
        self.N2O_inj_dP[0] = self.N2O_inj_P[0] * flow.N2O_inj_stiffness

        # Ethanol injector
        self.ethanol_inj_P[0] = self.n2_ullage_pressure[0]
        self.ethanol_inj_dP[0] = self.ethanol_inj_P[0]
        self.ethanol_mdot[0] = mSPI(
            self.e_CdA, self.ethanol_inj_P[0], eng.P_chamber_0, "liquid", "ethanol",
            rho_ethanol=prop.ethanol_density,
        )
        self.ethanol_ldot[0] = self.ethanol_mdot[0] / prop.ethanol_density * 1000

        # N2O feed line
        viscosity = lookup_property(
            self.N2O_tank_pressure[0] / 1e6, 2, 12, matrix=self.liq_props
        )
        line_dP, line_v = get_pressuredrop(
            self.N2O_mdot[0], self.N2O_tank_density[0], viscosity / 1e6,
            lines.N2O_K, lines.N2O_length, lines.N2O_id,
            epsilon=lines.roughness_mm,
        )
        self.raw_N2O_line_dP[0] = line_dP
        self.N2O_line_dP[0] = line_dP
        self.N2O_line_v[0] = line_v

        # Thrust chamber
        self.mdot_total[0] = self.N2O_mdot[0] + self.ethanol_mdot[0]
        self.of_ratio[0] = self.N2O_mdot[0] / self.ethanol_mdot[0]
        self.total_mass[0] = (
            self.cfg.engine.dry_mass + self.N2O_mass[0] + self.ethanol_mass[0]
        )
