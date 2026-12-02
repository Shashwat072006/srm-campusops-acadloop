"""
Portal Timetable Service — parses the SRM Student Portal timetable HTML.
Returns (schedule_dict, course_map_dict).
"""
import re
from bs4 import BeautifulSoup


class PortalTimetableService:
    @staticmethod
    def parse(html: str) -> tuple[dict, dict]:
        """
        Returns:
            schedule  — {day_name: {time_slot: {course, code, type, room, faculty}}}
            course_map — {slot_code: course_info}
        """
        schedule: dict = {}
        course_map: dict = {}
        if not html:
            return schedule, course_map

        soup = BeautifulSoup(html, "lxml")

        # Find the timetable table (contains "Day" and time headers)
        grid_table = None
        for table in soup.find_all("table"):
            txt = table.get_text().lower()
            if "day 1" in txt and (":" in txt or "am" in txt or "pm" in txt):
                grid_table = table
                break
        if not grid_table:
            return schedule, course_map

        rows = grid_table.find_all("tr")
        if not rows:
            return schedule, course_map

        # Extract time headers from first row
        time_headers = []
        header_cells = rows[0].find_all(["td", "th"])
        for cell in header_cells:
            txt = cell.get_text(strip=True)
            if re.search(r"\d{1,2}:\d{2}", txt) or re.search(r"\d{1,2}(AM|PM)", txt, re.I):
                time_headers.append(txt)

        for row in rows[1:]:
            cols = row.find_all("td")
            if not cols:
                continue
            day_text = cols[0].get_text(strip=True)
            day_match = re.search(r"Day\s*(\d+)", day_text, re.I)
            if not day_match:
                continue
            day_name = f"Day {day_match.group(1)}"
            schedule[day_name] = {}

            data_cells = cols[1:]
            for i, cell in enumerate(data_cells):
                if i >= len(time_headers):
                    break
                raw_slot = cell.get_text(strip=True)
                slot_code = raw_slot.split("/")[0].strip()
                if not slot_code or slot_code in ("-", ""):
                    continue

                is_practical = slot_code.upper().startswith(("P", "L"))
                entry = {
                    "slot": slot_code,
                    "course": slot_code,
                    "code": slot_code,
                    "type": "Practical" if is_practical else "Theory",
                    "room": "TBA",
                    "faculty": "TBA",
                    "time": time_headers[i],
                }
                schedule[day_name][time_headers[i]] = entry
                course_map[slot_code] = entry

        return schedule, course_map
