import modules.wiki as wiki
from modules.emergency import emergency_numbers
from modules.export import itinerary_to_ics, itinerary_to_pdf
from modules.extras import best_day_tip, day_comfort, packing_list, rank_days
from modules.stay import estimate_price, level_of

SUNNY = {"date": "2026-11-28", "summary": "Clear", "temp_min": 22, "temp_max": 29, "rain_probability": 5,
         "rain_mm": 0, "uv_index_max": 7, "wind_max_kmh": 10, "severity": "good"}
STORM = {"date": "2026-11-29", "summary": "Storm", "temp_min": 20, "temp_max": 24, "rain_probability": 95,
         "rain_mm": 30, "uv_index_max": 2, "wind_max_kmh": 50, "severity": "bad"}


def test_best_days_ranking_and_tip():
    assert day_comfort(SUNNY) > 80 > 30 > day_comfort(STORM)
    ranked = rank_days([STORM, SUNNY])
    assert ranked[0]["day"] == 2 and ranked[0]["label"] == "Great" and ranked[-1]["label"] == "Poor"
    assert "day 2" in best_day_tip([STORM, SUNNY])
    assert best_day_tip([SUNNY]) is None and best_day_tip([SUNNY, dict(SUNNY)]) is None


def test_packing_list_follows_weather_stops_and_people():
    plan = {"days": [{"activities": [{"category": "place_of_worship"}, {"category": "waterfall"}]}]}
    items = sum(packing_list([STORM, SUNNY], plan, ["Kids"]).values(), [])
    text = " | ".join(items).lower()
    for expected in ("umbrella", "sunscreen", "modest clothing", "good grip", "kids", "windbreaker"):
        assert expected in text
    assert "Essentials" in packing_list([], {"days": []})


def make_plan():
    return {
        "location": {"short": "Mysuru", "name": "Mysuru, Karnataka, India"},
        "inputs": {"days": 1, "people": 2, "budget": 10000, "style": "Balanced", "mode": "Car"},
        "weather": {"daily": [SUNNY]},
        "profile": [],
        "itinerary": {
            "tips": ["Carry water"],
            "summary": {"total": 2000, "activity_cost": 1500, "transport_cost": 300, "stay_cost": 200, "per_person": 1000},
            "days": [{"day": 1, "activity_cost": 1500, "transport_cost": 300, "route_url": "https://maps.example/route",
                      "activities": [
                          {"time": "09:00", "place": "Mysore Palace, with ā and ₹ chars", "type": "outdoor", "category": "palace",
                           "reason": "Famous; must-see, really", "cost_per_person": 100, "lat": 12.3, "lon": 76.6,
                           "google_maps_url": "https://www.google.com/maps/search/?api=1&query=12.300000,76.600000",
                           "travel_min": 12, "distance_km": 3.2},
                          {"time": "12:30", "place": "Royal Restaurant", "type": "indoor", "category": "restaurant",
                           "reason": "Lunch", "cost_per_person": 450, "lat": 12.31, "lon": 76.61}]}],
        },
    }


def test_pdf_is_valid_even_with_non_latin1_text():
    pdf = itinerary_to_pdf(make_plan())
    assert pdf[:5] == b"%PDF-" and len(pdf) > 1500


def test_ics_has_events_geo_and_escaping():
    ics = itinerary_to_ics(make_plan())
    assert ics.count("BEGIN:VEVENT") == 2 and ics.startswith("BEGIN:VCALENDAR")
    assert "DTSTART:20261128T090000" in ics and "DTEND:20261128T103000" in ics   # 90 min sight
    assert "DTEND:20261128T133000" in ics                                       # 60 min meal
    assert "GEO:12.300000;76.600000" in ics and "\\," in ics and ics.endswith("END:VCALENDAR\r\n")
    assert all(len(line) <= 75 for line in ics.split("\r\n"))


def test_stay_estimates_and_levels():
    assert estimate_price("hotel", "5") > estimate_price("hotel", "3") > estimate_price("hotel", "1")
    assert estimate_price("hostel") < estimate_price("guest_house") < estimate_price("hotel", "4")
    assert level_of("hostel", 700) == "Hostel (per bed)" and level_of("hotel", 9000) == "Premium hotel"
    assert estimate_price("hotel", "weird") == estimate_price("hotel")


def test_emergency_numbers():
    assert ("All emergencies", "112") in emergency_numbers("India")
    assert emergency_numbers("France")[0][0] == "Emergency"


class Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def test_wikipedia_summary_via_wikidata(monkeypatch):
    wiki.get_landmark_info.cache_clear()

    def fake_get(url, **kwargs):
        if "wikidata" in url:
            return Resp({"entities": {"Q1": {"sitelinks": {"enwiki": {"title": "Mysore Palace"}}}}})
        assert url.endswith("Mysore_Palace")
        return Resp({"title": "Mysore Palace", "extract": "A royal palace.",
                     "thumbnail": {"source": "https://img/x.jpg"},
                     "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Mysore_Palace"}}})

    monkeypatch.setattr(wiki.requests, "get", fake_get)
    info = wiki.get_landmark_info("Q1", None)
    assert info["summary"] == "A royal palace." and info["image"] == "https://img/x.jpg"


def test_wikipedia_failure_returns_none(monkeypatch):
    wiki.get_landmark_info.cache_clear()

    def boom(url, **kwargs):
        raise wiki.requests.ConnectionError("offline")

    monkeypatch.setattr(wiki.requests, "get", boom)
    assert wiki.get_landmark_info("Q2", None) is None
    assert wiki.get_landmark_info(None, None) is None
