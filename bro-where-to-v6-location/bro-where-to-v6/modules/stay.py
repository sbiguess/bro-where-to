"""Find places to stay near the destination, with rough nightly prices."""
from modules.places import english_name, run_overpass
from modules.routes import google_maps_url
from modules.scoring import haversine_km

STAR_ROOM_PRICE = {1: 1500, 2: 2200, 3: 3800, 4: 7500, 5: 14000}  # INR per room-night, India level
KIND_PRICE = {"hostel": 700, "guest_house": 1500, "motel": 1800, "apartment": 3000, "hotel": 2500}


def level_of(kind, price):
    if kind == "hostel":
        return "Hostel (per bed)"
    if price <= 2500:
        return "Budget hotel"
    if price <= 5500:
        return "Mid-range hotel"
    return "Premium hotel"


def estimate_price(kind, stars=None):
    """INR per room-night (per bed for hostels) at India price level."""
    try:
        stars_int = int(float(str(stars).split()[0].replace("S", "")))
    except (TypeError, ValueError):
        stars_int = None
    if stars_int in STAR_ROOM_PRICE and kind != "hostel":
        return STAR_ROOM_PRICE[stars_int]
    return KIND_PRICE.get(kind, 2500)


def find_stays(lat, lon, radius=5000, price_level=1.0, limit=30):
    query = (
        f'[out:json][timeout:30];nwr["tourism"~"^(hotel|hostel|guest_house|motel|apartment)$"]["name"]'
        f"(around:{radius},{lat},{lon});out center {limit};"
    )
    stays, seen = [], set()
    for element in run_overpass(query):
        tags = element.get("tags", {})
        name = english_name(tags)
        e_lat = element.get("lat") or element.get("center", {}).get("lat")
        e_lon = element.get("lon") or element.get("center", {}).get("lon")
        if not name or e_lat is None or e_lon is None or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        kind = tags.get("tourism", "hotel")
        price = round(estimate_price(kind, tags.get("stars")) * price_level)
        stays.append({
            "name": name, "kind": kind.replace("_", " "), "stars": tags.get("stars"),
            "level": level_of(kind, estimate_price(kind, tags.get("stars"))),
            "est_price": price, "per": "bed" if kind == "hostel" else "room",
            "lat": float(e_lat), "lon": float(e_lon),
            "distance_km": round(haversine_km(lat, lon, float(e_lat), float(e_lon)), 1),
            "website": tags.get("website") or tags.get("contact:website"),
            "google_maps_url": google_maps_url(name, float(e_lat), float(e_lon)),
        })
    return sorted(stays, key=lambda s: s["distance_km"])
