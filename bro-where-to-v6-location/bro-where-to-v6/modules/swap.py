"""Change an existing itinerary: swap one stop, shuffle a day, or optimise the stop order."""
import random
from itertools import permutations, product

from modules.budget import activity_cost_pp
from modules.itinerary import _candidates, _coords, _dist_km, _reason, _sunset_text, _value
from modules.scoring import FOOD_CATEGORIES
from modules.weather import slot_weather, weather_severity


def slot_of(act):
    """'sight', 'food' or 'evening' (offline plans store it; AI plans are worked out from the stop)."""
    if act.get("slot"):
        return act["slot"]
    if act.get("category") in FOOD_CATEGORIES:
        return "food"
    return "evening" if str(act.get("time", "09:00")) >= "17:00" else "sight"


def _forecast(ctx, day_idx):
    weather = ctx.get("weather", [])
    return weather[day_idx] if day_idx < len(weather) else {}


def _severity(forecast, time):
    return weather_severity(slot_weather(forecast, time)) if forecast else "good"


def _previous_coords(ctx, day, act_idx):
    for act in reversed(day["activities"][:act_idx]):
        if _coords(act):
            return _coords(act)
    return ctx.get("origin")


def alternatives(ctx, itinerary, day_idx, act_idx, limit=6):
    """Best other places for this stop (right kind, weather, open, daylight, not already planned)."""
    day = itinerary["days"][day_idx]
    act = day["activities"][act_idx]
    forecast, time, slot = _forecast(ctx, day_idx), act.get("time", "09:00"), slot_of(act)
    used = {a["place"] for d in itinerary["days"] for a in d["activities"]}
    pool = [p for p in ctx["places"] if p["name"] not in used]
    severity = _severity(forecast, time)
    prev = _previous_coords(ctx, day, act_idx)
    cands = _candidates(slot, pool, severity, forecast, time, prev, ctx.get("max_leg_km"))
    scored = []
    for p in cands:
        cost = activity_cost_pp(p.get("category", ""), ctx["style"], ctx.get("price_level", 1.0))
        scored.append((_value(p, slot, prev, severity, time, ctx["style"], cost), dict(p, cost_pp=cost)))
    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:limit]]


def swap_stop(ctx, itinerary, day_idx, act_idx, place):
    """Replace one stop with `place`, keeping its time slot."""
    day = itinerary["days"][day_idx]
    act = day["activities"][act_idx]
    forecast, time, slot = _forecast(ctx, day_idx), act.get("time", "09:00"), slot_of(act)
    day["activities"][act_idx] = {
        "time": time, "slot": slot, "place": place["name"],
        "reason": _reason(place, slot, time, _severity(forecast, time), _sunset_text(forecast)),
        "type": "indoor" if place.get("indoor") else "outdoor",
        "category": place.get("category", ""), "lat": place.get("lat"), "lon": place.get("lon"),
        "locked": False,
    }


def shuffle_day(ctx, itinerary, day_idx, seed=None):
    """Re-roll every unlocked stop of a day with one of its best alternatives. Returns how many changed."""
    rng, changed = random.Random(seed), 0
    for idx, act in enumerate(list(itinerary["days"][day_idx]["activities"])):
        if act.get("locked"):
            continue
        options = alternatives(ctx, itinerary, day_idx, idx, limit=3)
        if options:
            swap_stop(ctx, itinerary, day_idx, idx, rng.choice(options))
            changed += 1
    return changed


def _path_km(acts):
    points = [_coords(a) for a in acts if _coords(a)]
    return sum(_dist_km(a, b) for a, b in zip(points, points[1:]))


def optimize_day_order(ctx, itinerary, day_idx):
    """Reorder stops of the same kind (sights with sights...) to shorten the day's route.
    Times stay fixed, locked stops stay put, and every move must still be open / daylight / dry."""
    day = itinerary["days"][day_idx]
    acts = day["activities"]
    forecast = _forecast(ctx, day_idx)
    lookup = {p["name"]: p for p in ctx["places"]}

    groups = {}
    for i, act in enumerate(acts):
        if not act.get("locked") and _coords(act):
            groups.setdefault(slot_of(act), []).append(i)
    groups = {k: v for k, v in groups.items() if len(v) >= 2}
    if not groups:
        return False

    def fits(act, position):
        place = lookup.get(act["place"])
        if place is None:
            return True
        time = acts[position]["time"]
        return bool(_candidates(slot_of(act), [place], _severity(forecast, time), forecast, time))

    best, best_km = None, _path_km(acts)
    keys = list(groups)
    for combo in product(*(permutations(groups[k]) for k in keys)):
        arrangement = list(acts)
        for key, perm in zip(keys, combo):
            for position, source in zip(groups[key], perm):
                arrangement[position] = dict(acts[source], time=acts[position]["time"], slot=acts[position].get("slot"))
        if not all(fits(arrangement[p], p) for key in keys for p in groups[key]):
            continue
        km = _path_km(arrangement)
        if km < best_km - 0.05:
            best, best_km = arrangement, km
    if best is None:
        return False
    day["activities"] = best
    return True
