"""Budget system: rough estimates (INR) for activities, food, local transport and the stay.

Costs are tuned for India and scaled by a destination price level. They are estimates
only and do not include travel TO the destination."""
from math import ceil

# Typical spend per person (INR, India price level) by place category
COST_PER_PERSON = {
    "restaurant": 450, "cafe": 250, "fast_food": 200, "food_court": 250, "ice_cream": 100,
    "bar": 600, "pub": 600, "nightclub": 900,
    "museum": 100, "gallery": 100, "aquarium": 400, "zoo": 150, "theme_park": 1200,
    "water_park": 900, "attraction": 150, "castle": 50, "fort": 50, "palace": 100,
    "monument": 20, "memorial": 0, "ruins": 20, "archaeological_site": 50, "tomb": 20,
    "city_gate": 0, "landmark": 30, "park": 0, "garden": 30, "nature_reserve": 100,
    "viewpoint": 0, "beach": 0, "peak": 0, "waterfall": 30, "camp_site": 300,
    "sports_centre": 300, "stadium": 100, "mall": 300, "market": 300, "marketplace": 300,
    "department_store": 400, "cinema": 250, "theatre": 300, "arts_centre": 100,
    "place_of_worship": 20, "artwork": 0,
}
DEFAULT_COST = 100
STYLE_MULTIPLIER = {"Budget": 0.7, "Luxury": 1.8}

SPEED_KMH = {"Car": 28, "Bike": 25, "Public transport": 16, "Walking": 4.5}
ROAD_FACTOR = 1.35  # straight-line distance -> typical road distance

# Rough price level compared with India (= 1.0). Editable in the app.
COUNTRY_PRICE_LEVEL = {
    "india": 1.0, "nepal": 0.9, "vietnam": 1.0, "indonesia": 1.2, "sri lanka": 1.2, "thailand": 1.4,
    "malaysia": 1.6, "turkey": 1.5, "mexico": 1.8, "uae": 4.0, "united arab emirates": 4.0,
    "japan": 4.0, "spain": 4.5, "italy": 5.0, "singapore": 5.0, "france": 5.5, "germany": 5.5,
    "australia": 6.0, "united kingdom": 6.0, "uk": 6.0, "united states": 7.0, "usa": 7.0,
    "switzerland": 9.0,
}

# Nightly stay estimates (INR at India price level)
STAY_LEVELS = {
    "Hostel (per bed)": {"per": "person", "cost": 700},
    "Budget hotel": {"per": "room", "cost": 1800},
    "Mid-range hotel": {"per": "room", "cost": 4000},
    "Premium hotel": {"per": "room", "cost": 9000},
}


def price_level_for(country):
    """Price multiplier for a country name (1.0 if blank, 2.5 if we don't know it)."""
    name = (country or "").strip().lower()
    if not name:
        return 1.0
    return COUNTRY_PRICE_LEVEL.get(name, 2.5)


def activity_cost_pp(category, style="Balanced", price_level=1.0):
    """Estimated cost per person for one stop."""
    return round(COST_PER_PERSON.get(category, DEFAULT_COST) * STYLE_MULTIPLIER.get(style, 1.0) * price_level)


def road_km(straight_km):
    return straight_km * ROAD_FACTOR


def travel_minutes(km_by_road, mode="Car"):
    return round(km_by_road / SPEED_KMH.get(mode, 28) * 60)


def transport_cost(km_by_road, mode="Car", people=1, price_level=1.0):
    """Total local transport cost for the whole group over one leg."""
    people = max(1, int(people))
    if mode == "Car":        # a cab fits 4
        cost = 14 * km_by_road * ceil(people / 4)
    elif mode == "Bike":     # a rented bike fits 2
        cost = 5 * km_by_road * ceil(people / 2)
    elif mode == "Public transport":
        cost = max(10, 3 * km_by_road) * people
    else:                    # walking
        return 0.0
    return cost * price_level


def stay_cost(level, nights, people, price_level=1.0):
    """Estimated total for the stay: rooms hold 2 people, hostel beds are per person."""
    info = STAY_LEVELS.get(level)
    if not info or nights <= 0:
        return 0
    units = max(1, int(people)) if info["per"] == "person" else ceil(max(1, int(people)) / 2)
    return round(info["cost"] * units * nights * price_level)


def daily_budget_pp(budget, people, days):
    """How much each person can spend per day."""
    if not budget:
        return None
    return budget / max(1, people) / max(1, days)


def build_summary(activity_total, transport_total, budget, people, days, stay_total=0):
    people = max(1, int(people))
    total = round(activity_total + transport_total + stay_total)
    return {
        "people": people,
        "days": days,
        "budget": budget,
        "activity_cost": round(activity_total),
        "transport_cost": round(transport_total),
        "stay_cost": round(stay_total),
        "total": total,
        "per_person": round(total / people),
        "remaining": round(budget - total) if budget else None,
        "within_budget": (total <= budget) if budget else None,
        "daily_budget_per_person": round(daily_budget_pp(budget, people, days) or 0),
    }
