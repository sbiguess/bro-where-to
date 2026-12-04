"""Food preferences and traveller profiles (kids, seniors, limited mobility)."""
from modules.scoring import FOOD_CATEGORIES, NIGHT_CATEGORIES

DIETS = ["Vegetarian", "Vegan", "Halal"]
CUISINE_OPTIONS = {
    "Indian": ("indian", "regional", "south_indian", "north_indian"),
    "South Indian": ("south_indian", "dosa", "idli"),
    "North Indian": ("north_indian", "punjabi", "mughlai"),
    "Chinese": ("chinese", "asian"),
    "Italian": ("italian", "pizza", "pasta"),
    "Seafood": ("seafood", "fish"),
    "Cafe & bakery": ("coffee_shop", "cafe", "bakery", "dessert", "cake"),
    "Street & fast food": ("burger", "sandwich", "street_food", "fast_food", "kebab"),
}
PROFILES = ["Kids", "Senior citizens", "Limited mobility"]

KID_FRIENDLY = {"park", "garden", "zoo", "aquarium", "theme_park", "water_park", "ice_cream", "museum", "beach"}
HARD_ACCESS = {"peak", "camp_site", "waterfall"}


def _diet_value(place, diet):
    return (place.get(f"diet_{diet}") or "").lower()


def _diet_state(place, diet):
    """'yes' / 'only' / 'no' / '' (untagged). Vegan places also count as vegetarian."""
    value = _diet_value(place, diet)
    if diet == "vegetarian" and not value and _diet_value(place, "vegan") in ("yes", "only"):
        return "yes"
    return value


def apply_food_preferences(places, diets=(), cuisines=()):
    """Boost food places that match the chosen diets/cuisines and drop ones tagged as unsuitable.
    OSM only tags some places, so untagged ones stay (and the app reminds users to confirm)."""
    diets = [d.lower() for d in diets]
    wanted = [CUISINE_OPTIONS[c] for c in cuisines if c in CUISINE_OPTIONS]
    result = []
    for place in places:
        item = dict(place)
        if item.get("category") in FOOD_CATEGORIES:
            bonus, labels, excluded = 0, [], False
            for diet in diets:
                state = _diet_state(item, diet)
                if state == "no":
                    excluded = True
                elif state in ("yes", "only"):
                    bonus += 10 if state == "only" else 8
                    labels.append(f"{diet}-friendly")
            cuisine = (item.get("cuisine") or "").lower()
            if wanted and any(key in cuisine for keys in wanted for key in keys):
                bonus += 6
                labels.append("your cuisine")
            if excluded:
                continue
            item["pref_bonus"] = bonus
            item["labels"] = labels
        result.append(item)
    return result


def apply_profile(places, profile=()):
    """Filter and boost places for the people travelling."""
    profile = set(profile)
    if not profile:
        return [dict(p) for p in places]
    result = []
    for place in places:
        item = dict(place)
        category = item.get("category", "")
        wheelchair = (item.get("wheelchair") or "").lower()
        bonus = item.get("pref_bonus", 0)
        if "Kids" in profile:
            if category in NIGHT_CATEGORIES:
                continue
            if category in KID_FRIENDLY:
                bonus += 6
        if "Senior citizens" in profile:
            if category in HARD_ACCESS | NIGHT_CATEGORIES:
                continue
            if category in ("garden", "park", "museum", "place_of_worship"):
                bonus += 3
        if "Limited mobility" in profile:
            if category in HARD_ACCESS or wheelchair == "no":
                continue
            if wheelchair in ("yes", "designated"):
                bonus += 8
                item["labels"] = item.get("labels", []) + ["step-free access"]
            elif wheelchair == "limited":
                bonus += 3
        item["pref_bonus"] = bonus
        result.append(item)
    return result


def pace_for(profile, style):
    """Kids, seniors and limited mobility all get a relaxed pace."""
    if profile and style in ("Balanced", "Packed"):
        return "Relaxed"
    return style


def max_leg_km(profile):
    """Longest hop between two stops that suits the group (None = no limit)."""
    profile = set(profile)
    if profile & {"Senior citizens", "Limited mobility"}:
        return 8
    if "Kids" in profile:
        return 12
    return None


def profile_notes(profile, diets=()):
    notes = []
    if "Kids" in profile:
        notes.append("Travelling with kids: relaxed pace, kid-friendly stops, no nightlife.")
    if "Senior citizens" in profile:
        notes.append("Travelling with seniors: short hops between stops and no hard hikes.")
    if "Limited mobility" in profile:
        notes.append("Limited mobility: places tagged as not wheelchair-accessible are left out. "
                     "OpenStreetMap access data is incomplete, so call ahead to confirm.")
    if diets:
        notes.append("Food: OpenStreetMap only tags some restaurants as " + "/".join(d.lower() for d in diets)
                     + ". Always confirm with the restaurant.")
    return notes
