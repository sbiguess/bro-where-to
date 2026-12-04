"""Best days to visit and the weather/activity-based packing list."""


def day_comfort(forecast):
    """0-100: how pleasant a day is for being outdoors."""
    score = 100.0
    rain_mm = forecast.get("rain_mm") or 0
    prob = forecast.get("rain_probability") or 0
    score -= min(rain_mm * 4, 50) + prob * 0.3
    tmax, tmin = forecast.get("temp_max"), forecast.get("temp_min")
    if tmax is not None and tmax > 30:
        score -= (tmax - 30) * 3
    if tmin is not None and tmin < 15:
        score -= (15 - tmin) * 2
    if (forecast.get("uv_index_max") or 0) >= 9:
        score -= 5
    wind = forecast.get("wind_max_kmh") or 0
    if wind > 35:
        score -= (wind - 35) * 0.5
    return max(0, min(100, round(score)))


def rank_days(daily):
    """Days sorted best-first with a label and a short reason."""
    ranked = []
    for i, f in enumerate(daily, start=1):
        score = day_comfort(f)
        label = "Great" if score >= 75 else "Good" if score >= 55 else "Fair" if score >= 35 else "Poor"
        reason = (f"{f.get('summary', '')}, {f.get('temp_min')}-{f.get('temp_max')}°C, "
                  f"{f.get('rain_probability') or 0}% rain chance, {f.get('rain_mm') or 0} mm")
        ranked.append({"day": i, "date": f.get("date"), "score": score, "label": label, "reason": reason})
    return sorted(ranked, key=lambda r: -r["score"])


def best_day_tip(daily):
    if len(daily) < 2:
        return None
    ranked = rank_days(daily)
    best, worst = ranked[0], ranked[-1]
    if best["score"] - worst["score"] < 15:
        return None
    return (f"Best weather: day {best['day']} ({best['label']}). Keep outdoor highlights for it; "
            f"day {worst['day']} looks {worst['label'].lower()}, so plan indoor stops.")


def packing_list(daily, itinerary, profile=()):
    """{group: [items]} from the forecast, the planned stops and who is travelling."""
    groups = {
        "Essentials": ["Government photo ID (original + a copy)", "Phone, charger and power bank",
                       "Some cash plus UPI / cards", "Reusable water bottle",
                       "Basic first-aid kit and any regular medicines"],
        "Weather": [], "Activities": [], "Travellers": [],
    }

    def add(group, item):
        if item not in groups[group]:
            groups[group].append(item)

    for f in daily:
        if (f.get("rain_mm") or 0) >= 2 or (f.get("rain_probability") or 0) >= 60:
            add("Weather", "Umbrella or light raincoat")
            add("Weather", "Waterproof pouch for phone and documents")
        if f.get("severity") == "bad":
            add("Weather", "Waterproof footwear and a spare set of clothes")
        if (f.get("uv_index_max") or 0) >= 6:
            add("Weather", "Sunscreen (SPF 30+), cap and sunglasses")
        if (f.get("temp_max") or 0) >= 32:
            add("Weather", "Light cotton clothes")
            add("Weather", "ORS / electrolyte sachets")
        tmin = f.get("temp_min")
        if tmin is not None and tmin <= 8:
            add("Weather", "Warm layers and gloves")
        elif tmin is not None and tmin <= 15:
            add("Weather", "Light jacket or sweater")
        if (f.get("wind_max_kmh") or 0) >= 35:
            add("Weather", "Windbreaker")

    categories = {a.get("category") for d in itinerary.get("days", []) for a in d.get("activities", [])}
    if categories & {"park", "garden", "viewpoint", "peak", "waterfall", "nature_reserve", "beach", "fort", "ruins"}:
        add("Activities", "Comfortable walking shoes")
    if categories & {"park", "garden", "nature_reserve"}:
        add("Activities", "Mosquito repellent")
    if categories & {"waterfall", "peak", "camp_site"}:
        add("Activities", "Shoes with good grip")
    if "beach" in categories:
        add("Activities", "Swimwear, towel and flip-flops")
    if "place_of_worship" in categories:
        add("Activities", "Modest clothing covering shoulders and knees, easy-to-remove shoes")
    if categories & {"museum", "gallery", "mall"}:
        add("Activities", "A light layer for air-conditioned places")

    if "Kids" in profile:
        add("Travellers", "Snacks, wet wipes and spare clothes for the kids")
        add("Travellers", "Contact details written on a card or wristband for each child")
    if "Senior citizens" in profile:
        add("Travellers", "Regular medicines and prescriptions in hand luggage")
        add("Travellers", "Walking stick or support if used, and a foldable seat cushion")
    if "Limited mobility" in profile:
        add("Travellers", "Mobility aids and spare batteries or parts")
        add("Travellers", "Call venues beforehand to confirm step-free access")
    return {k: v for k, v in groups.items() if v}
