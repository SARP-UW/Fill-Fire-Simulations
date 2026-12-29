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

def get_pressuredrop(mdot, rho, mu, K_total, tubeLength, tubeID, epsilon=0.015):
    # mdot - mass flow rate (kg/s)
    # rho  - density (kg/m^3)
    # mu   - absolute viscosity (Pa * s)
    # K_total - total K value of fittings and valves
    # epsilon - absolute pipe roughness (mm)

    d = tubeID * 1000  # inner diameter of pipe (mm), FIXED FROM MATLAB VERSION OF SIM, which was in km
    D = tubeID         # inner diameter of pipe (m)
    L = tubeLength     # length of piping (m)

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

def mSPI(CdA, P_inj_inlet, P_chamber, phase, fluid, rho_ethanol=789.45):
    #P_chamber is in Pa
    Q = 1 if phase == "vapor" else 0
    if fluid == "ethanol":
        rho_inlet = rho_ethanol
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
    c_star_factor=0.9,
    thrust_coeff_factor=0.95,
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
    P_c_new = (c_star_new * c_star_factor) * m_dot / A_t

    M_e_new = _interp2_matlab(M_e, of_index, P_c_index)
    a_e_new = _interp2_matlab(a_e, of_index, P_c_index)
    P_e_new = _interp2_matlab(P_e, of_index, P_c_index)
    P_t_new = _interp2_matlab(P_t, of_index, P_c_index)
    gamma_e_new = _interp2_matlab(gamma_e, of_index, P_c_index)
    gamma_t_new = _interp2_matlab(gamma_t, of_index, P_c_index)
    T_c_new = _interp2_matlab(T_c, of_index, P_c_index)

    v_e_new = M_e_new * a_e_new * c_star_factor * thrust_coeff_factor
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