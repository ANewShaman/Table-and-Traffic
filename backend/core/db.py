"""DynamoDB persistence helper with TTL, LocalStack support, and in-memory fallback."""

from copy import deepcopy
from decimal import Decimal
import logging
import os
import time

try:
    import boto3
    from botocore.config import Config as BotoConfig
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:
    boto3 = None
    BotoConfig = None
    BotoCoreError = Exception
    ClientError = Exception

logger = logging.getLogger("table_traffic_sync.db")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

DEFAULT_TABLE_NAME = "TableSyncPlans"
ALERTS_RECORD_ID = "ALERTS#LOG"
DEFAULT_TTL_SECONDS = 48 * 3600

_IN_MEMORY_STORE = {}
_BACKEND_MODE_CACHE = None


def _compute_ttl_epoch():
    """Return Unix epoch seconds +48 hours from now for DynamoDB TTL auto-expiry."""
    ttl_epoch = 0
    ttl_epoch = int(time.time()) + DEFAULT_TTL_SECONDS
    return ttl_epoch


def _to_dynamodb_value(raw_value):
    """Convert Python numbers recursively to DynamoDB-compatible Decimals."""
    converted_value = None
    dict_keys = []
    converted_dict = {}
    converted_list = []
    current_key = ""

    if isinstance(raw_value, bool):
        converted_value = raw_value
    elif isinstance(raw_value, float):
        converted_value = Decimal(str(raw_value))
    elif isinstance(raw_value, dict):
        dict_keys = list(raw_value.keys())
        for i in range(len(dict_keys)):
            current_key = dict_keys[i]
            converted_dict[current_key] = _to_dynamodb_value(raw_value[current_key])
        converted_value = converted_dict
    elif isinstance(raw_value, list):
        for i in range(len(raw_value)):
            converted_list.append(_to_dynamodb_value(raw_value[i]))
        converted_value = converted_list
    else:
        converted_value = raw_value

    return converted_value


def _from_dynamodb_value(raw_value):
    """Convert DynamoDB Decimals recursively back into standard int/float values."""
    converted_value = None
    dict_keys = []
    converted_dict = {}
    converted_list = []
    current_key = ""

    if isinstance(raw_value, Decimal):
        if raw_value % 1 == 0:
            converted_value = int(raw_value)
        else:
            converted_value = float(raw_value)
    elif isinstance(raw_value, dict):
        dict_keys = list(raw_value.keys())
        for i in range(len(dict_keys)):
            current_key = dict_keys[i]
            converted_dict[current_key] = _from_dynamodb_value(raw_value[current_key])
        converted_value = converted_dict
    elif isinstance(raw_value, list):
        for i in range(len(raw_value)):
            converted_list.append(_from_dynamodb_value(raw_value[i]))
        converted_value = converted_list
    else:
        converted_value = raw_value

    return converted_value


def get_table_name():
    """Return configured DynamoDB table name."""
    table_name = os.environ.get("TABLE_SYNC_TABLE_NAME", DEFAULT_TABLE_NAME)
    return table_name


def _build_dynamodb_resource():
    """Build boto3 DynamoDB resource configured for LocalStack or AWS."""
    endpoint_url = ""
    region_name = "ap-south-1"
    boto_config = None
    resource = None

    endpoint_url = os.environ.get("AWS_ENDPOINT_URL", "").strip()
    region_name = os.environ.get(
        "AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
    )

    if boto3 is not None:
        boto_config = BotoConfig(
            connect_timeout=1,
            read_timeout=2,
            retries={"max_attempts": 1},
        )
        if endpoint_url:
            resource = boto3.resource(
                "dynamodb",
                endpoint_url=endpoint_url,
                region_name=region_name,
                aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
                aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
                config=boto_config,
            )
        else:
            resource = boto3.resource(
                "dynamodb",
                region_name=region_name,
                config=boto_config,
            )

    return resource


def get_storage_status():
    """Detect whether LocalStack DynamoDB, AWS DynamoDB, or In-Memory Mode is active."""
    global _BACKEND_MODE_CACHE
    endpoint_url = ""
    force_in_memory = ""
    table_name = ""
    resource = None
    table = None
    detected_mode = "In-Memory Mode"

    endpoint_url = os.environ.get("AWS_ENDPOINT_URL", "").strip()
    force_in_memory = os.environ.get("TABLE_SYNC_IN_MEMORY", "").strip().lower()
    table_name = get_table_name()

    if force_in_memory in ("1", "true", "yes"):
        detected_mode = "In-Memory Mode"
    elif boto3 is None:
        if _BACKEND_MODE_CACHE != "In-Memory Mode":
            logger.warning("boto3 not installed; using In-Memory Mode for TableSyncPlans.")
        detected_mode = "In-Memory Mode"
    elif not endpoint_url and not os.environ.get("AWS_EXECUTION_ENV"):
        if _BACKEND_MODE_CACHE != "In-Memory Mode":
            logger.info(
                "AWS_ENDPOINT_URL not set and not running in AWS Lambda; using In-Memory Mode."
            )
        detected_mode = "In-Memory Mode"
    else:
        try:
            resource = _build_dynamodb_resource()
            table = resource.Table(table_name)
            table.load()
            if endpoint_url:
                detected_mode = "LocalStack DynamoDB"
            else:
                detected_mode = "AWS DynamoDB"
            if _BACKEND_MODE_CACHE != detected_mode:
                logger.info("Connected to %s (table=%s).", detected_mode, table_name)
        except (BotoCoreError, ClientError, Exception) as exc:
            detected_mode = "In-Memory Mode"
            if _BACKEND_MODE_CACHE != detected_mode:
                logger.warning(
                    "DynamoDB unreachable (%s); falling back to In-Memory Mode.",
                    str(exc),
                )

    _BACKEND_MODE_CACHE = detected_mode
    return detected_mode


def ensure_table_exists():
    """Create TableSyncPlans in LocalStack/DynamoDB with TTL enabled if reachable."""
    endpoint_url = ""
    table_name = ""
    resource = None
    existing_tables = []
    table = None
    created_or_ready = False

    endpoint_url = os.environ.get("AWS_ENDPOINT_URL", "").strip()
    table_name = get_table_name()

    if boto3 is not None and endpoint_url:
        try:
            resource = _build_dynamodb_resource()
            existing_tables = resource.meta.client.list_tables().get("TableNames", [])
            if table_name in existing_tables:
                created_or_ready = True
            else:
                table = resource.create_table(
                    TableName=table_name,
                    KeySchema=[{"AttributeName": "plan_id", "KeyType": "HASH"}],
                    AttributeDefinitions=[
                        {"AttributeName": "plan_id", "AttributeType": "S"}
                    ],
                    BillingMode="PAY_PER_REQUEST",
                )
                table.wait_until_exists()
                resource.meta.client.update_time_to_live(
                    TableName=table_name,
                    TimeToLiveSpecification={
                        "Enabled": True,
                        "AttributeName": "ttl",
                    },
                )
                logger.info(
                    "Created DynamoDB table %s with TTL at %s.", table_name, endpoint_url
                )
                created_or_ready = True
        except (BotoCoreError, ClientError, Exception) as exc:
            logger.warning(
                "Unable to ensure DynamoDB table %s (%s); using In-Memory Mode.",
                table_name,
                str(exc),
            )
            created_or_ready = False

    return created_or_ready


def save_plan(plan_record):
    """Persist a dinner plan record with +48h TTL to DynamoDB or in-memory fallback."""
    storage_mode = ""
    table_name = ""
    record_copy = {}
    plan_id = ""
    resource = None
    table = None
    saved_to_dynamo = False
    saved_record = {}

    storage_mode = get_storage_status()
    table_name = get_table_name()
    record_copy = deepcopy(plan_record)
    record_copy["record_type"] = "PLAN"
    plan_id = str(record_copy.get("plan_id", "xmas-8f3a"))
    record_copy["plan_id"] = plan_id
    record_copy["ttl"] = _compute_ttl_epoch()

    if storage_mode in ("LocalStack DynamoDB", "AWS DynamoDB"):
        try:
            resource = _build_dynamodb_resource()
            table = resource.Table(table_name)
            table.put_item(Item=_to_dynamodb_value(record_copy))
            saved_to_dynamo = True
        except (BotoCoreError, ClientError, Exception) as exc:
            logger.warning(
                "DynamoDB put_item failed (%s); writing to In-Memory Mode.", str(exc)
            )

    if not saved_to_dynamo:
        _IN_MEMORY_STORE[plan_id] = deepcopy(record_copy)

    saved_record = deepcopy(record_copy)
    return saved_record


def get_plan(plan_id):
    """Fetch a single dinner plan by plan_id."""
    storage_mode = ""
    table_name = ""
    target_id = ""
    resource = None
    table = None
    response = {}
    loaded_from_dynamo = False
    found_item = None

    storage_mode = get_storage_status()
    table_name = get_table_name()
    target_id = str(plan_id)

    if storage_mode in ("LocalStack DynamoDB", "AWS DynamoDB"):
        try:
            resource = _build_dynamodb_resource()
            table = resource.Table(table_name)
            response = table.get_item(Key={"plan_id": target_id})
            loaded_from_dynamo = True
            if "Item" in response:
                found_item = _from_dynamodb_value(response["Item"])
        except (BotoCoreError, ClientError, Exception) as exc:
            logger.warning(
                "DynamoDB get_item failed (%s); reading In-Memory Mode.", str(exc)
            )

    if not loaded_from_dynamo and target_id in _IN_MEMORY_STORE:
        found_item = deepcopy(_IN_MEMORY_STORE[target_id])

    return found_item


def list_plans():
    """Fetch all active dinner plan records."""
    storage_mode = ""
    table_name = ""
    resource = None
    table = None
    scan_response = {}
    raw_items = []
    loaded_from_dynamo = False
    plan_records = []
    mem_keys = []
    current_item = {}

    storage_mode = get_storage_status()
    table_name = get_table_name()

    if storage_mode in ("LocalStack DynamoDB", "AWS DynamoDB"):
        try:
            resource = _build_dynamodb_resource()
            table = resource.Table(table_name)
            scan_response = table.scan()
            raw_items = scan_response.get("Items", [])
            loaded_from_dynamo = True
            for i in range(len(raw_items)):
                current_item = _from_dynamodb_value(raw_items[i])
                if current_item.get("plan_id") != ALERTS_RECORD_ID and current_item.get(
                    "record_type", "PLAN"
                ) == "PLAN":
                    plan_records.append(current_item)
        except (BotoCoreError, ClientError, Exception) as exc:
            logger.warning(
                "DynamoDB scan failed (%s); reading In-Memory Mode.", str(exc)
            )

    if not loaded_from_dynamo:
        mem_keys = list(_IN_MEMORY_STORE.keys())
        for i in range(len(mem_keys)):
            current_item = _IN_MEMORY_STORE[mem_keys[i]]
            if mem_keys[i] != ALERTS_RECORD_ID and current_item.get(
                "record_type", "PLAN"
            ) == "PLAN":
                plan_records.append(deepcopy(current_item))

    return plan_records


def list_alerts(limit=25):
    """Fetch recent SNS-style alert log entries (newest first)."""
    storage_mode = ""
    table_name = ""
    safe_limit = 25
    resource = None
    table = None
    response = {}
    alert_container = {}
    all_alerts = []
    loaded_from_dynamo = False
    sliced_alerts = []

    storage_mode = get_storage_status()
    table_name = get_table_name()
    safe_limit = max(1, int(limit))

    if storage_mode in ("LocalStack DynamoDB", "AWS DynamoDB"):
        try:
            resource = _build_dynamodb_resource()
            table = resource.Table(table_name)
            response = table.get_item(Key={"plan_id": ALERTS_RECORD_ID})
            loaded_from_dynamo = True
            if "Item" in response:
                alert_container = _from_dynamodb_value(response["Item"])
                all_alerts = list(alert_container.get("alerts", []))
                sliced_alerts = all_alerts[:safe_limit]
        except (BotoCoreError, ClientError, Exception) as exc:
            logger.warning(
                "DynamoDB get alerts failed (%s); reading In-Memory Mode.", str(exc)
            )

    if not loaded_from_dynamo and ALERTS_RECORD_ID in _IN_MEMORY_STORE:
        all_alerts = list(_IN_MEMORY_STORE[ALERTS_RECORD_ID].get("alerts", []))
        sliced_alerts = deepcopy(all_alerts[:safe_limit])

    return sliced_alerts


def append_alert(alert_entry, max_alerts=50):
    """Prepend an SNS-style alert entry with TTL to the persisted alert log."""
    storage_mode = ""
    table_name = ""
    safe_max = 50
    stored_alert = {}
    existing_alerts = []
    updated_alerts = []
    alert_container = {}
    resource = None
    table = None
    saved_to_dynamo = False

    storage_mode = get_storage_status()
    table_name = get_table_name()
    safe_max = max(1, int(max_alerts))
    stored_alert = deepcopy(alert_entry)

    existing_alerts = list_alerts(limit=safe_max)
    updated_alerts = [stored_alert]
    for i in range(min(len(existing_alerts), safe_max - 1)):
        updated_alerts.append(existing_alerts[i])

    alert_container = {
        "plan_id": ALERTS_RECORD_ID,
        "record_type": "ALERTS",
        "ttl": _compute_ttl_epoch(),
        "alerts": updated_alerts,
    }

    if storage_mode in ("LocalStack DynamoDB", "AWS DynamoDB"):
        try:
            resource = _build_dynamodb_resource()
            table = resource.Table(table_name)
            table.put_item(Item=_to_dynamodb_value(alert_container))
            saved_to_dynamo = True
        except (BotoCoreError, ClientError, Exception) as exc:
            logger.warning(
                "DynamoDB put alerts failed (%s); writing to In-Memory Mode.", str(exc)
            )

    if not saved_to_dynamo:
        _IN_MEMORY_STORE[ALERTS_RECORD_ID] = deepcopy(alert_container)

    return stored_alert


def reset_in_memory_store():
    """Clear in-memory store (used by unit tests and local resets)."""
    global _BACKEND_MODE_CACHE
    cleared_count = 0
    cleared_count = len(_IN_MEMORY_STORE)
    _IN_MEMORY_STORE.clear()
    _BACKEND_MODE_CACHE = None
    return cleared_count
