"""Court surface for each tournament. ESPN does not say, so this table does.

Keys are ESPN tournament ids, which stay the same from year to year. A tournament that changed surface lists the years.
Anything in neither table is a hard court. Tournaments whose surface is not confirmed are left out of court splits.
`python -m tennis.build --check` compares the table with the surfaces written down by the Match Charting Project.
"""
CLAY = {172, 414, 413, 303, 41, 319, 343, 42, 228, 338, 306, 299, 237, 231, 304, 12, 7, 28, 145, 396, 22, 254, 375, 400, 525,
        620, 350, 524, 378, 1032, 224, 203, 369, 452, 439, 770, 896, 1002, 874, 518, 942, 386, 15, 871, 873, 870, 864, 897, 867,
        247, 704, 388, 748, 11, 389, 356, 974, 995, 947, 949, 796, 966, 331, 499, 599, 442, 1019, 1020, 749, 372, 26, 376, 409,
        455, 53, 1017, 1038, 1033, 1065, 1064, 948, 1016, 944, 1061, 779, 781, 368, 1040, 1072, 554, 773, 772, 775, 776, 975,
        1008, 769, 794, 360, 238, 1, 706, 767, 782, 780, 1006, 1007, 906, 869, 899, 998, 976, 1012, 1013, 483, 710}
GRASS = {188, 444, 415, 939, 227, 129, 27, 635, 866, 637, 636, 394, 390, 397, 117, 250, 234, 305, 420, 1015, 872, 18, 1018, 997}
# (tournament, first year, last year): surface
CHANGED = {(49, 0, 2014): "Clay", (49, 2015, 9999): "Grass", (401, 0, 2020): "Clay", (192, 0, 2016): "Clay", (192, 2020, 9999): "Clay",
           (774, 0, 2022): "Clay", (900, 2024, 9999): "Clay", (377, 2016, 9999): "Clay", (449, 2018, 9999): "Clay",
           (379, 2015, 9999): "Clay", (443, 0, 2019): "Grass", (771, 2024, 2024): "Clay", (199, 2026, 9999): "Clay",
           (6, 0, 2013): "Clay", (216, 0, 2013): "Clay", (353, 0, 2013): "Clay", (783, 0, 9999): "Clay"}
UNSURE = {164, 786, 1071, 1073, 1077, 1078, 1079, 1058, 1062, 1081, 1037, 1066, 1080, 1084, 1027, 1034, 1023, 1076}


def surface(event_id):
    """'Hard', 'Clay' or 'Grass' for an ESPN event id such as '189-2026', or None when not confirmed."""
    tid, year = (int(x) for x in event_id.split("-"))
    if tid in UNSURE:
        return None
    for (t, first, last), s in CHANGED.items():
        if t == tid and first <= year <= last:
            return s
    return "Clay" if tid in CLAY else "Grass" if tid in GRASS else "Hard"
