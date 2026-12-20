"""Optional LocalStack/DynamoDB seeding script using real current time and coordinates."""

from datetime import datetime, timedelta
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core import db
from backend.handlers.api import create_alert_entry, handle_create_or_update_plan


def seed_sample_room():
    """Create TableSyncPlans if LocalStack is running and seed an example global room."""
    table_ready = db.ensure_table_exists()
    event_dt = (datetime.now() + timedelta(hours=2)).replace(second=0, microsecond=0)

    created = handle_create_or_update_plan(
        {
            "create_new": True,
            "occasion": "Dinner",
            "event_datetime": event_dt.strftime("%Y-%m-%dT%H:%M"),
            "grace_period_mins": 15,
            "parking_buffer_mins": 10,
            "participants": [
                {
                    "id": "p-1",
                    "name": "Aarav",
                    "origin": {
                        "label": "Shoreditch, London",
                        "lat": 51.5229,
                        "lng": -0.0777,
                    },
                    "mode": "metro",
                    "is_host": True,
                },
                {
                    "id": "p-2",
                    "name": "Rohan",
                    "origin": {
                        "label": "Camden Town, London",
                        "lat": 51.5390,
                        "lng": -0.1426,
                    },
                    "mode": "bike",
                    "is_host": False,
                },
                {
                    "id": "p-3",
                    "name": "Priya",
                    "origin": {
                        "label": "Brixton, London",
                        "lat": 51.4613,
                        "lng": -0.1156,
                    },
                    "mode": "car",
                    "is_host": False,
                },
            ],
        }
    )

    plan = created["plan"]
    create_alert_entry(
        source="SeedLocalScript",
        severity="INFO",
        plan_id=plan["plan_id"],
        restaurant_name=plan["venue_name"],
        overall_status=plan["overall_status"],
        zone=plan["venue_zone"],
        delay_mins=0,
        message=f"Created room {plan['plan_id']} for {plan['occasion']} ({plan['reservation_time_display']}).",
    )

    print(f"Storage mode : {created['storage_mode']} (table ready: {table_ready})")
    print(f"Geo provider : {created['geo_provider_label']}")
    print(f"Room ID      : {plan['plan_id']} (host_token={created['host_token']})")
    print(f"Share link   : /?plan={plan['plan_id']}")


if __name__ == "__main__":
    seed_sample_room()
