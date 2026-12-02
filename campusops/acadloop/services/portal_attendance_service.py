"""
Portal Attendance Service — parses the SRM Student Portal attendance HTML.
Returns (courses, monthly_summary).
"""
import re
from bs4 import BeautifulSoup


class PortalAttendanceService:
    @staticmethod
    def parse(html: str) -> tuple[list, list]:
        """
        Returns:
            courses  — list of dicts with code, title, category, slot,
                       conducted, absent, percent
            monthly  — list of monthly breakdown dicts (may be empty)
        """
        courses = []
        monthly = []
        if not html:
            return courses, monthly

        soup = BeautifulSoup(html, "lxml")

        # ── Course-level attendance ───────────────────────────────────────────
        for row in soup.find_all("tr"):
            cols = row.find_all("td")
            if len(cols) < 6:
                continue
            code_text = cols[0].get_text(strip=True)
            # Course codes: 8-12 uppercase alphanumeric chars
            if not re.match(r"^[A-Z0-9]{6,14}", code_text):
                continue
            try:
                code = re.sub(r"Regular.*", "", code_text).strip()
                title = cols[1].get_text(strip=True)
                category = cols[2].get_text(strip=True) if len(cols) > 2 else ""
                slot = cols[4].get_text(strip=True) if len(cols) > 4 else ""

                # Try to find conducted/absent/percent in last columns
                pct_text = ""
                conducted = 0
                absent = 0
                percent = 0.0

                # Look for percentage in last few cols
                for i in range(len(cols) - 1, max(len(cols) - 5, -1), -1):
                    txt = cols[i].get_text(strip=True).replace("%", "")
                    try:
                        percent = float(txt)
                        # conducted/absent usually 2 cols before percent
                        if i >= 2:
                            conducted = int(cols[i - 2].get_text(strip=True))
                            absent = int(cols[i - 1].get_text(strip=True))
                        break
                    except ValueError:
                        continue

                courses.append({
                    "code": code,
                    "title": title,
                    "category": category,
                    "slot": slot,
                    "conducted": conducted,
                    "absent": absent,
                    "percent": percent,
                })
            except Exception:
                pass

        return courses, monthly
