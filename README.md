# Table & Traffic Sync

**Live App:** [https://table-and-traffic.amplify.app/](https://table-and-traffic.amplify.app/)

> **Note on Git History:** Sorry for pushing everything in a batch on the last day instead of incremental commits as I built and debugged. I originally was not planning on putting this on GitHub and only realised it was required once I reached the project submission step, so I uploaded it cleanly in stages at the end.

A global, mobile-first 3-step group meet-up planner that works in **any city worldwide** using a pluggable **Amazon Location Service** / **OpenStreetMap** geocoding and routing layer, real-time **Leave-Now** departure sync (`Car`, `Bike`, `Metro`), **Geographic Centroid + Minimax Fairness**, and live road delay reporting.

## Key Capabilities

- **Pluggable Global Geo Provider (`GEO_PROVIDER`):**
  - `osm` (default locally, zero API keys required): Uses OpenStreetMap Nominatim (with `User-Agent` and in-memory caching) for worldwide place autocomplete (`GET /places/search?q=...`) and OSRM / Haversine road-factor routing for travel matrices.
  - `aws` (production SAM deployment): Uses **Amazon Location Service** via `boto3` (`geo-places` `search_text` and `geo-routes` `calculate_route_matrix`, mapping `car` -> `Car`, `bike` -> `Scooter`, `metro` -> transit estimate with station buffer).
- **Dynamic Global Fairness:** Automatically computes the geographic **centroid** of all participants' coordinates and ranks the midpoint, guest hubs, and user-added venue suggestions by worst-case travel time across each person's actual transport mode.
- **Shareable Rooms & Lightweight Data Protection:** Non-guessable room IDs (`xmas-...`, `nye-...`, `diwali-...`, `dinner-...`), one-time `host_token` (`X-Host-Token`) for venue/lock/remove-others, `X-Participant-Token` for guest self-edits, 4-second live polling, and `+48h` DynamoDB `ttl` auto-expiry.
- **Fully Editable & Mobile-First UI:** Real clock (`datetime.now()`), editable venue/location/timing/grace/parking/notes, Web Speech voice dictation, WhatsApp summary copy, typeahead location search, `>= 44px` tap targets, and `16px+` inputs.

---

## 1. Run Immediately via Python (OpenStreetMap + In-Memory Mode)

No Docker or AWS account required. From `e:\table-traffic-sync`:

```powershell
python -m pip install -r requirements.txt
python tests\test_core.py
python -m uvicorn backend.local_server:app --host 127.0.0.1 --port 8000 --reload
```

Open **http://127.0.0.1:8000** in your browser. The header shows `OpenStreetMap (Local)` and `In-Memory Mode`.

---

## 2. Run with LocalStack & AWS SAM Locally

Start LocalStack (`dynamodb`, `events`, `sns` on port `4566`):

```powershell
docker compose up -d
$env:AWS_ENDPOINT_URL = "[http://127.0.0.1:4566](http://127.0.0.1:4566)"
$env:AWS_REGION = "ap-south-1"
$env:AWS_ACCESS_KEY_ID = "test"
$env:AWS_SECRET_ACCESS_KEY = "test"
# Optional: set GEO_PROVIDER="aws" when testing with real AWS credentials
$env:GEO_PROVIDER = "osm"
python -m uvicorn backend.local_server:app --host 127.0.0.1 --port 8000 --reload
```

To test the SAM Lambda API locally:

```powershell
sam build
sam local start-api --port 3001
```

---

## 3. Deploy to Live AWS (Amazon Location + DynamoDB + SNS + EventBridge)

[template.yaml](template.yaml) sets `GEO_PROVIDER=aws` and grants `geo-places:*` and `geo-routes:*` permissions on the Lambda execution roles:

```powershell
sam build
sam deploy --guided
```

Deploy `frontend/` to **AWS Amplify Hosting** and pass your `ApiUrl` output as `?api=https://your-api-id.execute-api.ap-south-1.amazonaws.com/Prod` (or set `window.TABLE_SYNC_API_BASE` before loading `app.js`).