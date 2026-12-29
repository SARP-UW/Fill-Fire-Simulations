from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from functions import newFigure

HERE = Path(__file__).resolve().parent


def _title(sim, label):
    return (
        rf"$\mathrm{{{label}}}\ ({sim.startPSI:.4g}\,\mathrm{{PSI}}/"
        rf"{sim.cfg.general.temp_F}^\circ\mathrm{{F}})$"
    )


def _figure(number, sim, y_max, ylabel, label):
    newFigure(
        number, sim.cfg.general.final_t, y_max, gridOn=1, xaxis="Time (s)",
        yaxis=ylabel, title=_title(sim, label), interval=0.25, titleLat=1,
    )


def plot_all(sim):
    end = sim.t_end
    t = sim.t

    # Thrust
    _figure(1, sim, np.max(sim.thrust) + 500, "Thrust (N)", r"Thrust\ Curve\ for\ DC")
    plt.plot(t[:end], sim.thrust[:end], linewidth=2, color="r")

    # Masses
    _figure(2, sim, sim.N2O_mass[0] + 0.5, "Mass (kg)", r"Mass\ of\ Nitrous\ and\ Ethanol")
    plt.plot(t[:end], sim.N2O_mass[:end], linewidth=2, color="g", label="Nitrous")
    plt.plot(t[:end], sim.ethanol_mass[:end], linewidth=2, color="r", label="Ethanol")
    plt.legend(fontsize=12)

    # Pressures
    last = end - 1
    _figure(3, sim, sim.N2O_tank_pressure[0] + 100000, "Pressure (Pa)", r"Pressure\ Curves")
    plt.plot(t[:last], sim.N2O_tank_pressure[:last], linewidth=2, color="g", label="Nitrous Tank")
    plt.plot(t[:last], sim.n2_ullage_pressure[:last], linewidth=2, color="r", label="Ethanol Tank")
    plt.plot(t[:last], sim.chamber_pressure[:last], linewidth=2, color="b", label="Chamber")
    plt.legend(fontsize=12)

    # Line pressure drops
    _figure(4, sim, np.max(sim.N2O_line_dP) + 100000, "Pressure (Pa)", r"Pressure\ Drop\ through\ Lines")
    plt.plot(t[:last], sim.N2O_line_dP[:last], linewidth=2, color="g", label="Nitrous Line")
    plt.plot(t[:last], sim.ethanol_line_dP[:last], linewidth=2, color="r", label="Ethanol Line")
    plt.legend(fontsize=12)

    plt.show()


def write_csv(sim, filename="outputspy_new.csv"):
    end = sim.t_end
    cfg = sim.cfg

    df = pd.DataFrame({
        "Time": sim.t[:end],
        "Thrust (N)": sim.thrust[:end],
        "Thrust (lbf)": sim.thrust[:end] / 4.448,
        "N2O Mass Flow Rate (kg/s)": sim.N2O_mdot[:end],
        "N2O Mass (kg)": sim.N2O_mass[:end],
        "Ethanol Mass Flow Rate (kg/s)": sim.ethanol_mdot[:end],
        "Ethanol Mass (kg)": sim.ethanol_mass[:end],
        "TWR": sim.TWR[:end],
        "OFR": sim.of_ratio[:end],
        "N2O Pressure (psi)": sim.N2O_tank_pressure[:end] / sim.pa2psi,
        "Ethanol Pressure (psi)": sim.n2_ullage_pressure[:end] / sim.pa2psi,
        "Chamber Pressure (psi)": sim.chamber_pressure[:end] / sim.pa2psi,
        "Nitrous COM (m)": sim.N2O_COM[:end],
        "Ethanol COM (m)": sim.ethanol_COM[:end],
        "Tank COM (m)": sim.tankCOM[:end],
        "Nitrous Phase": sim.phase[:end],
        "Impulse (N s)": sim.impulse[:end],
        "Specific Impulse (s)": sim.ISP[:end],
        "N2O Volumetric Flow Rate (l/s)": sim.N2O_ldot[:end],
        "Ethanol Volumetric Flow Rate (l/s)": sim.ethanol_ldot[:end],
        "Choke Condition": sim.choke_condition[:end],
    })

    # Single values, written in the first row only
    settings = {
        "Ethanol Concentration": cfg.propellant.ethanol_conc,
        "N2O Inj Area (m^2)": cfg.engine.N2O_inj_a,
        "Ethanol Inj Area (m^2)": cfg.engine.e_inj_a,
        "HEM Cd": cfg.flow.N2O_Cd_HEM,
        "SPC Cd": cfg.flow.N2O_Cd,
        "Ethanol Cd": cfg.flow.e_Cd,
        "Temp (F)": cfg.general.temp_F,
    }
    for name, value in settings.items():
        column = np.full(end, np.nan)
        column[0] = value
        df[name] = column

    df.to_csv(HERE / filename, index=False)
