"""
Portal Profile Service — parses the SRM Student Portal personal details HTML.
"""
import re
from bs4 import BeautifulSoup


class PortalProfileService:
    @staticmethod
    def parse(html: str) -> dict | None:
        """Extract student profile fields from the portal personal details page."""
        if not html:
            return None
        soup = BeautifulSoup(html, "lxml")

        profile = {
            "name": "",
            "regNo": "",
            "batch": "N/A",
            "semester": "N/A",
            "dept": "N/A",
            "section": "N/A",
            "mobile": "N/A",
            "program": "N/A",
            "email": "",
        }

        def _get_value(label: str) -> str:
            node = soup.find(string=lambda t: t and label.lower() in t.lower())
            if not node:
                return ""
            td = node.find_parent("td")
            if not td:
                return ""
            sibling = td.find_next_sibling("td")
            if not sibling:
                return ""
            return re.sub(r"\s+", " ", sibling.get_text()).strip()

        profile["name"] = _get_value("Student Name") or _get_value("Name")
        profile["regNo"] = _get_value("Registration Number") or _get_value("Register No")
        profile["mobile"] = _get_value("Mobile") or _get_value("Phone")
        profile["email"] = _get_value("Email")
        profile["program"] = _get_value("Programme") or _get_value("Program")
        profile["dept"] = _get_value("Department")
        profile["semester"] = _get_value("Semester")
        profile["batch"] = _get_value("Batch")

        return profile if any(profile.values()) else None
