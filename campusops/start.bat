@echo off
echo =====================================
echo  SRM CampusOps + AcadLoop Backend
echo =====================================

:: Seed database if it doesn't exist
if not exist campusops.db (
    echo [*] First run - seeding database...
    python seed.py
)

echo [*] Starting server at http://localhost:8000
echo [*] API docs at http://localhost:8000/docs
echo.
uvicorn main:app --reload --host 0.0.0.0 --port 8000
