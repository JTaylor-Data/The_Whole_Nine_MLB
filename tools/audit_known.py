"""Gaps in the source audit (tools/audit_stale_numbers.py) that were looked at and accepted. Any other
audit line is a problem: tests/test_sources.py fails on it and the nightly run emails it."""

KNOWN = {
    2015: ["batters faced: official 183,628, stored 183,602"],
    2016: ["batters faced: official 184,580, stored 184,548", "Stuff+: scores cover 92% of pitches"],
    2017: ["oaa: 1 of 534 differ, largest gap 2; 0 missing; 0 no longer listed",
           "batters faced: official 185,295, stored 185,261"],
    2018: ["batters faced: official 185,139, stored 185,111"],
    2019: ["sprint_speed: 0 of 601 differ; 0 missing; 1 no longer listed"],
    2022: ["batters faced: official 182,052, stored 182,051"],
    2025: ["oaa: 1 of 568 differ, largest gap 2; 0 missing; 0 no longer listed"],
    2026: ["Deception+: scores cover 74% of pitches"],  # model to-do
}


def unexpected(output):
    """The indented audit lines that are not accepted gaps, as "season: line". Lines under the table
    check (no season) are never accepted."""
    found, section = [], None
    for line in output.splitlines():
        if line and not line.startswith((" ", "\n")) and not line.endswith("."):
            section = line.strip()
        elif line.startswith("  "):
            season = int(section) if section and section.isdigit() else None
            if line.strip() not in KNOWN.get(season, []):
                found.append(f"{section}: {line.strip()}")
    return found
