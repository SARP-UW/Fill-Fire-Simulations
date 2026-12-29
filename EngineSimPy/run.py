import math
from pathlib import Path

import numpy as np
from CoolProp.CoolProp import PropsSI

from functions import (
    mSPI,
    m_SPC,
    m_HEMc,
    get_pressuredrop,
    lookup_property,
    TransientThrustCurveAnalysis,
)

CALIBRATION = str(Path(__file__).resolve().parent / "f_e90_sar_543.mat")


def run(sim):
    """Step the simulation forward, fill sim's arrays and return sim."""
    cfg = sim.cfg
    general, engine, tank = cfg.general, cfg.engine, cfg.tank
    prop, lines, flow = cfg.propellant, cfg.lines, cfg.flow
    dt = general.dt

    # Values that change during the loop
    den_tran = sim.den_tran
    Q = sim.Q
    props_matrix = sim.props_matrix

    for i in range(1, sim.N - 1):
        # Update time
        sim.t[i] = sim.t[i - 1] + dt

        # Update phase and record when phase change occurs
        sim.phase[i] = "vapor" if sim.N2O_liquid_volume[i - 1] == 0 else "liquid"
        phase_changed = sim.phase[i] == "vapor" and sim.phase[i - 1] == "liquid"

        if phase_changed:
            sim.phase_change_i = i + 1
            Q = 1
            props_matrix = sim.vap_props

        # N2O mass flow (FML model)
        sim.mdot_SPI[i] = mSPI(
            sim.N2O_CdA, sim.N2O_inj_P[i - 1], sim.chamber_pressure[i - 1],
            sim.phase[i], "nitrous",
        )
        sim.mdot_SPC[i] = m_SPC(
            flow.N2O_Cd, engine.N2O_inj_a, sim.N2O_inj_P[i - 1],
            sim.N2O_tank_pressure[i - 1], sim.chamber_pressure[i - 1], sim.phase[i],
        )
        sim.mdot_HEM[i] = m_HEMc(
            sim.N2O_inj_P[i - 1], sim.chamber_pressure[i - 1],
            sim.N2O_CdA_HEM, sim.phase[i],
        )

        vf = flow.void_fraction
        sim.vFracstorage[i] = vf
        if sim.phase[i] == "liquid":
            sim.N2O_mdot[i] = (1 - vf) * sim.mdot_SPC[i] + vf * sim.mdot_HEM[i]
        else:
            sim.N2O_mdot[i] = vf * sim.mdot_SPC[i] + (1 - vf) * sim.mdot_HEM[i]

        if sim.N2O_mdot[i] <= 0 or np.isnan(sim.N2O_mdot[i]):
            break

        # Ethanol mass flow
        sim.ethanol_mdot[i] = mSPI(
            sim.e_CdA, sim.ethanol_inj_P[i - 1], sim.chamber_pressure[i - 1],
            "liquid", "ethanol",
            rho_ethanol=prop.ethanol_density,
        )
        sim.ethanol_ldot[i] = sim.ethanol_mdot[i] / prop.ethanol_density * 1000
        sim.ethanol_inj_dP[i] = sim.ethanol_inj_P[i - 1] - sim.chamber_pressure[i - 1]

        # N2O mass and tank pressure
        sim.N2O_mass[i] = sim.N2O_mass[i - 1] - dt * sim.N2O_mdot[i]
        if sim.N2O_mass[i] < 0:
            sim.N2O_mass[i] = 0
            break

        if sim.phase[i] == "vapor":
            sim.N2O_tank_pressure[i] = (
                sim.N2O_tank_pressure[i - 1] / math.exp(flow.vapor_decay_rate * dt)
            )
        else:
            floor = flow.liquid_pressure_floor
            sim.N2O_tank_pressure[i] = sim.N2O_tank_pressure[0] * (
                (sim.N2O_mass[i] / sim.N2O_mass[0]) * (1 - floor) + floor
            )

        # Tank densities
        P_tank = sim.N2O_tank_pressure[i]
        if sim.phase[i] == "liquid":
            sim.N2O_tank_density[i] = PropsSI("D", "P", P_tank, "Q", 0, "NitrousOxide")
            sim.N2O_tank_density_V[i] = PropsSI("D", "P", P_tank, "Q", 1, "NitrousOxide")

        # Smooth out the density drop when N2O changes phase
        if phase_changed:
            den_tran = 2
        if den_tran != 0:
            rho_v = PropsSI("D", "P", P_tank, "Q", 1, "NitrousOxide")
            sim.N2O_tank_density[i] = rho_v * den_tran
            sim.N2O_tank_density_V[i] = rho_v
            den_tran -= 1
        elif sim.phase[i] == "vapor":
            rho_v = PropsSI("D", "P", P_tank, "Q", 1, "NitrousOxide")
            sim.N2O_tank_density[i] = rho_v
            sim.N2O_tank_density_V[i] = rho_v

        sim.N2O_ldot[i] = sim.N2O_mdot[i] / sim.N2O_tank_density[i] * 1000

        # N2O vapor and liquid volumes
        ox_rate = sim.N2O_mdot[i] / sim.N2O_tank_density[i]
        fuel_rate = sim.ethanol_mdot[i] / prop.ethanol_density

        if sim.phase[i] == "liquid":
            ratio = sim.N2O_tank_density_V[i] / sim.N2O_tank_density[i]
            sim.N2O_liquid_volume[i] = sim.N2O_liquid_volume[i - 1] - (
                ox_rate + ratio * sim.ethanol_mdot[i] / prop.ethanol_density
            ) * dt
            sim.N2O_vapor_volume[i] = sim.N2O_vapor_volume[i - 1] + (
                1 + ratio
            ) * (ox_rate + fuel_rate) * dt
            for n in range(1, 101):
                term = (ratio ** n) * sim.N2O_mdot[i] / sim.N2O_tank_density[i] * dt
                sim.N2O_liquid_volume[i] -= term
                sim.N2O_vapor_volume[i] += term
        else:
            sim.N2O_vapor_volume[i] = sim.N2O_vapor_volume[i - 1] + fuel_rate * dt

        if sim.N2O_liquid_volume[i] < 0:
            sim.N2O_liquid_volume[i] = 0

        # N2O center of mass (from bottom of tank)
        vapor_mass = sim.N2O_vapor_volume[i] * sim.N2O_tank_density_V[i]
        liquid_mass = sim.N2O_liquid_volume[i] * sim.N2O_tank_density[i]
        n2o_vol_mass = vapor_mass + liquid_mass
        sim.N2O_COM[i] = (
            vapor_mass * (
                sim.N2O_liquid_volume[i] / sim.A_N2O
                + sim.N2O_vapor_volume[i] / (sim.A_N2O * 2)
            )
            + liquid_mass * (sim.N2O_liquid_volume[i] / sim.A_N2O) / 2
        ) / n2o_vol_mass

        # Ethanol mass, volume and pressure
        sim.ethanol_mass[i] = sim.ethanol_mass[i - 1] - dt * sim.ethanol_mdot[i]
        if sim.ethanol_mass[i] < 0 or sim.ethanol_mdot[i] == 0:
            sim.ethanol_mass[i] = 0
            break
        sim.ethanol_tank_volume[i] = sim.ethanol_mass[i] / prop.ethanol_density
        sim.n2_ullage_pressure[i] = sim.N2O_tank_pressure[i] - tank.piston_friction

        sim.pistonPosition[i] = sim.pistonPosition[i - 1] - (
            sim.ethanol_tank_volume[i - 1] - sim.ethanol_tank_volume[i]
        ) / sim.A_ethanol
        sim.ethanol_COM[i] = (
            sim.pistonPosition[i]
            - (sim.ethanol_tank_volume[i] / sim.A_ethanol) / 2
            - tank.piston_thickness / 2
        )
        sim.tankCOM[i] = (
            sim.N2O_COM[i] * n2o_vol_mass
            + sim.pistonPosition[i] * tank.piston_mass
            + sim.ethanol_COM[i] * sim.ethanol_tank_volume[i] * prop.ethanol_density
        ) / (
            n2o_vol_mass
            + tank.piston_mass
            + sim.ethanol_tank_volume[i] * prop.ethanol_density
        )

        # N2O line pressure drop and injector pressure
        viscosity = lookup_property(
            sim.N2O_tank_pressure[i] / 1e6, 2, 12, matrix=props_matrix
        )
        rho_inj = PropsSI("D", "P", sim.N2O_inj_P[i - 1], "Q", Q, "NitrousOxide")
        line_dP, sim.N2O_line_v[i] = get_pressuredrop(
            (sim.N2O_mdot[i] + sim.N2O_mdot[i - 1]) / 2,
            (sim.N2O_tank_density[i] + rho_inj) / 2,
            viscosity / 1e6,
            lines.N2O_K, lines.N2O_length, lines.N2O_id,
            epsilon=lines.roughness_mm,
        )
        sim.N2O_line_dP[i] = (sim.N2O_line_dP[i - 1] + line_dP) / 2
        inj_P = sim.N2O_tank_pressure[i] - sim.N2O_line_dP[i]
        sim.N2O_inj_P[i] = (sim.N2O_inj_P[i - 1] + inj_P) / 2

        # Ethanol line pressure drop and injector pressure
        line_dP, _ = get_pressuredrop(
            sim.ethanol_mdot[i], prop.ethanol_density, prop.ethanol_viscosity,
            lines.ethanol_K, lines.ethanol_length, lines.ethanol_id,
            epsilon=lines.roughness_mm,
        )
        sim.ethanol_line_dP[i] = (sim.ethanol_line_dP[i - 1] + line_dP) / 2
        sim.ethanol_inj_P[i] = sim.n2_ullage_pressure[i] - sim.ethanol_line_dP[i]

        # Total mass flow, O/F ratio, chamber pressure and thrust
        sim.mdot_total[i] = sim.N2O_mdot[i] + sim.ethanol_mdot[i]
        if sim.mdot_total[i] < flow.min_mdot:
            break
        sim.of_ratio[i] = sim.N2O_mdot[i] / sim.ethanol_mdot[i]

        P_c, F, choke, T_c = TransientThrustCurveAnalysis(
            CALIBRATION,
            sim.chamber_pressure[i - 1],
            sim.mdot_total[i],
            sim.of_ratio[i],
            P_0=general.P_ambient,
            A_e=engine.A_e,
            A_t=engine.A_t,
            c_star_factor=flow.c_star_factor,
            thrust_coeff_factor=flow.thrust_coeff_factor,
        )
        sim.choke_condition[i] = choke
        sim.chamber_temp[i] = T_c

        # Ramp chamber pressure up slowly at start
        if (i + 1) < 5:
            P_c = P_c * (i + 1) / 5

        # Thrust and chamber pressure stabilization
        sim.thrust[i] = (sim.thrust[i - 1] + F) / 2
        sim.chamber_pressure[i] = (sim.chamber_pressure[i - 1] + P_c) / 2

        # Thrust-to-weight
        sim.total_mass[i] = engine.dry_mass + sim.N2O_mass[i] + sim.ethanol_mass[i]
        sim.TWR[i] = sim.thrust[i] / (sim.total_mass[i] * general.g)

        # O/F too low means bad combustion, so end the sim
        if (i + 1) > 10 and sim.of_ratio[i] < flow.min_of_ratio:
            break

        sim.manifolddelta[i] = sim.ethanol_inj_P[i] - sim.N2O_inj_P[i]
        sim.impulse[i] = sim.impulse[i - 1] + sim.thrust[i] * dt
        sim.ISP[i] = sim.thrust[i] / (sim.mdot_total[i] * general.g)

    # Find end of burn (1-based count matching MATLAB t_end)
    sim.t_end = sim.N
    for k in range(len(sim.t) - 2, -1, -1):
        if sim.t[k + 1] == 0:
            sim.t_end = k + 1
        else:
            break

    return sim
