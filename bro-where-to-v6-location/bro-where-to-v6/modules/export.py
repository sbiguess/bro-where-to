"""Download the itinerary as a PDF or a calendar (.ics) file."""
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone

from fpdf import FPDF

from modules.extras import packing_list


def _txt(value):
    """Make text safe for the PDF's built-in font (Latin-1 only)."""
    value = str(value if value is not None else "").replace("₹", "INR ").replace("⭐", "*")
    return unicodedata.normalize("NFKD", value).encode("latin-1", "ignore").decode("latin-1")


def _day_date(plan, index):
    daily = plan.get("weather", {}).get("daily", [])
    if index < len(daily) and daily[index].get("date"):
        return date.fromisoformat(daily[index]["date"])
    return date.today() + timedelta(days=index)


def itinerary_to_pdf(plan):
    itinerary, inputs = plan["itinerary"], plan["inputs"]
    daily = plan.get("weather", {}).get("daily", [])
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    def line(text, size=10, style="", height=6, link=None, color=(0, 0, 0)):
        pdf.set_font("Helvetica", style, size)
        pdf.set_text_color(*color)
        if link:
            pdf.cell(0, height, _txt(text), new_x="LMARGIN", new_y="NEXT", link=link)
        else:
            pdf.multi_cell(0, height, _txt(text), new_x="LMARGIN", new_y="NEXT")

    line(f"Trip plan: {plan['location']['short']}", 20, "B", 11)
    line(plan["location"]["name"], 10, "", 6, color=(90, 90, 90))
    line(f"{inputs['days']} days | {inputs['people']} traveller(s) | budget INR {inputs['budget']:,} | "
         f"{inputs['style']} style | {inputs['mode']}", 10, "", 6)
    summary = itinerary.get("summary")
    if summary:
        line(f"Estimated cost: INR {summary['total']:,} (activities & food {summary['activity_cost']:,}, "
             f"transport {summary['transport_cost']:,}, stay {summary['stay_cost']:,}) = "
             f"INR {summary['per_person']:,} per person", 10, "B", 7)
    pdf.ln(2)

    for i, day in enumerate(itinerary["days"]):
        f = daily[i] if i < len(daily) else None
        head = f"Day {day['day']}"
        if f:
            head += f" - {f['date']} - {f['summary']}, {f['temp_min']}-{f['temp_max']} C, rain {f['rain_probability']}%"
        line(head, 13, "B", 9)
        for act in day["activities"]:
            line(f"{act.get('time', '')}  {act.get('place', '')}  ({act.get('type', '')}, "
                 f"{str(act.get('category', '')).replace('_', ' ')})", 11, "B", 7)
            detail = act.get("reason", "")
            if act.get("travel_min") is not None:
                detail += f"  [{act['travel_min']} min, {act['distance_km']} km from previous stop]"
            detail += f"  INR {act.get('cost_per_person', 0)} per person"
            line(detail, 9, "", 5, color=(70, 70, 70))
            if act.get("google_maps_url"):
                line("Open in Google Maps", 9, "U", 5, link=act["google_maps_url"], color=(20, 80, 200))
        line(f"Day estimate: activities INR {day.get('activity_cost', 0):,} + transport INR "
             f"{day.get('transport_cost', 0):,}", 9, "I", 6)
        if day.get("route_url"):
            line("Open this day's route in Google Maps", 9, "U", 5, link=day["route_url"], color=(20, 80, 200))
        pdf.ln(2)

    if itinerary.get("tips"):
        line("Tips", 13, "B", 9)
        for tip in itinerary["tips"]:
            line(f"- {tip}", 10)
        pdf.ln(2)

    packing = packing_list(daily, itinerary, plan.get("profile", ()))
    line("Packing list", 13, "B", 9)
    for group, items in packing.items():
        line(group, 11, "B", 7)
        for item in items:
            line(f"[ ] {item}", 10, "", 5)
    pdf.ln(3)
    line("Costs are rough estimates (stay and travel to the destination may be excluded). Weather is a model "
         "forecast. Place data from OpenStreetMap. Check opening hours before you go.", 8, "I", 4, color=(110, 110, 110))
    return bytes(pdf.output())


def _ics_escape(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r", "").replace("\n", "\\n"))


def _fold(line):
    """Fold long lines at 74 characters as the iCalendar spec requires."""
    parts = [line[i:i + 74] for i in range(0, len(line), 74)] or [""]
    return "\r\n ".join(parts)


def itinerary_to_ics(plan):
    """One calendar event per stop (floating local time, so it shows at the right hour anywhere)."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Bro Where To//Trip Planner//EN", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_ics_escape('Trip to ' + plan['location']['short'])}"]
    for i, day in enumerate(plan["itinerary"]["days"]):
        day_date = _day_date(plan, i)
        for act in day["activities"]:
            try:
                hour, minute = (int(x) for x in act.get("time", "09:00").split(":"))
            except ValueError:
                hour, minute = 9, 0
            start = datetime.combine(day_date, datetime.min.time()) + timedelta(hours=hour, minutes=minute)
            minutes = 60 if act.get("category") in ("restaurant", "cafe", "fast_food", "food_court", "ice_cream") else 90
            end = start + timedelta(minutes=minutes)
            description = f"{act.get('reason', '')} | about INR {act.get('cost_per_person', 0)} per person"
            if act.get("google_maps_url"):
                description += f" | {act['google_maps_url']}"
            event = ["BEGIN:VEVENT", f"UID:{uuid.uuid4()}@bro-where-to", f"DTSTAMP:{stamp}",
                     f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}", f"DTEND:{end.strftime('%Y%m%dT%H%M%S')}",
                     f"SUMMARY:{_ics_escape(act.get('place', 'Stop'))}",
                     f"LOCATION:{_ics_escape(act.get('place', ''))}",
                     f"DESCRIPTION:{_ics_escape(description)}"]
            if act.get("lat") is not None and act.get("lon") is not None:
                event.append(f"GEO:{float(act['lat']):.6f};{float(act['lon']):.6f}")
            event.append("END:VEVENT")
            lines += event
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
