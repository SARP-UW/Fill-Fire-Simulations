import numpy as np
import CoolProp as cp
from pathlib import Path
from functools import lru_cache

def get_K_fitting(fitting_type, Re, D):
    # Use Darby 3K method to find minor losses due to fittings
    match fitting_type:
        case "elbow_90_threaded_standard":
            K_1 = 800
            K_i = 0.14
            K_d = 4.0
        case "elbow_90_threaded_longradius":
            K_1 = 800
            K_i = 0.071
            K_d = 4.2
        case "elbow_45_threaded_standard":
            K_1 = 500
            K_i = 0.071
            K_d = 4.2
        case "t_run_through_threaded":
            K_1 = 500
            K_i = 0.274
            K_d = 4.0
        case "t_elbow_threaded":
            K_1 = 200
            K_i = 0.091
            K_d = 4.0
        case "cross_run_threaded":
            # approximate as two tee's
            return 2 * get_K_fitting("t_run_through_threaded", Re, D)
        case "ball_valve":
            K_1 = 300
            K_i = 0.017
            K_d = 3.5
        case "none":
            return 0
        case _:
            if isinstance(fitting_type, str):
                if fitting_type.startswith("contraction"):
                    s = fitting_type.split("_")
                    beta = float(s[2])/float(s[1])

                    K = (1 - (beta**2))**2
                    return K
                
                elif fitting_type.startswith("expansion"):
                    s = fitting_type.split("_")
                    beta = float(s[2])/float(s[1])

                    K = 0.5 * (1 - (beta**2))**2
                    return K

                elif fitting_type.startswith("Cv"):
                    s = fitting_type.split("=")
                    Cv = float(s[1])
                    D_mm = D * 1000          # convert meters → mm first

                    K = 0.002148 * D_mm**4 / Cv**2
                    return K
                elif fitting_type.startswith("K="):
                    s = fitting_type.split("=")
                    return float(s[1])
                else:
                    raise ValueError(f"Unknown fitting type: {fitting_type}")

    D_in = D * 39.37 # K values given in inches
    K = (K_1 / Re) + K_i * (1 + K_d / D_in**(0.3))
    return K

def get_friction_factor(D, epsilon, Re):
    d = D * 1000 # m -> mm

    if Re < 2100:
        # laminar region
        return 64 / Re
    elif Re > 4000:
        # Calculate f with Serghide explicit approximation
        A = -2 * np.log10( (epsilon / (3.7 * d)) + (12 / Re) )
        B = -2 * np.log10( (epsilon / (3.7 * d)) + ((2.51 * A) / Re) )
        C = -2 * np.log10( (epsilon / (3.7 * d)) + ((2.51 * B) / Re) )
        return (A - ( ((B - A)**2) / (C - (2 * B) + A)))**(-2)
    elif 2100 < Re < 4000:
        # interpolate
        f_lam = 64 / Re

        A = -2 * np.log10( (epsilon / (3.7 * d)) + (12 / Re) )
        B = -2 * np.log10( (epsilon / (3.7 * d)) + ((2.51 * A) / Re) )
        C = -2 * np.log10( (epsilon / (3.7 * d)) + ((2.51 * B) / Re) )
        f_turb = (A - ( ((B - A)**2) / (C - (2 * B) + A)))**(-2)
        
        return (f_lam + (Re - 2100) * (f_turb - f_lam) / (4000 - 2100))
    else:
        print(f"Re = {Re}")
        raise ValueError("Invalid Reynolds Number")

def get_dP(v, rho, mu, D, L, epsilon, fittings):
    """Pressure drop for a single pipe segment at inlet velocity v."""
    Re = rho * D * v / mu
    f = get_friction_factor(D, epsilon, Re)
 
    K_total = 0
    for fitting in fittings:
        K_total += get_K_fitting(fitting, Re, D)
 
    dP = (rho * v**2) / 2 * ((f * L / D) + K_total)
    return dP, f
 
def get_dP_total(v1, rho, mu, segments):
    """
    Total pressure drop across all pipe segments in series, given the inlet
    velocity v1 in the first segment.
 
    Continuity relates velocities between segments:
        v_n = v1 * (A1 / A_n)
 
    Each segment is a dict with keys:
        D        : inner diameter (m)
        L        : length (m)
        epsilon  : roughness (mm)
        fittings : list of fitting type strings
 
    Returns the summed dP and the friction factor of the first segment.
    """
    A1 = (np.pi / 4) * segments[0]["D"]**2 # m2
 
    dP_total = 0
    f_seg1 = None
 
    for n, segment in enumerate(segments):
        A_n = (np.pi / 4) * segment["D"]**2
        v_n = v1 * (A1 / A_n)
 
        dP_n, f_n = get_dP(v_n, rho, mu, segment["D"], segment["L"],
                               segment["epsilon"], segment["fittings"])
        dP_total += dP_n
 
        if n == 0:
            f_seg1 = f_n  # return friction factor of the first (reference) segment
 
    return dP_total, f_seg1

def solve_velocity(dP_target, rho, mu, segments, v_low, v_high, tolerance, max_iterations):
    """
    Use a measured dP to find the line velocity in the first segment. 
    Guesses velocities, calculated a guess for dP, and adjusts until convergence on measured dP.
 
    Uses bisection: bracket the answer between v_low and v_high, then repeatedly
    halve the interval until the predicted dP is within `tolerance` Pa of the
    measured value.
    """
 
    # Evaluate dP at both ends of the bracket
    dP_low, _ = get_dP_total(v_low,  rho, mu, segments)
    dP_high, _ = get_dP_total(v_high, rho, mu, segments)
 
    # Sanity check: the measured dP must sit between the two bracket values
    if dP_target < dP_low:
        raise ValueError(
            f"dP_target ({dP_target:.1f} Pa) is below dP at v_low={v_low} m/s "
        )
    if dP_target > dP_high:
        raise ValueError(
            f"dP_target ({dP_target:.1f} Pa) is above dP at v_high={v_high} m/s "
        )
 
    # --- Bisection loop ---
    for iteration in range(max_iterations):
 
        v_mid = (v_low + v_high) / 2.0 # midpoint velocity
        dP_mid, f_mid = get_dP_total(v_mid, rho, mu, segments)
 
        error = dP_target - dP_mid # positive -> need more velocity
 
        # check for convergence
        if abs(error) < tolerance:
            return v_mid, f_mid
 
        # adjust search range
        if error > 0:
            v_low = v_mid   # predicted dP too low -> need higher velocity
        else:
            v_high = v_mid  # predicted dP too high -> need lower velocity
 
    # If does not converge converging, warn but return best estimate
    print(f" Warning: bisection did not converge within {max_iterations} iterations. ")
    print(f"Final error = {error:.2f} Pa")
    return v_mid, f_mid


@lru_cache(maxsize=1)
def _load_n2o_sat_properties():
    """
    Loads and caches saturated N2O properties.

    Returns
    -------
    pressure_data : ndarray
        Saturation pressure in MPa.
    viscosity_data : ndarray
        Saturated liquid dynamic viscosity in Pa*s.
    """

    file_path = Path(__file__).parent / "nitrousoxide_sat_properties.txt"

    # Read properties table, skipping header
    data = np.loadtxt(file_path, skiprows=1)

    pressure_data = data[:, 1]       # Column 2: Pressure (MPa)
    viscosity_data = data[:, 11]     # Column 12: Liquid viscosity (Pa*s)

    return pressure_data, viscosity_data


def n2o_liquid_viscosity(pressure_Pa):
    """
    Returns saturated liquid N2O dynamic viscosity at a given pressure.

    Parameters
    ----------
    pressure_Pa : float
        Saturation pressure in MPa.

    Returns
    -------
    viscosity : float
        Dynamic viscosity in Pa*s.
    """
    pressure_MPa = pressure_Pa / (10**6)

    # Retrieve cached properties data
    pressure_data, viscosity_data = _load_n2o_sat_properties()

    # Check that requested pressure is within table limits
    if not pressure_data.min() <= pressure_MPa <= pressure_data.max():
        raise ValueError(
            f"Pressure {pressure_MPa} MPa is outside the properties "
            f"table range ({pressure_data.min()}–{pressure_data.max()} MPa)."
        )

    # Interpolate viscosity at requested pressure
    viscosity = np.interp(
        pressure_MPa,
        pressure_data,
        viscosity_data
    )

    return viscosity