"""Itineraries: Gemini AI (optional) or the smart offline planner, plus cost/route enrichment."""
import json
import os
import re
from datetime import date as _date
from difflib import get_close_matches

from modules.budget import (
    activity_cost_pp, build_summary, daily_budget_pp, road_km, transport_cost, travel_minutes,
)
from modules.extras import best_day_tip, day_comfort
from modules.hours import open_at
from modules.routes import get_leg_metrics, google_directions_url, google_maps_url
from modules.scoring import (
    FOOD_CATEGORIES as FOOD, NIGHT_CATEGORIES as NIGHT, SHOP_CATEGORIES as SHOP,
    balanced_shortlist, haversine_km,
)
from modules.weather import slot_weather, weather_icon, weather_severity

PLACEHOLDERS = {"", "YOUR_GEMINI_API_KEY"}

# (time, slot kind) for each travel style
BALANCED = [("09:00", "sight"), ("12:30", "food"), ("14:30", "sight"), ("17:30", "evening")]
SLOT_PLANS = {
    "Relaxed": [("09:30", "sight"), ("13:00", "food"), ("16:00", "sight")],
    "Balanced": BALANCED,
    "Budget": BALANCED,
    "Luxury": BALANCED,
    "Packed": [("08:30", "sight"), ("10:30", "sight"), ("13:00", "food"),
               ("15:00", "sight"), ("17:30", "evening"), ("19:30", "food")],
}


def _setting(name):
    """Read a setting from the environment, cleaning stray spaces and quotes."""
    value = os.getenv(name, "").strip().strip("'\"").strip()
    return "" if value in PLACEHOLDERS else value


def ai_configured():
    return bool(_setting("GEMINI_API_KEY"))


def provider_label():
    return "Gemini"


# ---------------- parsing ----------------
def parse_itinerary_json(text):
    """Parse model output into a dict, tolerating ``` fences and extra prose."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end == -1:
            raise
        data = json.loads(cleaned[start:end + 1])
    if isinstance(data, list):
        data = {"days": data}
    if not isinstance(data.get("days"), list):
        raise ValueError("Model response had no 'days' list.")
    for i, day in enumerate(data["days"], start=1):
        day.setdefault("day", i)
        day.setdefault("activities", [])
        for act in day["activities"]:
            act["type"] = "indoor" if str(act.get("type", "")).lower() == "indoor" else "outdoor"
    data.setdefault("tips", [])
    return data


# ---------------- Gemini ----------------
def _weather_lines(weather):
    lines = []
    for i, w in enumerate(weather, start=1):
        parts = w.get("parts") or {}
        detail = ", ".join(f"{n}: {parts[n]['severity']}" for n in ("morning", "afternoon", "evening") if n in parts)
        lines.append(
            f"Day {i}: {w['summary']}, {w['temp_min']}-{w['temp_max']}C, "
            f"rain chance {w.get('rain_probability') or 0}%, rain {w.get('rain_mm') or 0}mm"
            + (f" | {detail}" if detail else "")
        )
    return "\n".join(lines)


def build_prompt(destination, days, budget, interests, travel_style,
                 travel_mode, places, weather, people=1, notes=""):
    shortlist = balanced_shortlist(places, interests, per_group=8, limit=30)
    place_lines = "\n".join(
        f"- {p['name']} ({p['category']}, {'indoor' if p['indoor'] else 'outdoor'}"
        + (", famous landmark" if p.get("famous") else "")
        + (f", hours {p['opening_hours']}" if p.get("opening_hours") else "")
        + (f", {p['distance_km']} km away" if p.get("distance_km") is not None else "") + ")"
        for p in shortlist
    )
    per_person_day = round(daily_budget_pp(budget, people, days) or 0)
    return f"""
You are an intelligent travel planner.
Create a realistic {days}-day itinerary for {destination}.
Travellers: {people}
Total budget for the group: INR {budget} (about INR {per_person_day} per person per day, for activities, food and local travel)
Interests: {', '.join(interests) or 'general sightseeing'}
Travel style: {travel_style}
Travel mode: {travel_mode}
{notes}

Weather forecast (each day split into morning / afternoon / evening):
{_weather_lines(weather)}

Real places nearby (use ONLY these exact English names):
{place_lines}

Rules:
- 3 or 4 activities per day, with times in 24h HH:MM format.
- Mix outdoor sightseeing, food stops and indoor places; do not make the day all indoor.
- Use indoor places ONLY for periods marked "bad"; prefer indoor for "iffy" afternoons.
- Respect opening hours when they are given, and keep outdoor stops in daylight.
- Include at least one famous landmark per day when available.
- Group nearby places on the same day; keep realistic travel time and stay within budget.
- Each activity "type" must be exactly "indoor" or "outdoor".
- Do not repeat a place across days.
- Add one tip about transport that suits {people} traveller(s).

Return ONLY JSON in this shape:
{{
  "days": [
    {{"day": 1, "activities": [
      {{"time": "09:00", "place": "Name", "reason": "Why go", "type": "outdoor"}}
    ]}}
  ],
  "tips": ["short practical tip"]
}}
"""


def _call_gemini(prompt):
    api_key = _setting("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing from your .env file.")
    model = _setting("GEMINI_MODEL") or "gemini-2.5-flash"

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.7),
    )
    return response.text


def generate_itinerary(destination, days, budget, interests, travel_style,
                       travel_mode, places, weather, people=1, notes=""):
    prompt = build_prompt(destination, days, budget, interests, travel_style,
                          travel_mode, places, weather, people, notes)
    data = parse_itinerary_json(_call_gemini(prompt))
    # Keep AI output tied to real OSM results: fix small name variations and
    # drop invented attractions so their map links can't point somewhere random.
    canonical = {p["name"].casefold(): p["name"] for p in places}
    names = list(canonical)
    for day in data["days"]:
        verified = []
        for activity in day.get("activities", []):
            key = str(activity.get("place", "")).strip().casefold()
            if key not in canonical:
                match = get_close_matches(key, names, n=1, cutoff=0.78)
                if not match:
                    continue
                key = match[0]
            activity["place"] = canonical[key]
            verified.append(activity)
        day["activities"] = verified
    if not any(day.get("activities") for day in data["days"]):
        raise ValueError("AI itinerary did not match the verified nearby places.")
    return data


# ---------------- smart offline planner ----------------
def _kind(place):
    category = place.get("category", "")
    if category in FOOD:
        return "food"
    if category in NIGHT:
        return "night"
    if category in SHOP:
        return "shop"
    return "sight"


def _coords(item):
    if item and item.get("lat") is not None and item.get("lon") is not None:
        return (item["lat"], item["lon"])
    return None


def _dist_km(a, b):
    return haversine_km(a[0], a[1], b[0], b[1]) if a and b else 0.0


def _weekday(forecast):
    try:
        return _date.fromisoformat(str((forecast or {}).get("date", ""))).weekday()
    except ValueError:
        return None


def _to_min(hhmm):
    hours, minutes = str(hhmm)[:5].split(":")
    return int(hours) * 60 + int(minutes)


def _sun_minutes(forecast, key):
    value = str((forecast or {}).get(key) or "")
    if len(value) < 16:
        return None
    try:
        return _to_min(value[11:16])
    except ValueError:
        return None


def _daylight_ok(forecast, time):
    """Outdoor sightseeing needs daylight (sunrise until 30 minutes before sunset)."""
    sunrise, sunset = _sun_minutes(forecast, "sunrise"), _sun_minutes(forecast, "sunset")
    if sunrise is None or sunset is None:
        return True
    return sunrise <= _to_min(time) <= sunset - 30


def _slot_time(time, slot, forecast):
    """The evening slot moves to about an hour before sunset so viewpoints catch the sunset."""
    sunset = _sun_minutes(forecast, "sunset")
    if slot != "evening" or sunset is None:
        return time
    minutes = min(max((sunset - 60) // 30 * 30, 16 * 60), 18 * 60 + 30)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _candidates(slot, pool, severity, forecast=None, time="09:00", prev=None, max_leg_km=None):
    """Places that can sensibly fill this slot: right kind, right weather, open, daylight, not too far."""
    if slot == "sight":
        cands = [p for p in pool if _kind(p) == "sight"]
    elif slot == "food":
        cands = [p for p in pool if _kind(p) == "food"]
    else:  # evening: shopping, nightlife or a sunset spot
        cands = [p for p in pool if _kind(p) in ("shop", "night", "sight")]
    if severity == "bad" and slot != "food":
        cands = [p for p in cands if p.get("indoor")]
    if forecast:
        weekday = _weekday(forecast)
        cands = [p for p in cands if open_at(p.get("opening_hours"), weekday, time) is not False]
        cands = [p for p in cands
                 if p.get("indoor") or _kind(p) in ("food", "shop", "night") or _daylight_ok(forecast, time)]
    if max_leg_km and prev:
        cands = [p for p in cands
                 if not _coords(p) or road_km(_dist_km(prev, _coords(p))) <= max_leg_km]
    return cands


def _value(place, slot, prev, severity, time, style, cost):
    """How attractive a candidate is for this slot (higher = better)."""
    value = place.get("score", 0) - 1.2 * _dist_km(prev, _coords(place))
    kind = _kind(place)
    if slot == "evening":
        if kind in ("shop", "night"):
            value += 6
        elif not place.get("indoor") and severity != "bad":
            value += 3  # a sunset spot
            if place.get("category") in ("viewpoint", "peak", "beach"):
                value += 5
    if slot == "sight":
        if severity == "good" and not place.get("indoor"):
            value += 4
        elif severity == "iffy":
            morning = time < "12:00"
            if (morning and not place.get("indoor")) or (not morning and place.get("indoor")):
                value += 3
    if style == "Budget":
        value -= cost / 100
    return value


def _reason(place, slot, time, severity, sunset=None):
    category = place.get("category", "place").replace("_", " ")
    if slot == "food":
        text = "Dinner at a well-rated local spot" if time >= "19:00" else (
            "Coffee and snacks break" if category == "cafe" else "Lunch break at a local favourite")
        if place.get("labels"):
            text += " (" + ", ".join(place["labels"]) + ")"
    elif slot == "evening" and place.get("category") in ("viewpoint", "peak", "beach") and sunset:
        text = f"Catch the sunset (around {sunset}) from a {category}"
    elif place.get("famous"):
        text = f"Famous {category} - a must-see here"
    elif category in ("viewpoint", "peak"):
        text = "Great views and a good photo spot"
    elif category in ("park", "garden", "nature_reserve", "beach", "waterfall"):
        text = f"Relaxed time outdoors at a {category}"
    elif category in ("museum", "gallery"):
        text = f"Learn about local history and culture at a {category}"
    elif category in ("fort", "castle", "palace", "monument", "ruins", "memorial", "tomb"):
        text = f"Explore local heritage: {category}"
    elif category == "place_of_worship":
        text = "Visit a well-known place of worship"
    elif _kind(place) == "shop":
        text = "Shopping and souvenirs"
    elif _kind(place) == "night":
        text = "Evening hangout"
    else:
        text = f"Popular {category} nearby"
    if severity == "bad" and place.get("indoor") and slot != "food":
        text += " (indoor - good for the rain)"
    elif severity == "iffy" and not place.get("indoor") and slot != "food":
        text += " (showers possible, carry an umbrella)"
    return text


def _sunset_text(forecast):
    value = str((forecast or {}).get("sunset") or "")
    return value[11:16] if len(value) >= 16 else None


def build_basic_itinerary(places, days, weather, travel_style="Balanced", origin=None,
                          people=1, budget=None, travel_mode="Car", price_level=1.0,
                          stay_total=0, max_leg_km=None):
    """Smart offline planner (no AI, no key). Balanced mix of sights, food and evening spots;
    weather-aware per part of the day; opening hours and daylight respected; stops grouped by
    distance; best-weather days get the outdoor highlights; kept inside the budget."""
    remaining = list(places)
    people = max(1, int(people or 1))
    activity_budget = max(budget - stay_total, 0) if budget else None
    daily_pp = daily_budget_pp(activity_budget, people, days)
    plan = SLOT_PLANS.get(travel_style, SLOT_PLANS["Balanced"])

    # Plan the best-weather days first so they get the outdoor highlights
    order = sorted(range(days), key=lambda d: -day_comfort(weather[d]) if d < len(weather) else -100)
    by_day, bad_days, iffy_days = {}, [], []

    for d in order:
        forecast = weather[d] if d < len(weather) else {}
        left_pp, prev = daily_pp, origin
        indoor_sights = any(p.get("indoor") and _kind(p) != "food" for p in remaining)
        activities = []

        for base_time, slot in plan:
            time = _slot_time(base_time, slot, forecast)
            severity = weather_severity(slot_weather(forecast, time)) if forecast else "good"
            if severity == "bad" and not indoor_sights:
                severity = "iffy"  # nothing indoors to move to
            cands = _candidates(slot, remaining, severity, forecast, time, prev, max_leg_km)
            priced = []
            for p in cands:
                cost = activity_cost_pp(p.get("category", ""), travel_style, price_level)
                leg = 0.0
                if prev and _coords(p):
                    leg = transport_cost(road_km(_dist_km(prev, _coords(p))), travel_mode, people, price_level) / people
                priced.append((p, cost, cost + leg))
            affordable = [x for x in priced if left_pp is None or x[2] <= left_pp]
            if affordable:
                pick = max(affordable, key=lambda x: _value(x[0], slot, prev, severity, time, travel_style, x[1]))
            elif priced and slot == "food":
                pick = min(priced, key=lambda x: x[1])  # people still need to eat
            else:
                continue
            place, _, total_pp = pick
            remaining.remove(place)
            if left_pp is not None:
                left_pp -= total_pp
            prev = _coords(place) or prev
            activities.append({
                "time": time,
                "slot": slot,
                "place": place["name"],
                "reason": _reason(place, slot, time, severity, _sunset_text(forecast)),
                "type": "indoor" if place.get("indoor") else "outdoor",
                "category": place.get("category", ""),
                "lat": place.get("lat"),
                "lon": place.get("lon"),
                "locked": False,
            })
        by_day[d] = {"day": d + 1, "activities": activities}

    for d in range(days):
        severity = (weather[d] if d < len(weather) else {}).get("severity")
        if severity == "bad":
            bad_days.append(d + 1)
        elif severity == "iffy":
            iffy_days.append(d + 1)

    tips = ["Planned by the smart offline planner using live weather, opening hours, daylight and your budget."]
    tip = best_day_tip(weather[:days])
    if tip:
        tips.append(tip)
    if bad_days:
        tips.append("Heavy rain expected on day(s) " + ", ".join(map(str, bad_days))
                    + ": those days use indoor stops where possible.")
    if iffy_days:
        tips.append("Showers possible on day(s) " + ", ".join(map(str, iffy_days)) + ": carry an umbrella.")
    if daily_pp:
        tips.append(f"Budget guide: about INR {round(daily_pp)} per person per day for activities, food and local travel.")
    return {"days": [by_day[d] for d in range(days)], "tips": tips}


# ---------------- costs, links, hours and weather icons (works for AI and offline plans) ----------------
def enrich_itinerary(itinerary, places, people=1, travel_mode="Car", travel_style="Balanced",
                     budget=None, weather=None, price_level=1.0, stay_total=0, live_routing=False):
    """Add coordinates, Google Maps links, opening-hours status, per-stop weather, travel time and costs.
    With live_routing the road distances come from OSRM (falls back to estimates if it is unreachable)."""
    people = max(1, int(people or 1))
    lookup = {p["name"].casefold(): p for p in places}
    weather = weather or []
    activity_total = transport_total = 0.0

    for d, day in enumerate(itinerary["days"]):
        forecast = weather[d] if d < len(weather) else {}
        weekday = _weekday(forecast)
        acts = day.get("activities", [])
        for act in acts:
            place = lookup.get(str(act.get("place", "")).casefold())
            if place:
                act["category"] = place.get("category", act.get("category", ""))
                act["lat"], act["lon"] = place["lat"], place["lon"]
                act["famous"] = bool(place.get("famous"))
                act["wikidata"], act["wikipedia"] = place.get("wikidata"), place.get("wikipedia")
                act["opening_hours"] = place.get("opening_hours")
                act["labels"] = place.get("labels", [])
                act["google_maps_url"] = place.get("google_maps_url") or google_maps_url(
                    place["name"], place["lat"], place["lon"])
            act["open_ok"] = open_at(act.get("opening_hours"), weekday, act.get("time", "09:00"))

        points = [_coords(a) for a in acts if _coords(a)]
        legs = None
        if live_routing and len(points) >= 2:
            try:
                legs = get_leg_metrics(points)
            except Exception:
                legs = None

        prev, leg_index, day_activity, day_transport = None, 0, 0.0, 0.0
        for act in acts:
            here = _coords(act)
            act["cost_per_person"] = activity_cost_pp(act.get("category", ""), travel_style, price_level)
            if prev and here:
                if legs:
                    km, car_min = legs[leg_index]
                    minutes = round(car_min) if travel_mode == "Car" else travel_minutes(km, travel_mode)
                else:
                    km = road_km(_dist_km(prev, here))
                    minutes = travel_minutes(km, travel_mode)
                leg_index += 1
                act["distance_km"], act["travel_min"] = round(km, 1), minutes
                act["live_route"] = bool(legs)
                day_transport += transport_cost(km, travel_mode, people, price_level)
            else:
                act["distance_km"], act["travel_min"], act["live_route"] = None, None, False
            prev = here or prev
            if forecast:
                act["weather_icon"] = weather_icon(slot_weather(forecast, act.get("time", "09:00")).get("weather_code"))
            day_activity += act["cost_per_person"] * people
        day["activity_cost"] = round(day_activity)
        day["transport_cost"] = round(day_transport)
        day["route_url"] = google_directions_url(points, travel_mode)
        activity_total += day_activity
        transport_total += day_transport

    itinerary["summary"] = build_summary(activity_total, transport_total, budget, people,
                                         len(itinerary["days"]), stay_total)
    return itinerary
