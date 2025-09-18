"""Signal catalogue of the compressed-air unit (MetroPT-3 names and units)."""

from __future__ import annotations

ANALOG = {
    "TP2": "bar",
    "TP3": "bar",
    "H1": "bar",
    "DV_pressure": "bar",
    "Reservoirs": "bar",
    "Oil_temperature": "degC",
    "Motor_current": "A",
}

DIGITAL = [
    "COMP",
    "DV_eletric",
    "Towers",
    "MPG",
    "LPS",
    "Pressure_switch",
    "Oil_level",
    "Caudal_impulses",
]

ALL_SIGNALS = list(ANALOG) + DIGITAL

DESCRIPTIONS = {
    "TP2": "Pressure on the compressor",
    "TP3": "Pressure at the pneumatic panel",
    "H1": "Pressure drop when the cyclonic separator filter discharges",
    "DV_pressure": "Pressure drop when the air-dryer towers discharge (zero when loaded)",
    "Reservoirs": "Downstream reservoir pressure",
    "Oil_temperature": "Compressor oil temperature",
    "Motor_current": "Current of one motor phase",
    "COMP": "Air intake valve signal (active when not taking in air)",
    "DV_eletric": "Outlet valve control signal (active when loaded)",
    "Towers": "Which drying tower is active",
    "MPG": "Start under load when pressure falls below 8.2 bar",
    "LPS": "Low pressure switch (below 7 bar)",
    "Pressure_switch": "Discharge detected in the drying towers",
    "Oil_level": "Oil level switch (active when low)",
    "Caudal_impulses": "Air flow pulse counter output",
}

# Short keys keep each aggregated message within two 0.5 KB metering blocks.
SHORT = {
    "TP2": "tp2",
    "TP3": "tp3",
    "H1": "h1",
    "DV_pressure": "dvp",
    "Reservoirs": "res",
    "Oil_temperature": "oil",
    "Motor_current": "cur",
    "COMP": "comp",
    "DV_eletric": "dve",
    "Towers": "tow",
    "MPG": "mpg",
    "LPS": "lps",
    "Pressure_switch": "psw",
    "Oil_level": "olv",
    "Caudal_impulses": "cau",
}
LONG = {v: k for k, v in SHORT.items()}
