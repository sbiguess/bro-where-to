# Bro, Where To?

Weather-aware trip planner with a budget, built with Streamlit, OpenStreetMap, Open-Meteo and OSRM.
No login and no paid keys needed. Gemini AI is optional: without a key the **smart offline planner**
builds the itinerary.

## Features
**Planning**
- City, state, country, travellers, days, group budget (INR), interests, travel style and mode.
- Smart offline planner: balanced sights / food / evening mix, weather-aware per morning, afternoon and
  evening, respects **opening hours** and **daylight**, evening stop timed around **sunset**, stops grouped by
  distance, famous landmarks first, and the best-weather days get the outdoor highlights.
- **Traveller profiles** (kids, senior citizens, limited mobility): relaxed pace, shorter hops, unsuitable
  places removed. **Food preferences**: vegetarian / vegan / halal and favourite cuisines (where OpenStreetMap has tags).
- **Real road distances and drive times** (OSRM) with a safe fallback to estimates.

**Budget**
- Per-stop costs, local transport by group size and mode, optional **stay** estimate, per-person split,
  over-budget warnings, and a **destination price level** (preset for many countries, adjustable).

**Control**
- **Swap** any stop for a suitable alternative, **lock** stops you like, **shuffle** the rest of a day,
  **optimise the stop order** to shorten the route, replan a rainy day to indoor stops.

**Information**
- Accurate weather for the exact coordinates: current conditions, daily, hourly and part-of-day forecast,
  sunrise/sunset, UV, wind, **best days to visit** and a **rain watch** for the next 6 hours.
- English place names, a Google Maps link beside every place and a multi-stop route link per day.
- **Wikipedia summary and photo** for famous landmarks, **places to stay**, **emergency numbers and nearby
  hospitals / pharmacies / police / ATMs**, indoor shelter search.
- **Packing list** from the forecast, your stops and who is travelling.
- **Download** the plan as a **PDF** or a **calendar (.ics)** file; save trips locally.

## Setup (Windows)
1. Open this folder in VS Code (the folder that directly contains `app.py`).
2. Optional AI: copy `.env.example` to `.env` and put your Gemini key in it.
3. In the terminal:
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```
Mac/Linux: activate with `source .venv/bin/activate`. Run the tests with `pytest`.
Restart the app after changing `.env`. Never share your `.env` or API key.

## Notes and limits
- Place data, opening hours, diet and accessibility tags come from OpenStreetMap, which has gaps. Places with
  unknown hours are never excluded; always check before you go.
- Public map servers are sometimes busy. The app tries several and remembers results; if all fail, wait a
  minute or lower the search radius.
- Weather is a model forecast (Open-Meteo), not a station reading. Costs and stay prices are rough estimates,
  and country price levels are approximate. Routes use the public OSRM driving router.
