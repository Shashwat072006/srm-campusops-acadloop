"""
Attendance Service — wrapper that re-exports the v2 parser.
The main.py imports AttendanceService from this module.
"""
from acadloop.services.attendance_service_v2 import AttendanceService  # noqa: F401
