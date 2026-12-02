import subprocess
import time

runs = [
    ('auto', 'http://127.0.0.1:8000/'),
    ('dawn', 'http://127.0.0.1:8000/?test_theme=dawn'),
    ('day', 'http://127.0.0.1:8000/?test_theme=day'),
    ('sunset', 'http://127.0.0.1:8000/?test_theme=sunset'),
    ('night', 'http://127.0.0.1:8000/?test_theme=night'),
]

for name, url in runs:
    out_file = f"C:\\Users\\shash\\.gemini\\antigravity-ide\\brain\\085cca30-2384-41e4-8d24-65e1c361c9d9\\theme_{name}.png"
    cmd = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--window-size=1536,864",
        "--virtual-time-budget=2000",
        f"--screenshot={out_file}",
        url
    ]
    subprocess.run(cmd, check=True)
    print(f"Captured {name} to {out_file}")
