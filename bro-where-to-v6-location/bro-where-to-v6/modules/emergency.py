"""Nearby hospitals, pharmacies, police, fire stations and ATMs, plus emergency numbers."""
from modules.places import english_name, run_overpass
from modules.routes import google_maps_url
from modules.scoring import haversine_km

KINDS = ["hospital", "clinic", "pharmacy", "police", "fire_station", "atm"]
LABELS = {"hospital": "Hospital", "clinic": "Clinic", "pharmacy": "Pharmacy",
          "police": "Police station", "fire_station": "Fire station", "atm": "ATM"}


def find_emergency_places(lat, lon, radius=5000, per_kind=6):
    blocks = [
        f'(nwr["amenity"="{kind}"](around:{radius},{lat},{lon}););out center {per_kind * 3};' for kind in KINDS
    ]
    found = []
    for element in run_overpass("[out:json][timeout:40];" + "".join(blocks)):
        tags = element.get("tags", {})
        kind = tags.get("amenity")
        e_lat = element.get("lat") or element.get("center", {}).get("lat")
        e_lon = element.get("lon") or element.get("center", {}).get("lon")
        if kind not in LABELS or e_lat is None or e_lon is None:
            continue
        name = english_name(tags) or tags.get("operator") or tags.get("brand") or LABELS[kind]
        found.append({
            "name": name, "kind": kind, "label": LABELS[kind],
            "phone": tags.get("phone") or tags.get("contact:phone"),
            "lat": float(e_lat), "lon": float(e_lon),
            "distance_km": round(haversine_km(lat, lon, float(e_lat), float(e_lon)), 1),
            "google_maps_url": google_maps_url(name, float(e_lat), float(e_lon)),
        })
    found.sort(key=lambda x: x["distance_km"])
    counts, result = {}, []
    for item in found:  # nearest few of each kind
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
        if counts[item["kind"]] <= per_kind:
            result.append(item)
    return result


def emergency_numbers(country):
    if "india" in (country or "").strip().lower():
        return [("All emergencies", "112"), ("Police", "100"), ("Fire", "101"), ("Ambulance", "102 / 108")]
    return [("Emergency", "Look up the local emergency number before you travel (112 works in many countries)")]
