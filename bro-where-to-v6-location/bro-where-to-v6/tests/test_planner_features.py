import modules.itinerary as it
import modules.routes as routes
from modules.budget import activity_cost_pp, price_level_for, stay_cost, transport_cost
from modules.itinerary import build_basic_itinerary, enrich_itinerary
from modules.swap import alternatives, optimize_day_order, shuffle_day, slot_of, swap_stop
from modules.weather import rain_alert

BASE = {"temp_min": 22, "temp_max": 29, "summary": "Clear", "weather_code": 0, "rain_mm": 0, "rain_probability": 5,
        "date": "2026-11-30", "sunrise": "2026-11-30T06:20", "sunset": "2026-11-30T18:00"}   # a Monday


def place(name, category, lat=12.95, lon=77.58, indoor=False, **extra):
    return dict({"name": name, "category": category, "indoor": indoor, "lat": lat, "lon": lon,
                 "score": 10, "fame": 0, "famous": False}, **extra)


def acts(plan, day=0):
    return {a["time"]: a for a in plan["days"][day]["activities"]}


# ---- opening hours ----
def test_closed_places_are_skipped_at_the_slot_time():
    places = [place("Closed Museum", "museum", indoor=True, opening_hours="Mo-Su 13:00-17:00", score=50),
              place("Open Museum", "museum", indoor=True, opening_hours="Mo-Su 09:00-18:00", score=5)]
    plan = build_basic_itinerary(places, 1, [BASE])
    assert acts(plan)["09:00"]["place"] == "Open Museum"


def test_unknown_hours_never_block():
    plan = build_basic_itinerary([place("Mystery Fort", "fort")], 1, [BASE])
    assert acts(plan)["09:00"]["place"] == "Mystery Fort"


# ---- sunrise / sunset ----
def test_outdoor_stops_need_daylight_and_evening_follows_sunset():
    early = dict(BASE, sunrise="2026-11-30T10:30")                   # sun up late: 09:00 is dark
    plan = build_basic_itinerary([place("Hill Park", "park")], 1, [early])
    assert "09:00" not in acts(plan)
    spots = [place("Big Park", "park", score=30), place("Rose Garden", "garden", score=25),
             place("View Point", "viewpoint", score=5)]          # sights fill 09:00 and 14:30, the viewpoint is left
    plan = build_basic_itinerary(spots, 1, [BASE])               # sunset 18:00 -> evening slot at 17:00
    evening = [a for a in plan["days"][0]["activities"] if a["slot"] == "evening"]
    assert evening and evening[0]["time"] == "17:00" and "sunset" in evening[0]["reason"].lower()


def test_no_outdoor_sight_after_dark():
    late = dict(BASE, sunset="2026-11-30T16:45")
    plan = build_basic_itinerary([place("Late Park", "park")], 1, [late], travel_style="Packed")
    assert all(a["time"] < "16:30" for a in plan["days"][0]["activities"])


# ---- profiles / leg limits ----
def test_max_leg_limit_excludes_far_stops():
    places = [place("Near Fort", "fort", 12.950, 77.580), place("Far Fort", "fort", 13.50, 77.58, score=99)]
    plan = build_basic_itinerary(places, 1, [BASE], origin=(12.95, 77.58), max_leg_km=8)
    assert [a["place"] for a in plan["days"][0]["activities"]] == ["Near Fort"]


# ---- best weather day first ----
def test_best_weather_day_gets_the_top_outdoor_highlight():
    storm = dict(BASE, date="2026-11-29", weather_code=95, rain_mm=30, rain_probability=95, severity="bad")
    sunny = dict(BASE, severity="good")
    places = [place("Grand Palace", "palace", score=90), place("City Museum", "museum", indoor=True, score=20)]
    plan = build_basic_itinerary(places, 2, [storm, sunny])
    assert acts(plan, 1)["09:00"]["place"] == "Grand Palace"      # day 2 is the sunny one
    assert any("Best weather" in t for t in plan["tips"])


# ---- budget: price level, stay, group size ----
def test_price_level_scales_costs_and_stay():
    assert price_level_for("India") == 1.0 and price_level_for("") == 1.0 and price_level_for("Narnia") == 2.5
    assert activity_cost_pp("restaurant", "Balanced", 5) == 5 * activity_cost_pp("restaurant")
    assert transport_cost(10, "Car", 2, 3) == 3 * transport_cost(10, "Car", 2)
    assert stay_cost("Budget hotel", 2, 4) == 2 * 2 * 1800            # 2 rooms x 2 nights
    assert stay_cost("Hostel (per bed)", 3, 2) == 3 * 2 * 700
    assert stay_cost("Budget hotel", 0, 2) == 0


def test_stay_reduces_the_activity_budget():
    places = [place("Fine Dining", "restaurant", score=30), place("Cheap Eats", "fast_food", score=5)]
    rich = build_basic_itinerary(places, 1, [BASE], budget=9000, people=2)
    squeezed = build_basic_itinerary(places, 1, [BASE], budget=9000, people=2, stay_total=8500)
    assert acts(rich)["12:30"]["place"] == "Fine Dining"
    assert acts(squeezed)["12:30"]["place"] == "Cheap Eats"


def test_summary_includes_stay():
    places = [place("Park", "park")]
    plan = build_basic_itinerary(places, 1, [BASE])
    s = enrich_itinerary(plan, places, 2, "Car", "Balanced", 20000, [BASE], 1.0, 5000)["summary"]
    assert s["stay_cost"] == 5000 and s["total"] == s["activity_cost"] + s["transport_cost"] + 5000


# ---- live routing ----
def test_live_routing_is_used_and_falls_back(monkeypatch):
    places = [place("A Fort", "fort", 12.95, 77.58), place("B Palace", "palace", 12.99, 77.62)]
    plan = {"days": [{"day": 1, "activities": [{"time": "09:00", "place": "A Fort"}, {"time": "11:00", "place": "B Palace"}]}]}
    monkeypatch.setattr(it, "get_leg_metrics", lambda pts: [(7.5, 17.0)])
    enrich_itinerary(plan, places, 2, "Car", "Balanced", 5000, [BASE], live_routing=True)
    leg = plan["days"][0]["activities"][1]
    assert leg["distance_km"] == 7.5 and leg["travel_min"] == 17 and leg["live_route"] is True

    def offline(pts):
        raise ValueError("down")

    monkeypatch.setattr(it, "get_leg_metrics", offline)
    enrich_itinerary(plan, places, 2, "Car", "Balanced", 5000, [BASE], live_routing=True)
    assert plan["days"][0]["activities"][1]["live_route"] is False


def test_osrm_table_parsing(monkeypatch):
    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"code": "Ok", "distances": [[0, 5000, 9000], [5000, 0, 4000], [9000, 4000, 0]],
                    "durations": [[0, 600, 1100], [600, 0, 500], [1100, 500, 0]]}

    monkeypatch.setattr(routes.requests, "get", lambda *a, **k: R())
    assert routes.get_leg_metrics([(1, 1), (2, 2), (3, 3)]) == [(5.0, 10.0), (4.0, 500 / 60)]
    assert routes.get_leg_metrics([(1, 1)]) == []


# ---- opening-hours flag on stops ----
def test_enrich_flags_closed_stops():
    places = [place("Sunday Market", "market", opening_hours="Mo-Fr 09:00-17:00")]
    plan = {"days": [{"day": 1, "activities": [{"time": "10:00", "place": "Sunday Market"}]}]}
    enrich_itinerary(plan, places, 1, "Car", "Balanced", None, [BASE])
    assert plan["days"][0]["activities"][0]["open_ok"] is True
    saturday = dict(BASE, date="2026-12-05")
    enrich_itinerary(plan, places, 1, "Car", "Balanced", None, [saturday])
    assert plan["days"][0]["activities"][0]["open_ok"] is False


# ---- swap / shuffle / optimise ----
def make_ctx(places, weather=None):
    return {"places": places, "weather": weather or [BASE], "style": "Balanced", "price_level": 1.0, "origin": (12.95, 77.58)}


def test_alternatives_and_swap_keep_slot_and_exclude_used():
    places = [place("Fort", "fort", score=30), place("Palace", "palace", score=20),
              place("Garden", "garden", score=10), place("Cafe", "cafe", indoor=True)]
    ctx = make_ctx(places)
    plan = build_basic_itinerary(places, 1, [BASE], travel_style="Relaxed")   # sight, food, sight
    assert acts(plan)["09:30"]["place"] == "Fort" and acts(plan)["16:00"]["place"] == "Palace"
    options = alternatives(ctx, plan, 0, 0)
    names = [o["name"] for o in options]
    assert names == ["Garden"]                      # same kind only, nothing already planned
    swap_stop(ctx, plan, 0, 0, options[0])
    swapped = plan["days"][0]["activities"][0]
    assert swapped["place"] == "Garden" and swapped["time"] == "09:30" and swapped["slot"] == "sight"
    assert alternatives(ctx, plan, 0, 0)[0]["name"] == "Fort"   # the swapped-out place is available again


def test_shuffle_respects_locks():
    places = [place(f"Fort {i}", "fort", score=30 - i) for i in range(6)]
    ctx = make_ctx(places)
    plan = build_basic_itinerary(places, 1, [BASE], travel_style="Packed")
    first = plan["days"][0]["activities"][0]
    first["locked"] = True
    before = [a["place"] for a in plan["days"][0]["activities"]]
    changed = shuffle_day(ctx, plan, 0, seed=1)
    after = [a["place"] for a in plan["days"][0]["activities"]]
    assert after[0] == before[0] and changed >= 1 and after != before


def test_slot_of_for_ai_plans_without_slot():
    assert slot_of({"category": "cafe", "time": "10:00"}) == "food"
    assert slot_of({"category": "fort", "time": "18:00"}) == "evening"
    assert slot_of({"category": "fort", "time": "10:00"}) == "sight"


def test_optimize_shortens_route_and_keeps_times():
    a, b, c = place("A", "fort", 12.90, 77.50), place("B", "fort", 12.99, 77.50), place("C", "fort", 12.91, 77.50)
    plan = {"days": [{"day": 1, "activities": [
        {"time": "09:00", "slot": "sight", "place": "A", "category": "fort", "lat": a["lat"], "lon": a["lon"], "type": "outdoor"},
        {"time": "10:30", "slot": "sight", "place": "B", "category": "fort", "lat": b["lat"], "lon": b["lon"], "type": "outdoor"},
        {"time": "14:30", "slot": "sight", "place": "C", "category": "fort", "lat": c["lat"], "lon": c["lon"], "type": "outdoor"}]}]}
    ctx = make_ctx([a, b, c])
    assert optimize_day_order(ctx, plan, 0) is True
    order = [x["place"] for x in plan["days"][0]["activities"]]
    assert order in (["A", "C", "B"], ["B", "C", "A"]) and [x["time"] for x in plan["days"][0]["activities"]] == ["09:00", "10:30", "14:30"]
    assert optimize_day_order(ctx, plan, 0) is False       # already optimal


def test_optimize_will_not_move_a_stop_to_a_closing_time():
    a = place("A", "museum", 12.90, 77.50, indoor=True)
    b = place("B", "museum", 12.99, 77.50, indoor=True, opening_hours="Mo-Su 09:00-11:00")   # only open in the morning
    c = place("C", "museum", 12.91, 77.50, indoor=True)
    plan = {"days": [{"day": 1, "activities": [
        {"time": "09:00", "slot": "sight", "place": "A", "category": "museum", "lat": a["lat"], "lon": a["lon"], "type": "indoor"},
        {"time": "10:00", "slot": "sight", "place": "B", "category": "museum", "lat": b["lat"], "lon": b["lon"], "type": "indoor"},
        {"time": "14:30", "slot": "sight", "place": "C", "category": "museum", "lat": c["lat"], "lon": c["lon"], "type": "indoor"}]}]}
    optimize_day_order(make_ctx([a, b, c]), plan, 0)
    assert {x["time"]: x["place"] for x in plan["days"][0]["activities"]}["14:30"] != "B"


# ---- rain alert ----
def test_rain_alert_window():
    rows = [{"time": f"2026-11-30 {h:02d}:00", "rain_probability": 90 if 14 <= h <= 15 else 5,
             "precipitation_mm": 2 if 14 <= h <= 15 else 0} for h in range(24)]
    alert = rain_alert(rows, "2026-11-30 11:20")
    assert alert["alert"] is True and alert["windows"][0]["time"] == "14:00" and "14:00 to 15:00" in alert["message"]
    assert rain_alert(rows, "2026-11-30 18:00")["alert"] is False
    assert rain_alert(rows, "garbage")["alert"] is False
