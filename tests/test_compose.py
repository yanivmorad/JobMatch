"""
F22 (T7): docker-compose.yml פרסם את app כ-"8000:8000", כלומר על כל הממשקים של המחשב. בלי API_TOKEN
כל מי שברשת המקומית הגיע ל-API ולקורות החיים (כמו F1 ב-run_server.bat). כל פורט שמפורסם חייב
להתחיל ב-127.0.0.1:.

הקריאה בלי PyYAML: הוא לא בקבצי הנעילה (requirements*.txt), וב-CI הוא לא מותקן. קובץ ה-compose
פשוט מספיק כדי לקרוא את רשימות ה-ports לפי ההזחה.
"""
import re
from pathlib import Path

import pytest

COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.yml"


def published_ports(text: str) -> list:
    """כל הפריטים ברשימות ports: (בכל שירות). צורה ארוכה (target/published) מוחזרת כמילון."""
    ports, lines = [], text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)ports:\s*(#.*)?$", line)
        if not m:
            continue
        indent = len(m.group(1))
        long_item = None
        for item in lines[i + 1:]:
            if not item.strip() or item.strip().startswith("#"):
                continue
            item_indent = len(item) - len(item.lstrip())
            if item_indent <= indent and not item.lstrip().startswith("-"):
                break
            if item_indent < indent:
                break
            stripped = item.strip()
            if stripped.startswith("-"):
                value = stripped[1:].strip()
                if re.match(r"^[a-z_]+:\s", value):  # צורה ארוכה: - target: 8000
                    long_item = {}
                    ports.append(long_item)
                    key, _, val = value.partition(":")
                    long_item[key.strip()] = val.strip().strip("\"'")
                else:
                    long_item = None
                    ports.append(value.split("#")[0].strip().strip("\"'"))
            elif long_item is not None:
                key, _, val = stripped.partition(":")
                long_item[key.strip()] = val.strip().strip("\"'")
            else:
                break
    return ports


def localhost_only(port) -> bool:
    if isinstance(port, dict):
        return port.get("host_ip") == "127.0.0.1"
    return str(port).startswith("127.0.0.1:")


def test_every_published_port_is_on_localhost():
    ports = published_ports(COMPOSE.read_text(encoding="utf-8"))
    # db ו-app: אם הקריאה מפספסת את הרשימות, הבדיקה לא עוברת בשקט
    assert len(ports) >= 2, ports
    exposed = [p for p in ports if not localhost_only(p)]
    assert not exposed, f"ports published on every interface: {exposed}"


SERVICE = """services:
  app:
    build: .
    ports:
{ports}
    restart: unless-stopped
"""


@pytest.mark.parametrize(
    "ports, ok",
    [
        ('      - "8000:8000"', False),  # הערך הישן (F22)
        ("      - 8000:8000", False),
        ('      - "0.0.0.0:8000:8000"', False),
        ('      - "127.0.0.1:8000:8000"', True),
        ('      - "127.0.0.1:5434:5432"\n      - "8001:8001"', False),
        ("      - target: 8000\n        published: 8000", False),
        ("      - target: 8000\n        host_ip: 127.0.0.1\n        published: 8000", True),
    ],
)
def test_check_catches_ports_open_to_the_network(ports, ok):
    found = published_ports(SERVICE.format(ports=ports))
    assert found, "no ports parsed"
    assert all(localhost_only(p) for p in found) is ok
