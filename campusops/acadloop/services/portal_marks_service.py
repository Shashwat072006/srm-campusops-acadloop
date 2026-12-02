"""
Portal Marks Service — parses the SRM Student Portal internal marks HTML.
"""
import re
from bs4 import BeautifulSoup


class PortalMarksService:
    @staticmethod
    def parse_main(html: str) -> list:
        """Parse the main marks listing page — returns list of subjects with subjectId."""
        subjects = []
        if not html:
            return subjects
        soup = BeautifulSoup(html, "lxml")
        for row in soup.find_all("tr"):
            cols = row.find_all("td")
            if len(cols) < 4:
                continue
            code = cols[0].get_text(strip=True)
            if not re.match(r"^[A-Z0-9]{6,12}$", code):
                continue
            title = cols[1].get_text(strip=True)
            c_type = cols[2].get_text(strip=True)

            # Extract subjectId from a hidden input or data attribute
            subject_id = None
            inp = row.find("input", {"name": re.compile(r"hdnSubjectId", re.I)})
            if inp:
                subject_id = inp.get("value")
            status_inp = row.find("input", {"name": re.compile(r"status", re.I)})
            status_val = status_inp.get("value", "2") if status_inp else "2"

            subjects.append({
                "courseCode": code,
                "title": title,
                "type": c_type,
                "performance": "N/A",
                "assessments": [],
                "totalMarkGot": None,
                "totalMaxMarks": None,
                "subjectId": subject_id,
                "status": status_val,
            })
        return subjects

    @staticmethod
    def parse_inner(html: str) -> list:
        """Parse the inner marks detail page for a single subject."""
        assessments = []
        if not html:
            return assessments
        soup = BeautifulSoup(html, "lxml")
        for row in soup.find_all("tr"):
            cols = row.find_all("td")
            if len(cols) < 3:
                continue
            title = cols[0].get_text(strip=True)
            if not title or title.lower() in ("test", "assessment", ""):
                continue
            try:
                got = cols[1].get_text(strip=True)
                total = cols[2].get_text(strip=True)
                assessments.append({"title": title, "marks": got, "total": total})
            except Exception:
                pass
        return assessments
