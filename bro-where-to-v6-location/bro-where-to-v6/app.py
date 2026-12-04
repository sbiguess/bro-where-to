"""Bro, Where To? - Streamlit app."""
import json
import re
from datetime import datetime
from math import log2
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    import pydeck as pdk
except ImportError:
    pdk = None
try:
    from streamlit_js_eval import get_geolocation
except ImportError:  # optional: only the "Use my location" button needs it
    get_geolocation = None
from dotenv import load_dotenv

from modules.budget import STAY_LEVELS, daily_budget_pp, price_level_for, stay_cost
from modules.emergency import emergency_numbers, find_emergency_places
from modules.export import itinerary_to_ics, itinerary_to_pdf
from modules.extras import best_day_tip, packing_list, rank_days
from modules.itinerary import (
    ai_configured, build_basic_itinerary, enrich_itinerary, generate_itinerary, provider_label,
)
from modules.places import geocode_location, google_maps_url, reverse_geocode, search_places
from modules.preferences import (
    CUISINE_OPTIONS, DIETS, PROFILES, apply_food_preferences, apply_profile, max_leg_km, pace_for,
    profile_notes,
)
from modules.replanner import replan_day
from modules.routes import get_route, google_directions_url
from modules.scoring import INTEREST_MAPPING, rank_places
from modules.shelter import find_indoor_places
from modules.stay import find_stays
from modules.swap import alternatives, optimize_day_order, shuffle_day, swap_stop
from modules.weather import get_weather, is_bad_weather, rain_alert
from modules.wiki import get_landmark_info

load_dotenv(Path(__file__).parent / ".env", override=True)
TRIPS_FILE = Path(__file__).parent / "data" / "trips.json"

st.set_page_config(page_title="Bro, Where To?", page_icon="🗺️", layout="wide")

SEVERITY_TEXT = {
    "good": "☀️ Good weather for outdoor plans",
    "iffy": "🌦️ Showers possible - carry an umbrella",
    "bad": "⛈️ Heavy rain expected - indoor plan recommended",
}


# ---------------- cached lookups (re-planning with new options doesn't refetch) ----------------
@st.cache_data(ttl=86400, show_spinner=False)
def cached_geocode(query):
    return geocode_location(query)


@st.cache_data(ttl=86400, show_spinner=False)
def cached_reverse(lat, lon):
    return reverse_geocode(lat, lon)


@st.cache_data(ttl=900, show_spinner=False)
def cached_weather(lat, lon, days):
    return get_weather(lat, lon, days)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_places(lat, lon, interests, radius_m):
    return search_places(lat, lon, list(interests), radius_m)


# ---------------- helpers ----------------
def load_trips():
    try:
        return json.loads(TRIPS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"trips": []}


def save_trip(plan):
    data = load_trips()
    data["trips"].append({
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "destination": plan["location"]["name"],
        "days": plan["inputs"]["days"],
        "people": plan["inputs"]["people"],
        "budget": plan["inputs"]["budget"],
        "itinerary": plan["itinerary"],
    })
    TRIPS_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def md_escape(text):
    return re.sub(r"([\\`*_\[\]])", r"\\\1", str(text))


def inr(value):
    return f"₹{value:,.0f}"


def auto_zoom(rows):
    """Pick a zoom level that fits all the points."""
    lats, lons = [r["lat"] for r in rows], [r["lon"] for r in rows]
    span = max(max(lats) - min(lats), max(lons) - min(lons), 0.004)
    return max(8, min(15, log2(1125 / (span * 1.4))))


def show_point_map(rows):
    """Map of points ({'name','lat','lon','kind'}), centred and zoomed to fit them."""
    if not rows:
        return
    lat = sum(r["lat"] for r in rows) / len(rows)
    lon = sum(r["lon"] for r in rows) / len(rows)
    zoom = auto_zoom(rows)
    if pdk is not None:
        view = pdk.ViewState(latitude=lat, longitude=lon, zoom=zoom, pitch=0)
        dots = pdk.Layer("ScatterplotLayer", data=rows, get_position="[lon, lat]", get_radius=90,
                         get_fill_color=[40, 110, 220, 190], pickable=True, auto_highlight=True)
        labels = pdk.Layer("TextLayer", data=rows, get_position="[lon, lat]", get_text="name",
                           get_size=13, get_color=[20, 20, 20, 255], get_text_anchor="middle",
                           get_alignment_baseline="bottom", pickable=True)
        st.pydeck_chart(pdk.Deck(layers=[dots, labels], initial_view_state=view,
                                 tooltip={"text": "{name}\n{kind}"}, map_style="light"), width="stretch")
    else:
        st.map(pd.DataFrame(rows)[["lat", "lon"]], zoom=int(zoom))


def show_path_map(path, latitude, longitude, zoom=10):
    """Render a route path with PyDeck, falling back to its sampled points."""
    sampled = path[::max(1, len(path) // 200)]
    if pdk is not None:
        layer = pdk.Layer("PathLayer", data=[{"path": sampled}], get_path="path", get_width=5,
                          get_color=[40, 110, 220, 220])
        st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=pdk.ViewState(
            latitude=latitude, longitude=longitude, zoom=zoom), map_style="light"), width="stretch")
    else:
        st.map(pd.DataFrame(sampled, columns=["lon", "lat"]), zoom=zoom)


def swap_context(plan):
    i = plan["inputs"]
    return {"places": plan["places"], "weather": plan["weather"]["daily"], "style": i["style"],
            "price_level": i["price_level"], "max_leg_km": i["max_leg_km"],
            "origin": (plan["location"]["lat"], plan["location"]["lon"])}


def refresh_costs(plan):
    i = plan["inputs"]
    enrich_itinerary(plan["itinerary"], plan["places"], i["people"], i["mode"], i["style"], i["budget"],
                     plan["weather"]["daily"], i["price_level"], i["stay_cost"], i["live_routing"])


# ---------------- header ----------------
st.title("Bro, Where To? 🗺️")
st.caption("Weather-aware trip planner with a budget. Tell me where, and I'll sort out the rest.")

# ---------------- sidebar ----------------
with st.sidebar:
    st.header("Plan your trip")

    # --- "Use my location": browser GPS -> city/state/country, filled into the boxes below ---
    # (must run before the text boxes are created, because it sets their values)
    def _start_locating():
        st.session_state["locating"] = True
        st.session_state.pop("location_msg", None)

    if get_geolocation is None:
        st.caption("📍 For \"Use my location\": `pip install streamlit-js-eval`, then restart.")
    else:
        st.button("📍 Use my location", on_click=_start_locating, key="locate_button", width="stretch")
        if st.session_state.get("locating"):
            geo = get_geolocation(component_key="geo")
            if not geo:
                st.info("Allow location access in the browser prompt (top-left of the address bar)...")
            else:
                st.session_state["locating"] = False
                coords = geo.get("coords") if isinstance(geo, dict) else None
                if not coords:
                    st.session_state["location_msg"] = (
                        "error", "Couldn't get your location. Allow location access for this site and try again.")
                else:
                    try:
                        found = cached_reverse(round(coords["latitude"], 4), round(coords["longitude"], 4))
                        st.session_state["city"] = found["city"]
                        st.session_state["state"] = found["state"]
                        st.session_state["country"] = found["country"] or "India"
                        st.session_state["location_msg"] = (
                            "success", f"📍 Found you near {found['city'] or 'your area'}. "
                                       "Check the boxes below, then plan.")
                    except Exception as exc:
                        st.session_state["location_msg"] = ("error", f"Couldn't look up your place: {exc}")
                st.rerun()
        msg = st.session_state.get("location_msg")
        if msg:
            (st.success if msg[0] == "success" else st.error)(msg[1])
    city = st.text_input("City / town *", placeholder="e.g. Mysuru", key="city")
    state = st.text_input("State / region (optional)", placeholder="e.g. Karnataka", key="state")
    country = st.text_input("Country", value="India", key="country")
    people = st.number_input("Number of travellers", min_value=1, max_value=30, value=2, key="people")
    days = st.slider("Number of days", 1, 7, 3, key="days")
    budget = st.number_input("Total budget for the group (INR)", min_value=500, value=15000, step=500, key="budget")
    interests = st.multiselect("Interests", list(INTEREST_MAPPING.keys()),
                               default=["nature", "history", "food"], key="interests")
    travel_style = st.selectbox("Travel style", ["Relaxed", "Balanced", "Packed", "Budget", "Luxury"],
                                index=1, key="style")
    travel_mode = st.selectbox("Travel mode", ["Car", "Bike", "Public transport", "Walking"], key="mode")
    radius_km = st.slider("Search radius (km)", 2, 30, 6, key="radius")

    with st.expander("More options"):
        profile = st.multiselect("Travelling with", PROFILES, key="profile")
        diets = st.multiselect("Food preference", DIETS, key="diets")
        cuisines = st.multiselect("Favourite cuisines", list(CUISINE_OPTIONS), key="cuisines")
        price_level = st.slider("Destination price level (1 = India)", 0.5, 10.0,
                                float(price_level_for(country)), 0.5, key="price_level")
        include_stay = st.checkbox("Include the stay in the budget", value=False, key="include_stay")
        nights = st.number_input("Nights of stay", min_value=0, max_value=30, value=max(days - 1, 0), key="nights")
        stay_level = st.selectbox("Stay type", list(STAY_LEVELS), index=1, key="stay_level")
        live_routing = st.checkbox("Use live road distances (OSRM)", value=True, key="live_routing")
        use_ai = st.checkbox("Use Gemini AI (falls back to the offline planner)", value=ai_configured(), key="use_ai")

    stay_total = stay_cost(stay_level, nights, people, price_level) if include_stay else 0
    st.caption(f"≈ {inr(daily_budget_pp(max(budget - stay_total, 0), people, days))} per person per day for activities, "
               f"food and local travel" + (f" (after a {inr(stay_total)} stay estimate)." if stay_total else " (stay not included)."))
    plan_clicked = st.button("Plan my trip", type="primary", width="stretch", key="plan_button")

# ---------------- build plan ----------------
if plan_clicked:
    if not city.strip():
        st.sidebar.error("Please enter a city.")
    else:
        destination = ", ".join(x.strip() for x in (city, state, country) if x.strip())
        try:
            with st.spinner("Finding your destination..."):
                location = cached_geocode(destination)
                origin = (location["lat"], location["lon"])
            with st.spinner("Checking the weather..."):
                weather = cached_weather(location["lat"], location["lon"], days)
            with st.spinner("Discovering places..."):
                raw = cached_places(round(location["lat"], 3), round(location["lon"], 3),
                                    tuple(sorted(interests)), radius_km * 1000)
                places = apply_food_preferences(apply_profile(raw, profile), diets, cuisines)
                places = rank_places(places, interests, origin)
            if not places:
                st.error("No places found. Try a bigger radius, different interests or fewer filters.")
            else:
                style = pace_for(profile, travel_style)
                leg_limit = max_leg_km(profile)
                notes_list = profile_notes(profile, diets)
                notes_for_ai = "\n".join(notes_list) + ("\nDestination price level vs India: %s" % price_level if price_level != 1 else "")
                notice, itinerary, source = None, None, "smart offline planner"
                with st.spinner("Planning your itinerary..."):
                    if use_ai:
                        try:
                            itinerary = generate_itinerary(
                                location["short"], days, budget, interests, style, travel_mode, places,
                                weather["daily"], people, notes_for_ai)
                            source = f"{provider_label()} AI"
                        except Exception as exc:
                            notice = f"AI planner unavailable ({exc}). Used the smart offline planner instead."
                    if itinerary is None:
                        itinerary = build_basic_itinerary(
                            places, days, weather["daily"], style, origin, people, budget, travel_mode,
                            price_level, stay_total, leg_limit)
                    itinerary["tips"] = itinerary.get("tips", []) + notes_list
                plan_data = {
                    "inputs": {"days": days, "budget": budget, "people": people, "mode": travel_mode,
                               "style": style, "radius_km": radius_km, "price_level": price_level,
                               "stay_cost": stay_total, "stay_level": stay_level if include_stay else None,
                               "nights": nights if include_stay else 0, "live_routing": live_routing,
                               "max_leg_km": leg_limit, "country": country},
                    "profile": profile, "location": location, "weather": weather, "places": places,
                    "itinerary": itinerary, "source": source, "notice": notice,
                }
                with st.spinner("Calculating costs and routes..."):
                    refresh_costs(plan_data)
                st.session_state.plan = plan_data
                for stale in ("stays", "emergency", "wiki"):
                    st.session_state.pop(stale, None)
        except Exception as exc:
            st.error(f"Something went wrong: {exc}")

plan = st.session_state.get("plan")

if not plan:
    st.info("👈 Enter a city in the sidebar and click **Plan my trip**.")
    st.stop()

inputs = plan["inputs"]
daily_weather = plan["weather"]["daily"]
ctx = swap_context(plan)

# ---------------- results header ----------------
st.subheader(f"📍 {plan['location']['name']}")
st.markdown(f"[📍 Open destination in Google Maps]({plan['location']['google_maps_url']})  ·  "
            f"Itinerary by: **{plan['source']}**")
st.caption("Wrong city? Add the state and country in the sidebar and plan again.")
if plan["notice"]:
    st.warning(plan["notice"])

current = plan["weather"].get("current") or {}
if current:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Right now", f"{current.get('icon', '')} {current.get('summary', 'N/A')}")
    c2.metric("Temperature", f"{current.get('temperature', 'N/A')}°C")
    c3.metric("Feels like", f"{current.get('feels_like', 'N/A')}°C")
    c4.metric("Humidity", f"{current.get('humidity', 'N/A')}%")
    c5.metric("Wind", f"{current.get('wind_kmh', 'N/A')} km/h")

tab_plan, tab_weather, tab_places, tab_stay, tab_route, tab_shelter, tab_emergency, tab_pack, tab_saved = st.tabs(
    ["🗓️ Itinerary", "🌦️ Weather", "📌 Places", "🏨 Stays", "🚗 Routes", "🏠 Shelter",
     "🆘 Emergency", "🎒 Pack & export", "💾 Saved trips"]
)

# ----- itinerary -----
with tab_plan:
    summary = plan["itinerary"].get("summary")
    if summary:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Travellers", summary["people"])
        m2.metric("Estimated total", inr(summary["total"]))
        m3.metric("Per person", inr(summary["per_person"]))
        if summary["remaining"] is not None:
            m4.metric("Budget left", inr(summary["remaining"]))
        st.caption(f"Activities & food {inr(summary['activity_cost'])} · local transport {inr(summary['transport_cost'])}"
                   + (f" · stay {inr(summary['stay_cost'])}" if summary["stay_cost"] else " · stay not included")
                   + ". Rough estimates; travel to the destination is not included.")
        if summary["within_budget"] is False:
            st.warning(f"Estimated cost is {inr(-summary['remaining'])} over your {inr(summary['budget'])} budget. "
                       "Try the **Budget** style, fewer days, a smaller radius or a cheaper stay.")
    tip = best_day_tip(daily_weather)
    if tip:
        st.info(tip)

    for i, day in enumerate(plan["itinerary"]["days"]):
        forecast = daily_weather[i] if i < len(daily_weather) else None
        header = f"Day {day['day']}"
        if forecast:
            header += f" - {forecast['date']} - {forecast.get('icon', '')} {forecast['summary']}"
        st.markdown(f"### {header}")

        if forecast:
            severity = forecast.get("severity", "good")
            st.caption(
                f"{forecast['temp_min']}°C - {forecast['temp_max']}°C | "
                f"Rain chance {forecast['rain_probability']}% | Rain {forecast['rain_mm']} mm | "
                f"Sunrise {str(forecast.get('sunrise') or 'N/A')[-5:]} | Sunset {str(forecast.get('sunset') or 'N/A')[-5:]}")
            parts = forecast.get("parts") or {}
            if parts:
                st.caption("  ·  ".join(f"{n.title()} {parts[n]['icon']} {parts[n]['summary']}"
                                        for n in ("morning", "afternoon", "evening") if n in parts))
            (st.warning if severity == "bad" else st.info if severity == "iffy" else st.success)(SEVERITY_TEXT[severity])
            if severity == "bad" or is_bad_weather(forecast):
                if st.button(f"Replan Day {day['day']} for weather", key=f"replan_{i}"):
                    result = replan_day(day, forecast, plan["places"])
                    if result["changed"]:
                        day["activities"] = result["activities"]
                        refresh_costs(plan)
                        st.rerun()
                    else:
                        st.info(result["message"])

        if day["activities"]:
            t1, t2, _ = st.columns([1, 1, 2])
            if t1.button("🎲 Shuffle unlocked stops", key=f"shuffle_{i}"):
                shuffle_day(ctx, plan["itinerary"], i)
                refresh_costs(plan)
                st.rerun()
            if t2.button("🧭 Optimize stop order", key=f"optimize_{i}"):
                if optimize_day_order(ctx, plan["itinerary"], i):
                    refresh_costs(plan)
                    st.rerun()
                st.info("This order is already the shortest that still fits opening hours, daylight and weather.")

            for j, act in enumerate(day["activities"]):
                star = "⭐ " if act.get("famous") else ""
                lock = "🔒 " if act.get("locked") else ""
                link = f" · [📍 Google Maps]({act['google_maps_url']})" if act.get("google_maps_url") else ""
                st.markdown(f"**{act.get('time', '')}** {act.get('weather_icon', '')} — "
                            f"{lock}{star}**{md_escape(act.get('place', ''))}**{link}")
                bits = [act.get("type", ""), str(act.get("category", "")).replace("_", " ")] + list(act.get("labels", []))
                if act.get("travel_min") is not None:
                    bits.append(f"~{act['travel_min']} min from previous stop ({act['distance_km']} km"
                                + (", live route" if act.get("live_route") else "") + ")")
                bits.append(f"{inr(act.get('cost_per_person', 0))} per person")
                st.caption(" · ".join(b for b in bits if b))
                if act.get("open_ok") is False:
                    st.caption(f"⚠️ May be closed at this time (OpenStreetMap hours: {act.get('opening_hours')}). "
                               "Swap it or check before you go.")
                elif act.get("open_ok") is True:
                    st.caption(f"🕒 Open at this time ({act.get('opening_hours')})")
                if act.get("reason"):
                    st.markdown(f"*{md_escape(act['reason'])}*")

                with st.expander("Change or lock this stop"):
                    act["locked"] = st.checkbox("🔒 Keep this stop when shuffling", value=bool(act.get("locked")),
                                                key=f"lock_{i}_{j}")
                    options = alternatives(ctx, plan["itinerary"], i, j)
                    if options:
                        labels = [f"{o['name']} · {o.get('category', '').replace('_', ' ')} · {inr(o['cost_pp'])}/person"
                                  for o in options]
                        choice = st.selectbox("Swap with", labels, key=f"alt_{i}_{j}")
                        if st.button("Swap this stop", key=f"swap_{i}_{j}"):
                            swap_stop(ctx, plan["itinerary"], i, j, options[labels.index(choice)])
                            refresh_costs(plan)
                            st.rerun()
                    else:
                        st.caption("No other suitable place for this time slot.")
                if act.get("famous") and (act.get("wikidata") or act.get("wikipedia")):
                    with st.expander("ℹ️ About this place"):
                        wiki_cache = st.session_state.setdefault("wiki", {})
                        if st.button("Load info from Wikipedia", key=f"wiki_{i}_{j}"):
                            wiki_cache[act["place"]] = get_landmark_info(act.get("wikidata"), act.get("wikipedia")) or {}
                        info = wiki_cache.get(act["place"])
                        if info:
                            if info.get("image"):
                                st.image(info["image"], width=300)
                            st.write(info["summary"])
                            if info.get("url"):
                                st.markdown(f"[Read more on Wikipedia]({info['url']})")
                        elif info == {}:
                            st.caption("No Wikipedia summary found (or you are offline).")

            st.caption(f"Day estimate: activities & food {inr(day.get('activity_cost', 0))} + "
                       f"local transport {inr(day.get('transport_cost', 0))}")
            if day.get("route_url"):
                st.markdown(f"[🗺️ Open this day's route in Google Maps]({day['route_url']})")
            pts = [{"name": f"{n}. {a['place']}", "lat": a["lat"], "lon": a["lon"], "kind": a.get("category", "")}
                   for n, a in enumerate(day["activities"], 1) if a.get("lat") is not None]
            if pts:
                with st.expander("Show this day on the map"):
                    show_point_map(pts)
        else:
            st.write("Nothing planned (no suitable places left).")

    if plan["itinerary"].get("tips"):
        st.markdown("### 💡 Tips")
        for tip_text in plan["itinerary"]["tips"]:
            st.write(f"- {tip_text}")

    if st.button("💾 Save this trip", key="save_trip"):
        save_trip(plan)
        st.success("Trip saved to data/trips.json")

# ----- weather -----
with tab_weather:
    wdf = pd.DataFrame(daily_weather)
    if not wdf.empty:
        st.markdown("### Best days to visit")
        st.dataframe(pd.DataFrame([{"Day": r["day"], "Date": r["date"], "Comfort": f"{r['score']}/100",
                                    "Verdict": r["label"], "Why": r["reason"]} for r in rank_days(daily_weather)]),
                     width="stretch", hide_index=True)
        st.markdown("### Rain watch")
        st.caption("Checks the live forecast for the next 6 hours at your destination.")
        if st.button("Check rain in the next 6 hours", key="rain_watch"):
            try:
                fresh = get_weather(plan["location"]["lat"], plan["location"]["lon"], 1)
                alert = rain_alert(fresh["hourly"], fresh["current"]["time"])
                (st.warning if alert["alert"] else st.success)(alert["message"])
            except Exception as exc:
                st.error(f"Could not check the forecast: {exc}")
        st.markdown("### Daily forecast")
        show_cols = [c for c in ["date", "summary", "temp_min", "temp_max", "rain_probability", "rain_mm",
                                 "wind_max_kmh", "uv_index_max", "sunrise", "sunset"] if c in wdf.columns]
        st.dataframe(wdf[show_cols], width="stretch", hide_index=True)
        st.line_chart(wdf.set_index("date")[["temp_min", "temp_max"]])
        st.markdown("### Morning / afternoon / evening")
        rows = []
        for f in daily_weather:
            row = {"date": f["date"]}
            for n in ("morning", "afternoon", "evening"):
                p = (f.get("parts") or {}).get(n)
                row[n] = f"{p['icon']} {p['summary']} ({p['rain_mm']} mm)" if p else "N/A"
            rows.append(row)
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    hdf = pd.DataFrame(plan["weather"].get("hourly", []))
    if not hdf.empty:
        st.markdown("### Hourly forecast (next 48 hours)")
        st.dataframe(hdf.head(48), width="stretch", hide_index=True)
    st.caption(f"Source: {plan['weather'].get('source', 'Open-Meteo')}, for the destination's exact coordinates in "
               f"its local timezone ({plan['weather'].get('timezone', 'local')}). Current conditions are "
               "model-based, not a station reading; forecasts can change.")

# ----- places -----
with tab_places:
    places = plan["places"]
    outdoor = sum(1 for p in places if not p["indoor"])
    famous = [p for p in places if p.get("famous")]
    st.caption(f"{len(places)} places within {inputs['radius_km']} km: {outdoor} outdoor, "
               f"{len(places) - outdoor} indoor, {len(famous)} famous landmarks.")
    view = st.radio("Show", ["All", "⭐ Famous", "Outdoor", "Indoor", "Food"], horizontal=True, key="places_filter")
    shown = {"All": places, "⭐ Famous": famous, "Outdoor": [p for p in places if not p["indoor"]],
             "Indoor": [p for p in places if p["indoor"]],
             "Food": [p for p in places if p.get("category") in ("restaurant", "cafe", "fast_food", "food_court", "ice_cream")]}[view]
    st.markdown("### Map of the top places")
    rows = [{"name": plan["location"]["short"], "lat": plan["location"]["lat"],
             "lon": plan["location"]["lon"], "kind": "Destination"}]
    rows += [{"name": p["name"], "lat": p["lat"], "lon": p["lon"], "kind": p.get("category", "place")} for p in shown[:40]]
    show_point_map(rows)
    st.markdown("### Places and Google Maps links")
    for place in shown:
        link = place.get("google_maps_url") or google_maps_url(place["name"], place["lat"], place["lon"])
        star = "⭐ " if place.get("famous") else ""
        extra = (" · " + ", ".join(place["labels"])) if place.get("labels") else ""
        hours = f" · 🕒 {place['opening_hours']}" if place.get("opening_hours") else ""
        st.markdown(f"{star}**{md_escape(place['name'])}** · {place.get('category', 'place').replace('_', ' ')} · "
                    f"{'indoor' if place['indoor'] else 'outdoor'} · {place.get('distance_km', 'N/A')} km{extra}{hours} · "
                    f"[📍 Google Maps]({link})")
    if not shown:
        st.info("Nothing to show for this filter.")

# ----- stays -----
with tab_stay:
    if inputs["stay_level"]:
        st.info(f"Your budget includes {inputs['nights']} night(s) at a **{inputs['stay_level']}** level: about "
                f"{inr(inputs['stay_cost'])} for {inputs['people']} traveller(s).")
    else:
        st.caption("The stay is not in your budget. Turn on 'Include the stay in the budget' under More options.")
    stay_radius = st.slider("Search radius (km)", 1, 15, 5, key="stay_radius")
    stay_filter = st.selectbox("Show", ["Any"] + list(STAY_LEVELS), key="stay_filter")
    if st.button("Find places to stay", key="find_stays"):
        try:
            with st.spinner("Searching..."):
                st.session_state["stays"] = find_stays(plan["location"]["lat"], plan["location"]["lon"],
                                                       stay_radius * 1000, inputs["price_level"])
        except Exception as exc:
            st.error(f"Search failed: {exc}")
    stays = st.session_state.get("stays")
    if stays is not None:
        stays = [s for s in stays if stay_filter == "Any" or s["level"] == stay_filter]
        if not stays:
            st.info("No stays found. Try a larger radius or another type.")
        for s in stays:
            stars = f" · {s['stars']}★" if s.get("stars") else ""
            site = f" · [Website]({s['website']})" if s.get("website") else ""
            st.markdown(f"**{md_escape(s['name'])}** · {s['kind']}{stars} · {s['level']} · ~{inr(s['est_price'])}/{s['per']}/night "
                        f"· {s['distance_km']} km from centre{site} · [📍 Google Maps]({s['google_maps_url']})")
        if stays:
            show_point_map([{"name": s["name"], "lat": s["lat"], "lon": s["lon"], "kind": s["level"]} for s in stays])
        st.caption("Prices are rough estimates from the type and star rating, not live rates. Check booking sites.")

# ----- routes -----
with tab_route:
    names = [p["name"] for p in plan["places"]]
    if len(names) < 2:
        st.info("At least two mapped places are needed to calculate a route.")
    else:
        c1, c2 = st.columns(2)
        start_name = c1.selectbox("From", names, index=0)
        end_name = c2.selectbox("To", names, index=min(1, len(names) - 1))
        st.caption("Routes are calculated for driving (public OSRM server). Walking and transit routing are not "
                   "provided by this route engine.")
        if st.button("Get route", key="get_route"):
            start = next(p for p in plan["places"] if p["name"] == start_name)
            end = next(p for p in plan["places"] if p["name"] == end_name)
            try:
                route = get_route(start, end)
                m1, m2 = st.columns(2)
                m1.metric("Distance", f"{route['distance_km']} km")
                m2.metric("Drive time", f"{route['duration_min']} min")
                st.markdown(f"[🗺️ Open this route in Google Maps]"
                            f"({google_directions_url([(start['lat'], start['lon']), (end['lat'], end['lon'])])})")
                show_path_map(route["geometry"], start["lat"], start["lon"], zoom=10)
            except Exception as exc:
                st.error(f"Could not get route: {exc}")

# ----- shelter -----
with tab_shelter:
    st.write("Find cafes, museums, malls and more nearby to wait out the rain.")
    shelter_radius = st.slider("Radius (m)", 500, 5000, 2000, step=500, key="shelter_radius")
    if st.button("Find indoor places", key="find_shelter"):
        try:
            with st.spinner("Searching..."):
                found = find_indoor_places(plan["location"]["lat"], plan["location"]["lon"], shelter_radius)
            if found:
                for item in found:
                    st.markdown(f"**{md_escape(item['name'])}** · {str(item.get('category', '')).replace('_', ' ')} · "
                                f"[📍 Google Maps]({item['google_maps_url']})")
                show_point_map([{**item, "kind": item.get("category", "")} for item in found])
            else:
                st.info("Nothing found. Try a larger radius.")
        except Exception as exc:
            st.error(f"Search failed: {exc}")

# ----- emergency -----
with tab_emergency:
    st.markdown("### Emergency numbers")
    for label, number in emergency_numbers(inputs.get("country")):
        st.markdown(f"- **{label}:** {number}")
    st.caption("Numbers can change, so double-check them before you travel.")
    em_radius = st.slider("Search radius (km)", 1, 15, 5, key="em_radius")
    if st.button("Find hospitals, pharmacies, police and ATMs", key="find_emergency"):
        try:
            with st.spinner("Searching..."):
                st.session_state["emergency"] = find_emergency_places(
                    plan["location"]["lat"], plan["location"]["lon"], em_radius * 1000)
        except Exception as exc:
            st.error(f"Search failed: {exc}")
    found_em = st.session_state.get("emergency")
    if found_em is not None:
        if not found_em:
            st.info("Nothing found. Try a larger radius.")
        for label in dict.fromkeys(item["label"] for item in found_em):
            st.markdown(f"**{label}s**")
            for item in [x for x in found_em if x["label"] == label]:
                phone = f" · 📞 {item['phone']}" if item.get("phone") else ""
                st.markdown(f"- {md_escape(item['name'])} · {item['distance_km']} km{phone} · "
                            f"[📍 Google Maps]({item['google_maps_url']})")
        if found_em:
            show_point_map([{"name": x["name"], "lat": x["lat"], "lon": x["lon"], "kind": x["label"]} for x in found_em])

# ----- pack & export -----
with tab_pack:
    st.markdown("### Packing list")
    st.caption("Built from your forecast, the places in your plan and who is travelling.")
    for group, items in packing_list(daily_weather, plan["itinerary"], plan["profile"]).items():
        st.markdown(f"**{group}**")
        for k, item in enumerate(items):
            st.checkbox(item, key=f"pack_{group}_{k}")
    st.markdown("### Download your plan")
    export_plan = dict(plan)
    try:
        st.download_button("📄 Download PDF", itinerary_to_pdf(export_plan), file_name="trip-plan.pdf",
                           mime="application/pdf", key="dl_pdf")
        st.download_button("📅 Download calendar file (.ics)", itinerary_to_ics(export_plan),
                           file_name="trip-plan.ics", mime="text/calendar", key="dl_ics")
        st.caption("Open the .ics file to add every stop to Google Calendar, Apple Calendar or Outlook.")
    except Exception as exc:
        st.error(f"Could not create the download: {exc}")

# ----- saved trips -----
with tab_saved:
    trips = load_trips()["trips"]
    if not trips:
        st.info("No saved trips yet.")
    for trip in reversed(trips):
        with st.expander(f"{trip['destination']} - {trip['days']} days (saved {trip['saved_at']})"):
            st.write(f"Travellers: {trip.get('people', 1)} · Budget: INR {trip['budget']}")
            for day in trip["itinerary"]["days"]:
                st.markdown(f"**Day {day['day']}**")
                for a in day["activities"]:
                    st.write(f"- {a.get('time', '')} {a.get('place', '')} ({a.get('type', '')})")
