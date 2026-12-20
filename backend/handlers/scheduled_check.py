"""EventBridge-triggered Lambda handler to monitor plans and emit risk alerts."""

import logging

from backend.core import db
from backend.core.sync_engine import evaluate_plan_sync
from backend.handlers.api import create_alert_entry

logger = logging.getLogger("table_traffic_sync.scheduled")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)


def run_scheduled_check(current_time=None):
    """Evaluate all active dinner plans and log new AT_RISK / MISSED_GRACE alerts."""
    stored_plans = db.list_plans()
    evaluated_plans = []
    alerts_generated = []

    for i in range(len(stored_plans)):
        evaluated = evaluate_plan_sync(stored_plans[i], current_time=current_time)
        evaluated_plans.append(evaluated)

        if evaluated["overall_status"] in ("AT_RISK", "MISSED_GRACE"):
            flagged_guests = [
                f"{p['name']} ({p['mode'].title()} · {p['origin_zone']})"
                for p in evaluated["participants"]
                if p["status"] in ("AT_RISK", "MISSED_GRACE")
            ]
            severity = (
                "CRITICAL"
                if evaluated["overall_status"] == "MISSED_GRACE"
                else "WARNING"
            )
            message = (
                f"Scheduled EventBridge check: {evaluated['venue_name']} at "
                f"{evaluated['reservation_time_display']} is {evaluated['overall_status']}. "
                f"Bottleneck: {', '.join(flagged_guests)}."
            )
            alert_entry = create_alert_entry(
                source="EventBridgeScheduledCheck",
                severity=severity,
                plan_id=evaluated["plan_id"],
                restaurant_name=evaluated["venue_name"],
                overall_status=evaluated["overall_status"],
                zone=evaluated.get("bottleneck_zone"),
                delay_mins=0,
                affected_cars=flagged_guests,
                message=message,
            )
            alerts_generated.append(alert_entry)
            logger.warning(message)
        else:
            logger.info(
                "Scheduled EventBridge check: %s is ON_TRACK (margin %s mins).",
                evaluated["venue_name"],
                evaluated["min_grace_margin_mins"],
            )

    return {
        "checked_plans": len(evaluated_plans),
        "alerts_generated": len(alerts_generated),
        "alerts": alerts_generated,
        "storage_mode": db.get_storage_status(),
    }


def lambda_handler(event, context):
    """AWS Lambda entrypoint invoked by EventBridge scheduled rule."""
    current_time = None
    if isinstance(event, dict):
        current_time = event.get("current_time")
    return run_scheduled_check(current_time=current_time)
