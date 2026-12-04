from modules.preferences import apply_food_preferences, apply_profile, max_leg_km, pace_for

PLACES = [
    {"name": "Veg Bhavan", "category": "restaurant", "diet_vegetarian": "only", "cuisine": "south_indian"},
    {"name": "Steak House", "category": "restaurant", "diet_vegetarian": "no"},
    {"name": "Plain Diner", "category": "restaurant"},
    {"name": "Vegan Cafe", "category": "cafe", "diet_vegan": "yes"},
    {"name": "Hill Peak", "category": "peak"},
    {"name": "Night Club", "category": "nightclub"},
    {"name": "Kids Zoo", "category": "zoo"},
    {"name": "Old Stairs Fort", "category": "fort", "wheelchair": "no"},
    {"name": "Ramp Museum", "category": "museum", "wheelchair": "yes"},
]


def names(places):
    return [p["name"] for p in places]


def test_vegetarian_drops_tagged_no_and_boosts_matches():
    out = {p["name"]: p for p in apply_food_preferences(PLACES, ["Vegetarian"])}
    assert "Steak House" not in out
    assert out["Veg Bhavan"]["pref_bonus"] > out["Plain Diner"]["pref_bonus"] == 0
    assert out["Vegan Cafe"]["pref_bonus"] > 0          # vegan counts as vegetarian
    assert "vegetarian-friendly" in out["Veg Bhavan"]["labels"]


def test_cuisine_match_boost():
    out = {p["name"]: p for p in apply_food_preferences(PLACES, [], ["South Indian"])}
    assert out["Veg Bhavan"]["pref_bonus"] > 0 and out["Plain Diner"]["pref_bonus"] == 0


def test_kids_profile_removes_nightlife_and_boosts_zoo():
    out = {p["name"]: p for p in apply_profile(PLACES, ["Kids"])}
    assert "Night Club" not in out and out["Kids Zoo"]["pref_bonus"] > 0


def test_seniors_and_limited_mobility_remove_hard_places():
    assert "Hill Peak" not in names(apply_profile(PLACES, ["Senior citizens"]))
    out = {p["name"]: p for p in apply_profile(PLACES, ["Limited mobility"])}
    assert "Old Stairs Fort" not in out and "Hill Peak" not in out
    assert out["Ramp Museum"]["pref_bonus"] > 0 and "step-free access" in out["Ramp Museum"]["labels"]


def test_no_profile_changes_nothing():
    assert names(apply_profile(PLACES, [])) == names(PLACES)


def test_pace_and_leg_limits():
    assert pace_for(["Kids"], "Packed") == "Relaxed" and pace_for([], "Packed") == "Packed"
    assert pace_for(["Kids"], "Luxury") == "Luxury"
    assert max_leg_km(["Senior citizens"]) == 8 and max_leg_km(["Kids"]) == 12 and max_leg_km([]) is None
