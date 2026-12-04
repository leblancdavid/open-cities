"""Conservative OSM area semantics shared by ingestion and scenery planning."""


def scenery_kind(tags):
    if tags.get("building") not in (None, "no"):
        return None
    if tags.get("amenity") == "parking":
        if tags.get("parking", "surface") != "surface" or tags.get("location") in ("underground", "roof"):
            return None
        if tags.get("layer", "0") != "0":
            return None
        return "parking"
    if tags.get("leisure") in ("park", "garden"):
        return "park"
    if tags.get("landuse") in ("grass", "meadow", "village_green"):
        return "grass"
    if tags.get("natural") in ("wood", "scrub") or tags.get("landuse") == "forest":
        return "woodland"
    if tags.get("highway") == "pedestrian" and tags.get("area") == "yes":
        return "plaza"
    return None
