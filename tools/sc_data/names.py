"""Hospital names as people write them, from the all-capitals names in the federal files.

pretty("MCLEOD MEDICAL CENTER - DILLON") gives "McLeod Medical Center - Dillon". Shared by the map and the funding chart.
The four tables hold the South Carolina names that the general rule gets wrong; another state adds its own.
"""
ACRONYMS = {"MUSC", "SC", "VA", "LTACH", "AMG", "NH", "II", "III", "LLC", "PSYCH", "HOSP"}
LOWER = {"OF", "AND", "FOR", "AN", "THE"}
CASED = {"ANMED": "AnMed", "KERSHAWHEALTH": "KershawHealth"}
SMALL_WORDS = {"HOSP": "Hosp", "PSYCH": "Psych"}


def pretty(name):
    out = []
    for w in name.split():
        parts = []
        for p in w.split("-"):
            core = p.strip(",.")
            if core.upper() in CASED:
                parts.append(p.replace(core, CASED[core.upper()]))
            elif core.upper().startswith("MC") and len(core) > 3:
                parts.append(p.replace(core, "Mc" + core[2:].capitalize()))
            elif core.upper() in ACRONYMS:
                parts.append(p.upper() if core.upper() not in SMALL_WORDS else p.capitalize())
            elif core.upper() in LOWER and out:
                parts.append(p.lower())
            else:
                parts.append(p.capitalize())
        out.append("-".join(parts))
    return " ".join(out)
