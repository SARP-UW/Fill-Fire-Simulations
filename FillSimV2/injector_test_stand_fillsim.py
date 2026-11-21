import pandas as pd
import numpy as np
import CoolProp.CoolProp as cp
import functions
import matplotlib.pyplot as plt
from pathlib import Path
from matplotlib.ticker import MultipleLocator


'''
Configuration
'''

fluid = "CarbonDioxide"
epsilon_steel = 0.0015  # absolute roughness (mm)
epsilon_ptfe = 0.001

# Physical line properties of each segment seen by the fluid during filling.
# For each segment, specify "D": inner diameter (m), "L", length (m), "epsilon", abs roughness (mm), "fittings": list of fittings (see functions.py for options).
rf_segments = [
    {"D": 0.346 / 39.37, "L": 36 / 39.37, "epsilon": epsilon_ptfe,
     "fittings": ["Cv=0.69", "expansion_0.346_0.402"]},
    {"D": 0.402 / 39.37, "L": 36 / 39.37, "epsilon": epsilon_steel,
     "fittings": ["t_run_through_threaded", "t_run_through_threaded",
                  "t_run_through_threaded", "t_run_through_threaded",
                  "contraction_0.402_0.346"]},
    {"D": 0.346 / 39.37, "L": 30 * 12 / 39.37, "epsilon": epsilon_ptfe,
     "fittings": ["expansion_0.346_0.402"]},
    {"D": 0.402 / 39.37, "L": 12 / 39.37, "epsilon": epsilon_steel,
     "fittings": ["t_run_through_threaded", "t_run_through_threaded"]}
]

T_amb = 285 # Ambient temperature/temperature (K)
P_atm = 101325 # ambient pressure (Pa)
R_co2 = 188.92 # carbon dioxide gas constant (J/kg/K)

V_bottle = 0.044 # K bottle internal volume (m3)
m_bottle0 = 29 # K bottle initial mass (kg)
V_tank = 0.00933889601 # Tank volume (m3)
m_target = 6.2 # Target full tank mass (kg)
UA_bottle = 0.0 # ambient heat transfer to bottle (W/K); assume adiabatic for now
UA_tank = 0.0 # assume adiabatic for now
D_so = 0.05 / 39.37 # static orifice diameter (m)
Cd_so = 0.8 # placeholder
Cd_fill = 0.5 # coeff for 2 phase in fill lines, adjust to fit real times

# Initialize time steps
dt = 0.1
t = np.arange(0.0, 300.0, dt) # specify total sim time
n = len(t)

# Set time window for tank initialization
delta_t = 0.6

# Abstract State objects (CoolProp low level interface)
AS_b = cp.AbstractState("HEOS", fluid) # bottle contents
AS_t = cp.AbstractState("HEOS", fluid) # tank contents
AS_s = cp.AbstractState("HEOS", fluid) # scratch (saturation lookups)

A1 = np.pi / 4 * rf_segments[0]["D"]**2
A_so = np.pi / 4 * (D_so**2)

# Solver parameters
V_LOW = 0.01
V_HIGH = 100 # m/s
dP_min = None # set after first liquid props are known

'''
Fill Timestep
'''
T_bottle = [None] * n
P_bottle = [None] * n
m_bottle = [None] * n
U_bottle = [None] * n
T_tank = [None] * n
P_tank = [None] * n
m_tank = [None] * n
U_tank = [None] * n
dP = [None] * n
v = [None] * n
f = [None] * n
mdot_fill = [None] * n
mdot_vent = [None] * n
filling = [None] * n

''' 
Sim Initialization
'''
# bottle conditions: sat at ambient temp, 
AS_b.update(cp.DmassT_INPUTS, m_bottle0 / V_bottle, T_amb)
T_bottle[0] = T_amb
P_bottle[0] = AS_b.p()
m_bottle[0] = m_bottle0
U_bottle[0] = m_bottle0 * AS_b.umass()

AS_t.update(cp.PT_INPUTS, P_atm, T_amb)
T_tank[0] = T_amb
P_tank[0] = P_atm
m_tank[0] = AS_t.rhomass() * V_tank
U_tank[0] = m_tank[0] * AS_t.umass()

## -- Prime tank with constant dP over initialization window delta_t --
# Update saturation state
n0 = int(round(delta_t / dt))
AS_s.update(cp.QT_INPUTS, 0, T_bottle[0])
rho_L, mu_L, h_L = AS_s.rhomass(), AS_s.viscosity(), AS_s.hmass()

# Mass flow 
dP[n0] = P_bottle[0] - P_tank[0]
v[n0], f[n0] = functions.solve_velocity(dP_target=dP[n0], rho=rho_L, mu=mu_L, segments=rf_segments, v_low=V_LOW, v_high=V_HIGH, tolerance=1, max_iterations=200)
mdot_fill[n0] = Cd_fill * rho_L * v[n0] * A1
delta_m0 = mdot_fill[n0] * delta_t

# Prime fill line volume with saturation liquid
V_lines = 0
for segment in rf_segments:
    V_lines += np.pi / 4 * segment["D"]**2 * segment["L"]

m_lines = V_lines * rho_L

# Update states
m_bottle[n0] = m_bottle[0] - delta_m0 - m_lines
U_bottle[n0] = U_bottle[0] - (delta_m0 * h_L) - (m_lines * h_L)
m_tank[n0] = m_tank[0] + delta_m0
U_tank[n0] = U_tank[0] + (delta_m0 * h_L)
mdot_vent[n0] = 0.0 # ignore venting for initial delta_t

try:
    AS_t.update(cp.DmassUmass_INPUTS, m_tank[n0] / V_tank, U_tank[n0] / m_tank[n0])
except ValueError:
    raise RuntimeError(f"Tank state after delta_t={delta_t}s (dm={delta_m0:.3f} kg) is below the "
                       f"triple point; increase delta_t")

T_tank[n0], P_tank[n0] = AS_t.T(), AS_t.p()

AS_b.update(cp.DmassUmass_INPUTS, m_bottle[n0] / V_bottle, U_bottle[n0] / m_bottle[n0])
T_bottle[n0], P_bottle[n0] = AS_b.T(), AS_b.p()

is_filling = True
filling[n0] = True

# Fill rows 1..n0-1 for plotting/export (linear ramp from row 0 to row n0)
init_window = [False] * n
for k in range(1, n0):
    frac = k / n0
    for arr in (T_bottle, P_bottle, m_bottle, U_bottle, T_tank, P_tank, m_tank, U_tank):
        arr[k] = arr[0] + frac * (arr[n0] - arr[0])
    dP[k], v[k], f[k], mdot_fill[k] = dP[n0], v[n0], f[n0], mdot_fill[n0]
    mdot_vent[k] = 0.0
    filling[k] = True
    init_window[k] = True

'''
Main Simulation Timestep
'''

for i in range(n0 + 1, n):
    # Main timestep loop. Update bottle and tank states at every dt

    # Check fill or hold
    if is_filling and m_tank[i-1] >= m_target:
        is_filling = False
    filling[i] = is_filling

    # Sat liq props at bottle state
    AS_s.update(cp.QT_INPUTS, 0, T_bottle[i-1])
    rho_L = AS_s.rhomass()
    mu_L = AS_s.viscosity()
    h_L = AS_s.hmass()

    if dP_min is None:
        dP_min, _ = functions.get_dP_total(V_LOW, rho_L, mu_L, rf_segments)

    # Fill flow into tank
    dP[i] = P_bottle[i-1] - P_tank[i-1]
    if is_filling and dP[i] > dP_min:
        v[i], f[i] = functions.solve_velocity(dP_target=dP[i], rho=rho_L, mu=mu_L, segments=rf_segments, v_low=V_LOW, v_high=V_HIGH, tolerance=1, max_iterations=200)
        mdot_fill[i] = Cd_fill * rho_L * v[i] * A1
    else:
        v[i], mdot_fill[i] = 0.0, 0.0 # tank at higher pressure

    dm_fill = mdot_fill[i] * dt

    # Vent flow out of static orifice
    if AS_t.phase() == cp.iphase_twophase:
        AS_s.update(cp.QT_INPUTS, 1, T_tank[i-1])
        gamma = AS_s.cpmass() / AS_s.cvmass()
        h_vent = AS_s.hmass()
    else:
        gamma = AS_t.cpmass() / AS_t.cvmass()
        h_vent = AS_t.hmass()
        
    if P_tank[i-1] > P_atm:
        Pr = P_atm / P_tank[i-1]
        Pr_crit = (2 / (gamma + 1)) ** (gamma / (gamma - 1))
        if Pr <= Pr_crit:
            # choked
            mdot_vent[i] = Cd_so * A_so * P_tank[i-1] * np.sqrt(gamma / (R_co2 * T_tank[i-1]) * 
                (2 / (gamma + 1)) ** ((gamma + 1) / (gamma - 1)))
        else:
            # subsonic               
            mdot_vent[i] = Cd_so * A_so * P_tank[i-1] * np.sqrt(2 * gamma / (R_co2 * T_tank[i-1] * (gamma - 1))
                * (Pr ** (2 / gamma) - Pr ** ((gamma + 1) / gamma)))
    else:
        mdot_vent[i] = 0.0
    dm_vent = mdot_vent[i] * dt

    # Update bottle mass: mass + energy, then flash on (rho, u)
    Q_bottle = UA_bottle * (T_amb - T_bottle[i-1])
    m_bottle[i] = m_bottle[i-1] - dm_fill
    U_bottle[i] = U_bottle[i-1] - (dm_fill * h_L) + (Q_bottle * dt)
    try:
        AS_b.update(cp.DmassUmass_INPUTS, m_bottle[i] / V_bottle, U_bottle[i] / m_bottle[i])
    except ValueError:
        print(f"Bottle flash failed at t={t[i]:.1f} s (m={m_bottle[i]:.3f} kg, P_prev={P_bottle[i-1]/1e6:.2f} MPa)")
        break 
    T_bottle[i] = AS_b.T()
    P_bottle[i] = AS_b.p()

    # Update tank state
    Q_tank = UA_tank * (T_amb - T_tank[i-1])
    m_tank[i] = m_tank[i-1] + dm_fill - dm_vent
    U_tank[i] = U_tank[i-1] + (dm_fill * h_L) - (dm_vent * h_vent) + (Q_tank * dt)
    try:
        AS_t.update(cp.DmassUmass_INPUTS, m_tank[i] / V_tank, U_tank[i] / m_tank[i])
    except ValueError:
        print(f"Tank flash failed at t={t[i]:.1f} s (m={m_tank[i]:.3f} kg, P_prev={P_tank[i-1]/1e6:.2f} MPa)")
        break
    T_tank[i] = AS_t.T()
    P_tank[i] = AS_t.p()

'''
Post Processing
'''
# Create filepath
dir = Path(r"C:\Users\emers\OneDrive\Documents\SARP\Programming\Fill Sim")

# export data
df = pd.DataFrame({
    "t": t, "filling": filling, "P_bottle": P_bottle, "T_bottle": T_bottle, "m_bottle": m_bottle,
    "P_tank": P_tank, "T_tank": T_tank, "m_tank": m_tank, "dP": dP, "v": v, "f": f, "mdot_fill": mdot_fill,
    "mdot_vent": mdot_vent, 
})

df.to_csv(dir / "fillsim_results.csv", index=False)

# produce graphs
t_switch = next((t[i] for i, flag in enumerate(filling) if flag is False), None)

# Plot 1: tank mass vs time
fig1, ax1 = plt.subplots(figsize=(8, 5))
ax1.plot(df["t"], df["m_tank"], color="tab:blue", label="Tank mass")
ax1.axvline(t_switch, color="gray", linestyle="--", label=f"End of fill (t = {t_switch:.1f} s)")
ax1.set_title("Tank Mass vs Time")
ax1.set_xlabel("Time (s)")
ax1.set_ylabel("Tank mass (kg)")
ax1.xaxis.set_major_locator(MultipleLocator(15)) # a gridline every 15 s
ax1.yaxis.set_major_locator(MultipleLocator(0.5))   # every 0.5 kg
ax1.grid(True, alpha=0.3)
ax1.legend()
fig1.tight_layout()

# Plot 2: bottle and tank pressure vs time
fig2, ax2 = plt.subplots(figsize=(8, 5))
ax2.plot(df["t"], df["P_bottle"] / 6895, color="tab:red", label="Bottle pressure")
ax2.plot(df["t"], df["P_tank"] / 6895, color="tab:green", label="Tank pressure")
ax2.set_title("Bottle and Tank Pressure vs Time")
ax2.set_xlabel("Time (s)")
ax2.set_ylabel("Pressure (psi)")
ax2.xaxis.set_major_locator(MultipleLocator(15)) # a gridline every 15 s
ax2.yaxis.set_major_locator(MultipleLocator(50))   # every 50 psi
ax2.grid(True, alpha=0.3)
ax2.legend()
fig2.tight_layout()

# Plot 3: mass flow rates vs time
fig3, ax3 = plt.subplots(figsize=(8,5))
ax3.plot(df["t"], df["mdot_fill"], color="tab:blue", label="Fill mass flow")
ax3.plot(df["t"], df["mdot_vent"], color="tab:red", label="Vent mass flow")
ax3.set_title("Vent and Fill Mass Flow vs Time")
ax3.set_xlabel("Time (s)")
ax3.set_ylabel("Mass Flow Rate (kg/s)")
ax3.xaxis.set_major_locator(MultipleLocator(15)) # a gridline every 15 s
ax3.yaxis.set_major_locator(MultipleLocator(0.05))   # every 0.5 kg
ax3.grid(True, alpha=0.3)
ax3.legend()
fig3.tight_layout()

# Optional: save to files
# fig1.savefig(dir / "m_tank_vs_t.png", dpi=200)
# fig2.savefig(dir / "pressures_vs_t.png", dpi=200)

plt.show()