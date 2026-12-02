"""
AcadLoop — Academia URLs and configuration.
Mirrors the original core/config.py from the academia scraper.
"""

BASE_URL = "https://academia.srmist.edu.in"

URLS = {
    "profile":    "/#Q/StudentCourseRegistration",
    "attendance": "/#Q/StudentAttendance",
    "grid_base":  "/#Q/Timetable_",  # append e.g. Batch_1
    "planner":    "/#Q/StudentAcademicCalender",
    "marks":      "/#Q/StudentTestPerformance",
}
