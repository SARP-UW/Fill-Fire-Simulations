import math
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.io import loadmat
from scipy.interpolate import RegularGridInterpolator
from CoolProp.CoolProp import PropsSI


# ============================================================
# Functions
# ============================================================

def _real_sqrt(val):
    """Matches MATLAB sqrt() followed by: if imag(x) > 0: x = real(x)."""
    res = np.lib.scimath.sqrt(val)
    if np.iscomplexobj(res) and res.imag > 0:
        return float(res.real)
    return float(np.real(res))

def get_N2O_phase(m_prev, mdot_prev, dt, V_total_Ox, rho_Ox, prev_phase):
    m_remaining = m_prev - mdot_prev * dt
    m_vapor_equiv = V_total_Ox * rho_Ox

    if m_remaining < m_vapor_equiv:
        return "vapor"
    elif prev_phase == "vapor":
        return "vapor"
    else:
        return "liquid"

def get_voidFraction(chamber_pressure, P_inj_inlet, phase):
    Q = 1 if phase == "vapor" else 0
    rho_downstream_l = PropsSI("D", "P", chamber_pressure, "Q", Q, "NitrousOxide")
    rho_downstream_v = PropsSI("D", "P", chamber_pressure, "Q", 1, "NitrousOxide")

    slip_velocity = (rho_downstream_l / rho_downstream_v) ** (1 / 3)
    entropy_inlet = PropsSI("S", "P", P_inj_inlet, "Q", Q, "NitrousOxide")
    entropy_outlet_l = PropsSI("S", "P", chamber_pressure, "Q", Q, "NitrousOxide")
    entropy_outlet_v = PropsSI("S", "P", chamber_pressure, "Q", 1, "NitrousOxide")

    x_inj_out = (entropy_inlet - entropy_outlet_l) / (entropy_outlet_v - entropy_outlet_l)
    if x_inj_out < 0:
        x_inj_out = 1

    voidFraction = 1 / (
        1 + (1 - x_inj_out) / x_inj_out * slip_velocity * (rho_downstream_v / rho_downstream_l)
    )
    return voidFraction

def get_friction_factor(d, epsilon, Re):
    # Serghide Approximation
    A = -2 * math.log10((epsilon / (3.7 * d)) + (12 / Re))
    B = -2 * math.log10((epsilon / (3.7 * d)) + ((2.51 * A) / Re))
    C = -2 * math.log10((epsilon / (3.7 * d)) + ((2.51 * B) / Re))
    f = (A - ((B - A) ** 2 / (C - (2 * B) + A))) ** (-2)
    return f

def get_pressuredrop(mdot, rho, mu, K_total, tubeLength, tubeID):
    # mdot - mass flow rate (kg/s)
    # rho  - density (kg/m^3)
    # mu   - absolute viscosity (Pa * s)
    # K_total - total K value of fittings and valves

    d = tubeID * 1000  # inner diameter of pipe (mm), FIXED FROM MATLAB VERSION OF SIM, which was in km
    D = tubeID         # inner diameter of pipe (m)
    L = tubeLength     # length of piping (m)
    epsilon = 0.015    # absolute roughness of stainless steel pipe (mm)

    v = (4 * mdot) / (math.pi * rho * D ** 2)  # m/s
    Re = 353.7 * mdot * 3600 / (d * mu * 1000)

    f = get_friction_factor(d, epsilon, Re)
    L_eq = (K_total * D) / f
    L_effective = L + L_eq

    pressuredrop = (f * L_effective * (v ** 2) * rho) / (D * 2)
    return pressuredrop, v

def mHEM(CdA, P_inj_inlet, P_chamber, phase):
    x = 1 if phase == "vapor" else 0

    if P_chamber == 0:
        return 0.1
    if P_chamber < 1e5:
        P_chamber = 1e5

    s_in = PropsSI("S", "P", P_inj_inlet, "Q", x, "NitrousOxide")
    rho_outlet = PropsSI("D", "P", P_chamber, "S", s_in, "NitrousOxide")
    enth_in = PropsSI("H", "P", P_inj_inlet, "Q", x, "NitrousOxide")
    enth_out = PropsSI("H", "P", P_chamber, "S", s_in, "NitrousOxide")

    mdot = CdA * rho_outlet * _real_sqrt(2 * (enth_in - enth_out))
    return mdot

def m_HEMc(N2O_inj_P, chamber_pressure, CdA, phase):
    N_pts = 20
    P_chamber_range = N2O_inj_P * np.linspace(0.1, 1.0, N_pts)

    if N2O_inj_P < 9e4:
        return 0.0
    if N2O_inj_P < 0 or abs(N2O_inj_P) < 1e-10:
        return 0.0

    Q = 1 if phase == "vapor" else 0
    s_tank = PropsSI("S", "P", N2O_inj_P, "Q", Q, "NitrousOxide")
    H_tank = PropsSI("H", "P", N2O_inj_P, "S", s_tank, "NitrousOxide")
    HEMmdots = np.zeros(N_pts)

    for j in range(N_pts):
        P_ch_press_temp = P_chamber_range[j]
        if P_ch_press_temp < 87900:
            P_ch_press_temp = 87900

        H_i_out = PropsSI("H", "P", P_ch_press_temp, "S", s_tank, "NitrousOxide")
        rho_i_out = PropsSI("D", "P", P_ch_press_temp, "S", s_tank, "NitrousOxide")
        HEMmdots[j] = CdA * rho_i_out * _real_sqrt(2 * (H_tank - H_i_out))

    max_mdot = np.max(HEMmdots)
    criticalPressure = P_chamber_range[np.argmax(HEMmdots)]

    if chamber_pressure < criticalPressure:
        m_dot = max_mdot
    else:
        m_dot = mHEM(CdA, N2O_inj_P, chamber_pressure, phase)

    if np.iscomplexobj(m_dot) and m_dot.imag > 0:
        m_dot = m_dot.real
    return float(np.real(m_dot))

def mSPI(CdA, P_inj_inlet, P_chamber, phase, fluid):
    #P_chamber is in Pa
    Q = 1 if phase == "vapor" else 0
    if fluid == "ethanol":
        rho_inlet = 789.45
    else:
        rho_inlet = PropsSI("D", "P", P_inj_inlet, "Q", Q, "NitrousOxide")

    mdot = CdA * _real_sqrt(2 * rho_inlet * (P_inj_inlet - P_chamber))
    return float(mdot)

def m_SPC(Cd_i_SPC, A_inj_N2O, P_inj_inlet, N2O_tank_pressure, P_chamber, phase):
    if P_inj_inlet < 0 or abs(P_inj_inlet) < 1e-10:
        return 0.0

    tankQual = 1 if phase == "vapor" else 0
    H = PropsSI("H", "P", N2O_tank_pressure, "Q", tankQual, "NitrousOxide")
    Q = PropsSI("Q", "P", P_inj_inlet, "H", H, "NitrousOxide")
    if Q == -1:
        Q = 1

    cp = PropsSI("CPMASS", "P", P_inj_inlet, "Q", Q, "NitrousOxide")
    cv = PropsSI("CVMASS", "P", P_inj_inlet, "Q", Q, "NitrousOxide")
    gammaN2O = cp / cv

    dP_across_inj = P_inj_inlet - P_chamber
    T_inlet = PropsSI("T", "P", P_inj_inlet, "Q", Q, "NitrousOxide")
    rho_inj_inlet = PropsSI("D", "P", P_inj_inlet, "Q", Q, "NitrousOxide")

    h = 2
    if phase == "liquid":
        dZdTforcrho = (
            PropsSI("Z", "T", T_inlet, "D", rho_inj_inlet, "NitrousOxide")
            - PropsSI("Z", "T", T_inlet - h, "D", rho_inj_inlet, "NitrousOxide")
        ) / h
        dZdTforcpressure = (
            PropsSI("Z", "T", T_inlet - h / 2, "P", P_inj_inlet, "NitrousOxide")
            - PropsSI("Z", "T", T_inlet - 3 * h / 2, "P", P_inj_inlet, "NitrousOxide")
        ) / h
        Z_compfac = PropsSI("Z", "P", P_inj_inlet, "D", rho_inj_inlet, "NitrousOxide")
    else:
        dZdTforcrho = (
            PropsSI("Z", "T|gas", T_inlet, "D", rho_inj_inlet, "NitrousOxide")
            - PropsSI("Z", "T|gas", T_inlet - h, "D", rho_inj_inlet, "NitrousOxide")
        ) / h
        dZdTforcpressure = (
            PropsSI("Z", "T|gas", T_inlet - h / 2, "P", P_inj_inlet, "NitrousOxide")
            - PropsSI("Z", "T|gas", T_inlet - 3 * h / 2, "P", P_inj_inlet, "NitrousOxide")
        ) / h
        Z_compfac = PropsSI("Z", "P|gas", P_inj_inlet, "D", rho_inj_inlet, "NitrousOxide")

    n = gammaN2O * (Z_compfac + T_inlet * dZdTforcrho) / (Z_compfac + T_inlet * dZdTforcpressure)

    Y_compfac = _real_sqrt(
        (P_inj_inlet / (2 * dP_across_inj))
        * (2 * n / (n - 1))
        * ((1 - dP_across_inj / P_inj_inlet) ** (2 / n))
        * (1 - (1 - dP_across_inj / P_inj_inlet) ** ((n - 1) / n))
    )

    m_dot = Cd_i_SPC * Y_compfac * A_inj_N2O * _real_sqrt(2 * rho_inj_inlet * dP_across_inj)
    return float(m_dot)

def _interp2_matlab(grid_2d, x_col_1based, y_row_1based):
    """Matches MATLAB interp2(V, Xq, Yq, 'linear') using 1-based col/row indices."""
    rows, cols = grid_2d.shape
    row_coords = np.arange(1, rows + 1, dtype=float)
    col_coords = np.arange(1, cols + 1, dtype=float)
    interp = RegularGridInterpolator((row_coords, col_coords), grid_2d, method="linear")
    return float(interp([[y_row_1based, x_col_1based]])[0])

def TransientThrustCurveAnalysis(
    calibration_data,
    P_c_sim=3.8e6,
    m_dot=1.27,
    of_sim=4.0,
    P_0=101325.0,
    A_e=0.006077645841,
    A_t=0.001228232392,
):
    mat = loadmat(calibration_data, struct_as_record=False, squeeze_me=False)
    data = mat["data"][0, 0]

    of = np.atleast_2d(data.of)
    P_c = np.atleast_2d(data.P_c)
    c_star = data.c_star
    M_e = data.M_e
    a_e = data.a_e
    P_e = data.P_e
    P_t = data.P_t
    gamma_e = data.gamma_e
    gamma_t = data.gamma_t
    T_c = data.T_c

    if of_sim < of[0, 0]:
        of_index = 1.0
    elif of_sim > of[0, -1]:
        of_index = float(of.shape[1])
    else:
        of_index = float(np.interp(round(of_sim, 1), of[0, :], np.arange(1, of.shape[1] + 1)))

    if P_c_sim < P_c[0, 0]:
        P_c_index = 1.0
    elif P_c_sim > P_c[-1, 0]:
        P_c_index = float(P_c.shape[0])
    else:
        P_c_index = float(np.interp(round(P_c_sim, 1), P_c[:, 0], np.arange(1, P_c.shape[0] + 1)))

    c_star_new = _interp2_matlab(c_star, of_index, P_c_index)
    c_star_adjustment_factor = 0.9
    thrustcoeff_adjustment_factor = 0.95
    P_c_new = (c_star_new * c_star_adjustment_factor) * m_dot / A_t

    M_e_new = _interp2_matlab(M_e, of_index, P_c_index)
    a_e_new = _interp2_matlab(a_e, of_index, P_c_index)
    P_e_new = _interp2_matlab(P_e, of_index, P_c_index)
    P_t_new = _interp2_matlab(P_t, of_index, P_c_index)
    gamma_e_new = _interp2_matlab(gamma_e, of_index, P_c_index)
    gamma_t_new = _interp2_matlab(gamma_t, of_index, P_c_index)
    T_c_new = _interp2_matlab(T_c, of_index, P_c_index)

    v_e_new = M_e_new * a_e_new * c_star_adjustment_factor * thrustcoeff_adjustment_factor
    F_new = m_dot * v_e_new + (P_e_new - P_0) * A_e

    P_crit = P_c_new * (2 / (gamma_t_new + 1)) ** (gamma_t_new / (gamma_t_new - 1))
    if P_t_new > (P_crit + 10000):
        chokeValue = "Not choked"
    else:
        chokeValue = "Choked"

    return P_c_new, F_new, chokeValue, T_c_new

def lookup_property(base_val, base_col, search_col, file="", matrix=None):
    """Uses 1-based column indices (base_col, search_col) to match MATLAB."""
    if matrix is None:
        df = pd.read_excel(f"{file}.xlsx")
        arr = df.apply(pd.to_numeric, errors="coerce").dropna(how="all").to_numpy(dtype=float)
    else:
        arr = matrix

    if file == "isentropic_relations":
        arr = arr[1:, :]

    b_col = base_col - 1
    s_col = search_col - 1
    index = None

    prev = arr[0, b_col]
    for i in range(1, arr.shape[0]):
        if abs(arr[i, b_col] - base_val) < 1e-10:
            index = i
            break
        elif abs(prev - base_val) < abs(arr[i, b_col] - base_val):
            index = i - 1
            break
        prev = arr[i, b_col]

    if index is None:
        raise ValueError("Likely error in function inputs.")

    return arr[index, s_col]

def newFigure(
    figureNum,
    x_max,
    y_max,
    title="",
    xaxis="",
    yaxis="",
    xLat=0,
    yLat=0,
    titleLat=0,
    interval=1.0,
    x_min=0.0,
    y_min=0.0,
    gridOn=0,
):
    plt.figure(figureNum)
    plt.ylim(y_min, y_max)
    plt.xlim(x_min, x_max)
    plt.xlabel(xaxis, fontsize=16 if xLat else 16)
    plt.ylabel(yaxis, fontsize=16 if yLat else 16)
    plt.title(title, fontsize=14 if titleLat else 14)
    if gridOn:
        plt.xticks(np.arange(0, x_max + interval / 2, interval))
        plt.grid(True)


# ============================================================
# Vector Allocation
# ============================================================

final_t = 9.0  # (s)
dt = 0.01      # (s)
N = int(final_t / dt) + 1
t = np.zeros(N)

g = 9.81 # fixed gravity
pa2psi = 6894.76 # fixed pascals to psi conversion constant

# N2O-tank
N2O_tank_pressure = np.zeros(N)
N2O_tank_density = np.zeros(N)
N2O_tank_density_V = np.zeros(N)
N2O_mass = np.zeros(N)
N2O_int_energy = np.zeros(N)
N2O_tank_temp = np.zeros(N)
N2O_vapor_volume = np.zeros(N)
N2O_liquid_volume = np.zeros(N)
N2O_COM = np.zeros(N)
phase = np.full(N, "", dtype=object)

# Tank COM
pistonPosition = np.zeros(N)
tankCOM = np.zeros(N)

# N2O-injector
N2O_inj_P = np.zeros(N)
N2O_inj_dP = np.zeros(N)
N2O_mdot = np.zeros(N)
mdot_SPI = np.zeros(N)
mdot_SPC = np.zeros(N)
mdot_HEM = np.zeros(N)
N2O_ldot = np.zeros(N)

# Ethanol-tank
ethanol_mass = np.zeros(N)
n2_ullage_pressure = np.zeros(N)
ethanol_tank_volume = np.zeros(N)
ethanol_COM = np.zeros(N)
N2O_inj_stiffness = np.zeros(N)

# Ethanol-injector
ethanol_inj_P = np.zeros(N)
ethanol_mdot = np.zeros(N)
ethanol_ldot = np.zeros(N)
ethanol_inj_dP = np.zeros(N)

# N2O Feed Line
raw_N2O_line_dP = np.zeros(N)
N2O_line_dP = np.zeros(N)
N2O_line_v = np.zeros(N)

# Ethanol Feed Line
ethanol_line_dP = np.zeros(N)

# Thrust Chamber
mdot_total = np.zeros(N)
chamber_pressure = np.zeros(N)
chamber_temp = np.zeros(N)
of_ratio = np.zeros(N)
thrust = np.zeros(N)
thrust_C = np.zeros(N)
total_mass = np.zeros(N)
TWR = np.zeros(N)
impulse = np.zeros(N)
ISP = np.zeros(N)
choke_condition = np.full(N, "", dtype=object)
vFracstorage = np.zeros(N)
manifolddelta = np.zeros(N)

# Load property tables
liq_props = pd.read_excel("liquid_properties.xlsx").apply(pd.to_numeric, errors="coerce").dropna(how="all").to_numpy(dtype=float)
vap_props = pd.read_excel("vapor_properties.xlsx").apply(pd.to_numeric, errors="coerce").dropna(how="all").to_numpy(dtype=float)
props_matrix = liq_props


# ============================================================
# Inputs and Initial Conditions
# ============================================================

temp = 52.5  # degrees F
tempK = ((temp - 32) * 5 / 9) + 273.15

# N2O-tank
N2O_tank_pressure[0] = lookup_property(tempK, 1, 2, matrix=liq_props) * 1e6  # Pa
N2O_tank_density[0] = PropsSI("D", "P", N2O_tank_pressure[0], "Q", 0, "NitrousOxide")
N2O_tank_density_V[0] = PropsSI("D", "P", N2O_tank_pressure[0], "Q", 1, "NitrousOxide")
N2O_mass[0] = 4.967113863  # kg
N2O_tank_volume = 0.005913230789  # m^3
N2O_vapor_volume[0] = 0.1 * N2O_tank_volume
N2O_liquid_volume[0] = 0.9 * N2O_tank_volume

# Concentric tank geometry
R_outer_ID = 0.073025  # m
R_inner_OD = 0.0381    # m
t_inner_wall = 0.00127 # m

R_inner_ID = R_inner_OD - t_inner_wall
A_ethanol = math.pi * R_inner_ID ** 2
A_N2O = math.pi * (R_outer_ID ** 2 - R_inner_OD ** 2)

N2O_COM[0] = (
    N2O_vapor_volume[0] * N2O_tank_density_V[0] * (N2O_liquid_volume[0] / A_N2O + (N2O_vapor_volume[0] / (A_N2O * 2)))
    + N2O_liquid_volume[0] * N2O_tank_density[0] * (N2O_liquid_volume[0] / A_N2O) / 2
) / (N2O_vapor_volume[0] * N2O_tank_density_V[0] + N2O_liquid_volume[0] * N2O_tank_density[0])

phase[0] = "liquid"
ox_out = 0
startPSI = N2O_tank_pressure[0] / pa2psi

# N2O-injector
N2O_Cd = 0.7
N2O_inj_a = 0.000113901  # m^2
N2O_CdA = N2O_Cd * N2O_inj_a
N2O_Cd_HEM = 0.7
N2O_CdA_HEM = N2O_Cd_HEM * N2O_inj_a
N2O_inj_P[0] = N2O_tank_pressure[0]
N2O_mdot[0] = mSPI(N2O_CdA, N2O_inj_P[0], 1e5, "liquid", "nitrous") * 0.1 #fixed 1 pascal instead of 1 bar = 1e5 pascals
N2O_ldot[0] = N2O_mdot[0] / N2O_tank_density[0] * 1000
N2O_inj_stiffness[0] = 0.37
N2O_inj_dP[0] = N2O_inj_P[0] * N2O_inj_stiffness[0]

# Ethanol-tank
ethanol_mass[0] = 1.632886137  # kg
ethanol_conc = 0.9
n2_ullage_pressure[0] = N2O_tank_pressure[0] - 220632.233  # Pa
ethanol_density = 789.45  # kg/m^3
ethanol_tank_volume[0] = 0.002069564179  # m^3

pistonPosition[0] = 0.516382  # m
piston_thickness = 0.0762

ethanol_COM[0] = pistonPosition[0] - piston_thickness / 2 - ((ethanol_tank_volume[0] / A_ethanol) / 2)
den_tran = 0
fuel_out = 0

pistonMass = 0.4535925  # kg (1 lb)
n2o_total_mass_0 = N2O_liquid_volume[0] * N2O_tank_density[0] + N2O_vapor_volume[0] * N2O_tank_density_V[0]
tankCOM[0] = (
    N2O_COM[0] * n2o_total_mass_0
    + pistonPosition[0] * pistonMass
    + ethanol_COM[0] * ethanol_tank_volume[0] * ethanol_density
) / (n2o_total_mass_0 + pistonMass + ethanol_tank_volume[0] * ethanol_density)

# Ethanol-injector
chamber_pressure[0] = 1e5  # Pa
e_inj_a = 0.000018683  # m^2
e_Cd = 0.9
e_CdA = e_inj_a * e_Cd
ethanol_inj_P[0] = n2_ullage_pressure[0]
ethanol_inj_dP[0] = ethanol_inj_P[0]
ethanol_mdot[0] = mSPI(e_CdA, ethanol_inj_P[0], chamber_pressure[0], "liquid", "ethanol")
ethanol_ldot[0] = ethanol_mdot[0] / ethanol_density * 1000

# N2O Feed Line
N2O_line_length = 0.2032  # m
N2O_line_id = 0.015875    # m
N2O_line_abs_rough = 1.500124e-5  # m
N2O_K_loss = 0.3562911503 + 0.3487562189 + 0.5 + 1
N2O_abs_visc_0 = lookup_property(N2O_tank_pressure[0] / 1e6, 2, 12, matrix=liq_props)
raw_N2O_line_dP[0], _ = get_pressuredrop(
    N2O_mdot[0], N2O_tank_density[0], N2O_abs_visc_0 / 1e6, N2O_K_loss, N2O_line_length, N2O_line_id
) # fixed issue passing injector area as viscosity
N2O_line_dP[0], N2O_line_v[0] = get_pressuredrop(
    N2O_mdot[0], N2O_tank_density[0], N2O_abs_visc_0 / 1e6, N2O_K_loss, N2O_line_length, N2O_line_id
) # fixed issue passing injector area as viscosity
#raw_N2O_line_dP[0], _ = get_pressuredrop(
    #N2O_mdot[0], N2O_tank_density[0], N2O_inj_a, N2O_K_loss, N2O_line_length, N2O_line_id
#)
#N2O_line_dP[0], N2O_line_v[0] = get_pressuredrop(
    #N2O_mdot[0], N2O_tank_density[0], N2O_inj_a, N2O_K_loss, N2O_line_length, N2O_line_id
#)

# Ethanol Feed Line
ethanol_line_abs_rough = 1.500124e-5  # m
ethanol_line_length = 0.2032          # m
ethanol_line_id = 0.0127              # m
ethanol_K_loss = 0.9943489899 + 0.4278688525 + 0.5 + 1
ethanol_abs_visc = 1.04 / 1000        # Pa-s

# Thrust Chamber
mdot_total[0] = N2O_mdot[0] + ethanol_mdot[0]
#chamber_pressure[0] = 1e5  # Pa #moved up to fix call in ethanol injector
of_ratio[0] = N2O_mdot[0] / ethanol_mdot[0]
dry_mass = 31.0  # kg
total_mass[0] = dry_mass + N2O_mass[0] + ethanol_mass[0]
mdot_out = 0
thrust_out = 0

phase_change_i = 0
Q = 0


# ============================================================
# Cluster Iteration
# ============================================================

for i in range(1, N - 1):
    # Update time
    t[i] = t[i - 1] + dt

    # Update phase and record when phase change occurs
    if N2O_liquid_volume[i - 1] == 0:
        phase[i] = "vapor"
    else:
        phase[i] = "liquid"

    if phase[i] == "vapor" and phase[i - 1] == "liquid":
        phase_change_i = i + 1 
        Q = 1
        props_matrix = vap_props

    # Update N2O mass flow by FML model
    mdot_SPI[i] = mSPI(N2O_CdA, N2O_inj_P[i - 1], chamber_pressure[i - 1], phase[i], "nitrous")
    mdot_SPC[i] = m_SPC(N2O_Cd, N2O_inj_a, N2O_inj_P[i - 1], N2O_tank_pressure[i - 1], chamber_pressure[i - 1], phase[i])
    voidFraction = 1
    vFracstorage[i] = voidFraction

    if phase[i] == "liquid":
        mdot_HEM[i] = m_HEMc(N2O_inj_P[i - 1], chamber_pressure[i - 1], N2O_CdA_HEM, phase[i])
        N2O_mdot[i] = (1 - voidFraction) * mdot_SPC[i] + voidFraction * mdot_HEM[i]
    else:
        mdot_HEM[i] = m_HEMc(N2O_inj_P[i - 1], chamber_pressure[i - 1], N2O_CdA_HEM, phase[i])
        N2O_mdot[i] = voidFraction * mdot_SPC[i] + (1 - voidFraction) * mdot_HEM[i]

    if N2O_mdot[i] == 0 or N2O_mdot[i] < 0 or np.isnan(N2O_mdot[i]):
        break

    # Get ethanol mass flow
    ethanol_mdot[i] = mSPI(e_CdA, ethanol_inj_P[i - 1], chamber_pressure[i - 1], "liquid", "ethanol")
    ethanol_ldot[i] = ethanol_mdot[i] / ethanol_density * 1000
    ethanol_inj_dP[i] = ethanol_inj_P[i - 1] - chamber_pressure[i - 1]

    # Update N2O mass and pressure
    N2O_mass[i] = N2O_mass[i - 1] - dt * N2O_mdot[i]
    if N2O_mass[i] < 0:
        N2O_mass[i] = 0
        ox_out = 1
        break

    if phase[i] == "vapor":
        N2O_tank_pressure[i] = N2O_tank_pressure[i - 1] / math.exp(0.8 * dt)
    elif phase[i] == "liquid":
        N2O_tank_pressure[i] = N2O_tank_pressure[0] * ((N2O_mass[i] / N2O_mass[0]) * (1 - 0.7) + 0.7)

    if phase[i] == "liquid":
        N2O_tank_density[i] = PropsSI("D", "P", N2O_tank_pressure[i], "Q", 0, "NitrousOxide")
        N2O_tank_density_V[i] = PropsSI("D", "P", N2O_tank_pressure[i], "Q", 1, "NitrousOxide")

    # Smooth out the density drop when N2O phase changes
    if phase[i] == "vapor" and phase[i - 1] == "liquid":
        den_tran = 2
    if den_tran != 0:
        N2O_tank_density[i] = PropsSI("D", "P", N2O_tank_pressure[i], "Q", 1, "NitrousOxide") * den_tran
        den_tran -= 1
        N2O_tank_density_V[i] = PropsSI("D", "P", N2O_tank_pressure[i], "Q", 1, "NitrousOxide")
    elif phase[i] == "vapor":
        N2O_tank_density[i] = PropsSI("D", "P", N2O_tank_pressure[i], "Q", 1, "NitrousOxide")
        N2O_tank_density_V[i] = PropsSI("D", "P", N2O_tank_pressure[i], "Q", 1, "NitrousOxide")

    N2O_ldot[i] = N2O_mdot[i] / N2O_tank_density[i] * 1000

    # Update N2O vapor and liquid volumes
    if phase[i] == "liquid":
        N2O_liquid_volume[i] = N2O_liquid_volume[i - 1] - (
            N2O_mdot[i] / N2O_tank_density[i]
            + (N2O_tank_density_V[i] / N2O_tank_density[i]) * ethanol_mdot[i] / ethanol_density
        ) * dt
        N2O_vapor_volume[i] = N2O_vapor_volume[i - 1] + (
            1 + N2O_tank_density_V[i] / N2O_tank_density[i]
        ) * (N2O_mdot[i] / N2O_tank_density[i] + ethanol_mdot[i] / ethanol_density) * dt
        ratio = N2O_tank_density_V[i] / N2O_tank_density[i]
        for n in range(1, 101):
            term = (ratio ** n) * N2O_mdot[i] / N2O_tank_density[i] * dt
            N2O_liquid_volume[i] -= term
            N2O_vapor_volume[i] += term
    else:
        N2O_vapor_volume[i] = N2O_vapor_volume[i - 1] + ethanol_mdot[i] / ethanol_density * dt

    if N2O_liquid_volume[i] < 0:
        N2O_liquid_volume[i] = 0

    # Update N2O COM (measured from bottom of tank)
    n2o_vol_mass = N2O_vapor_volume[i] * N2O_tank_density_V[i] + N2O_liquid_volume[i] * N2O_tank_density[i]
    N2O_COM[i] = (
        N2O_vapor_volume[i] * N2O_tank_density_V[i] * (N2O_liquid_volume[i] / A_N2O + (N2O_vapor_volume[i] / (A_N2O * 2)))
        + N2O_liquid_volume[i] * N2O_tank_density[i] * (N2O_liquid_volume[i] / A_N2O) / 2
    ) / n2o_vol_mass

    # Update ethanol mass, volume, and pressure
    ethanol_mass[i] = ethanol_mass[i - 1] - dt * ethanol_mdot[i]
    if ethanol_mass[i] < 0 or ethanol_mdot[i] == 0:
        ethanol_mass[i] = 0
        fuel_out = 1
        break
    ethanol_tank_volume[i] = ethanol_mass[i] / ethanol_density

    piston_friction_pressure = 220632.233 * 0
    n2_ullage_pressure[i] = N2O_tank_pressure[i] - piston_friction_pressure

    pistonPosition[i] = pistonPosition[i - 1] - (ethanol_tank_volume[i - 1] - ethanol_tank_volume[i]) / A_ethanol
    ethanol_COM[i] = pistonPosition[i] - (ethanol_tank_volume[i] / A_ethanol) / 2 - piston_thickness / 2

    tankCOM[i] = (
        N2O_COM[i] * n2o_vol_mass
        + pistonPosition[i] * pistonMass
        + ethanol_COM[i] * ethanol_tank_volume[i] * ethanol_density
    ) / (n2o_vol_mass + pistonMass + ethanol_tank_volume[i] * ethanol_density)

    # Update N2O absolute viscosity, line dP, velocity, injector pressure, and injector dP
    N2O_abs_visc = lookup_property(N2O_tank_pressure[i] / 1e6, 2, 12, matrix=props_matrix)
    N2O_line_dP[i], N2O_line_v[i] = get_pressuredrop(
        (N2O_mdot[i] + N2O_mdot[i - 1]) / 2,
        (N2O_tank_density[i] + PropsSI("D", "P", N2O_inj_P[i - 1], "Q", Q, "NitrousOxide")) / 2,
        N2O_abs_visc / 1e6,
        N2O_K_loss,
        N2O_line_length,
        N2O_line_id,
    )

    # N2O line dP stabilization
    N2O_line_dP[i] = (N2O_line_dP[i - 1] + N2O_line_dP[i]) / 2
    N2O_inj_P[i] = N2O_tank_pressure[i] - N2O_line_dP[i]
    
    # N2O inj P stabilization
    N2O_inj_P[i] = (N2O_inj_P[i - 1] + N2O_inj_P[i]) / 2

    # fixed repeated calculations in loop carried over from matlab sim
    #N2O_inj_dP[i] = N2O_inj_P[i - 1] - chamber_pressure[i - 1]
    #N2O_inj_stiffness[i] = N2O_inj_dP[i - 1] / chamber_pressure[i - 1]
    #N2O_inj_P[i] = (N2O_inj_P[i - 1] + N2O_inj_P[i]) / 2

    # Update ethanol line dP and injector pressure
    ethanol_line_dP[i], _ = get_pressuredrop(
        ethanol_mdot[i], ethanol_density, ethanol_abs_visc, ethanol_K_loss, ethanol_line_length, ethanol_line_id
    )
    ethanol_line_dP[i] = (ethanol_line_dP[i - 1] + ethanol_line_dP[i]) / 2
    ethanol_inj_P[i] = n2_ullage_pressure[i] - ethanol_line_dP[i]

    # Update total mass flow, OF ratio, chamber pressure, and thrust
    mdot_total[i] = N2O_mdot[i] + ethanol_mdot[i]
    if mdot_total[i] < 0.02:
        mdot_out = 1
        break
    of_ratio[i] = N2O_mdot[i] / ethanol_mdot[i]

    chamber_pressure[i], thrust[i], choke_condition[i], chamber_temp[i] = TransientThrustCurveAnalysis(
        "f_e90_sar_543.mat", chamber_pressure[i - 1], mdot_total[i], of_ratio[i]
    )

    # Grow chamber pressure slowly at start (MATLAB i < 5 corresponds to Python i < 4)
    if (i + 1) < 5:
        chamber_pressure[i] = chamber_pressure[i] * (i + 1) / 5

    # Thrust and chamber pressure stabilization
    thrust[i] = (thrust[i - 1] + thrust[i]) / 2
    chamber_pressure[i] = (chamber_pressure[i - 1] + chamber_pressure[i]) / 2

    # Calculate TWR
    total_mass[i] = dry_mass + N2O_mass[i] + ethanol_mass[i]
    TWR[i] = thrust[i] / (total_mass[i] * g)

    # If OF ratio is too low, combustion will be bad, so end sim
    if (i + 1) > 10 and of_ratio[i] < 0.12:
        ox_out = 1
        break

    manifolddelta[i] = ethanol_inj_P[i] - N2O_inj_P[i]
    impulse[i] = impulse[i - 1] + thrust[i] * dt
    ISP[i] = thrust[i] / (mdot_total[i] * g)


# ============================================================
# Plots
# ============================================================

# Find end of burn (1-based count matching MATLAB t_end)
t_end = N
for k in range(len(t) - 2, -1, -1):
    if t[k + 1] == 0:
        t_end = k + 1
    else:
        break

# Thrust Curve
graphTitle = rf"$\mathrm{{Thrust\ Curve\ for\ DC}}\ ({startPSI:.4g}\,\mathrm{{PSI}}/{temp}^\circ\mathrm{{F}})$"
newFigure(1, final_t, np.max(thrust) + 500, gridOn=1, xaxis="Time (s)", yaxis="Thrust (N)", title=graphTitle, interval=0.25, titleLat=1)
plt.plot(t[:t_end], thrust[:t_end], linewidth=2, color="r")

# Mass Curves
graphTitle = rf"$\mathrm{{Mass\ of\ Nitrous\ and\ Ethanol}}\ ({startPSI:.4g}\,\mathrm{{PSI}}/{temp}^\circ\mathrm{{F}})$"
newFigure(2, final_t, N2O_mass[0] + 0.5, gridOn=1, xaxis="Time (s)", yaxis="Mass (kg)", title=graphTitle, interval=0.25, titleLat=1)
plt.plot(t[:t_end], N2O_mass[:t_end], linewidth=2, color="g", label="Nitrous")
plt.plot(t[:t_end], ethanol_mass[:t_end], linewidth=2, color="r", label="Ethanol")
plt.legend(fontsize=12)

# Pressure Curves
graphTitle = rf"$\mathrm{{Pressure\ Curves}}\ ({startPSI:.4g}\,\mathrm{{PSI}}/{temp}^\circ\mathrm{{F}})$"
newFigure(3, final_t, N2O_tank_pressure[0] + 100000, gridOn=1, xaxis="Time (s)", yaxis="Pressure (Pa)", title=graphTitle, interval=0.25, y_min=0, titleLat=1)
plt.plot(t[:t_end - 1], N2O_tank_pressure[:t_end - 1], linewidth=2, color="g", label="Nitrous Tank")
plt.plot(t[:t_end - 1], n2_ullage_pressure[:t_end - 1], linewidth=2, color="r", label="Ethanol Tank")
plt.plot(t[:t_end - 1], chamber_pressure[:t_end - 1], linewidth=2, color="b", label="Chamber")
plt.legend(fontsize=12)

# Pressure Drop Through Lines
graphTitle = rf"$\mathrm{{Pressure\ Drop\ through\ Lines}}\ ({startPSI:.4g}\,\mathrm{{PSI}}/{temp}^\circ\mathrm{{F}})$"
newFigure(4, final_t, np.max(N2O_line_dP) + 100000, gridOn=1, xaxis="Time (s)", yaxis="Pressure (Pa)", title=graphTitle, interval=0.25, y_min=0, titleLat=1)
plt.plot(t[:t_end - 1], N2O_line_dP[:t_end - 1], linewidth=2, color="g", label="Nitrous Line")
plt.plot(t[:t_end - 1], ethanol_line_dP[:t_end - 1], linewidth=2, color="r", label="Ethanol Line")
plt.legend(fontsize=12)

plt.show()


# ============================================================
# Make Output File (outputspy.csv)
# ============================================================

thrust_lbf = thrust / 4.448

headings = [
    "Time", "Thrust (N)", "Thrust (lbf)", "N2O Mass Flow Rate (kg/s)",
    "N2O Mass (kg)", "Ethanol Mass Flow Rate (kg/s)", "Ethanol Mass (kg)",
    "TWR", "OFR", "N2O Pressure (psi)", "Ethanol Pressure (psi)",
    "Chamber Pressure (psi)", "Nitrous COM (m)", "Ethanol COM (m)",
    "Tank COM (m)", "Nitrous Phase", "Impulse (N s)", "Specific Impulse (s)",
    "N2O Volumetric Flow Rate (l/s)", "Ethanol Volumetric Flow Rate (l/s)",
    "Choke Condition", "Ethanol Concentration", "N2O Inj Area (m^2)",
    "Ethanol Inj Area (m^2)", "HEM Cd", "SPC Cd", "Ethanol Cd", "Temp (F)",
]

df_out = pd.DataFrame({
    headings[0]: t[:t_end],
    headings[1]: thrust[:t_end],
    headings[2]: thrust_lbf[:t_end],
    headings[3]: N2O_mdot[:t_end],
    headings[4]: N2O_mass[:t_end],
    headings[5]: ethanol_mdot[:t_end],
    headings[6]: ethanol_mass[:t_end],
    headings[7]: TWR[:t_end],
    headings[8]: of_ratio[:t_end],
    headings[9]: N2O_tank_pressure[:t_end] / pa2psi,
    headings[10]: n2_ullage_pressure[:t_end] / pa2psi,
    headings[11]: chamber_pressure[:t_end] / pa2psi,
    headings[12]: N2O_COM[:t_end],
    headings[13]: ethanol_COM[:t_end],
    headings[14]: tankCOM[:t_end],
    headings[15]: phase[:t_end],
    headings[16]: impulse[:t_end],
    headings[17]: ISP[:t_end],
    headings[18]: N2O_ldot[:t_end],
    headings[19]: ethanol_ldot[:t_end],
    headings[20]: choke_condition[:t_end],
})

scalar_names = headings[21:]
scalar_values = [ethanol_conc, N2O_inj_a, e_inj_a, N2O_Cd_HEM, N2O_Cd, e_Cd, temp]
for col_name, val in zip(scalar_names, scalar_values):
    col = np.full(t_end, np.nan)
    col[0] = val
    df_out[col_name] = col

df_out.to_csv("outputspy.csv", index=False)