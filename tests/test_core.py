"""Unit tests for global geo_provider, centroid fairness, transport modes, and room API."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ["TABLE_SYNC_IN_MEMORY"] = "1"
os.environ["GEO_PROVIDER"] = "osm"

from backend.core import db
from backend.core import geo_provider
from backend.core.fairness import compute_geographic_centroid, score_candidate_spots
from backend.core.sync_engine import (
    compute_car_leave_window,
    evaluate_plan_sync,
    parse_time_to_minutes,
)
from backend.handlers.api import lambda_handler
from backend.handlers.scheduled_check import run_scheduled_check


LONDON_SHOREDITCH = {"label": "Shoreditch, London", "lat": 51.5229, "lng": -0.0777}
LONDON_CAMDEN = {"label": "Camden Town, London", "lat": 51.5390, "lng": -0.1426}
LONDON_BRIXTON = {"label": "Brixton, London", "lat": 51.4613, "lng": -0.1156}
LONDON_SOHO = {"label": "Soho, London", "lat": 51.5136, "lng": -0.1365}


class TestGeoProvider(unittest.TestCase):
    """Verify OSM Nominatim/OSRM and AWS Amazon Location providers with mocks."""

    def setUp(self):
        geo_provider.reset_geo_caches()
        os.environ["GEO_PROVIDER"] = "osm"

    def tearDown(self):
        os.environ["GEO_PROVIDER"] = "osm"
        os.environ.pop("AWS_ACCESS_KEY_ID", None)
        os.environ.pop("AWS_SECRET_ACCESS_KEY", None)

    def test_osm_place_search_and_caching(self):
        fake_photon = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-0.1365, 51.5136]},
                    "properties": {
                        "name": "Third Wave Coffee",
                        "street": "Brewer Street",
                        "district": "Soho",
                        "city": "London",
                        "country": "United Kingdom",
                    },
                }
            ],
        }
        with patch.object(
            geo_provider, "_http_get_json", return_value=fake_photon
        ) as mock_http:
            res1 = geo_provider.search_places("Third Wave", limit=5, lat=51.51, lng=-0.13)
            res2 = geo_provider.search_places("Third Wave", limit=5, lat=51.51, lng=-0.13)

            self.assertEqual(len(res1), 1)
            self.assertEqual(res1[0]["title"], "Third Wave Coffee")
            self.assertEqual(res1[0]["subtitle"], "Brewer Street, Soho, London")
            self.assertEqual(
                res1[0]["label"], "Third Wave Coffee, Brewer Street, Soho, London"
            )
            self.assertAlmostEqual(res1[0]["lat"], 51.5136, places=4)
            self.assertAlmostEqual(res1[0]["lng"], -0.1365, places=4)
            called_url = mock_http.call_args.args[0]
            self.assertIn("https://photon.komoot.io/api/", called_url)
            self.assertIn("lat=51.510000", called_url)
            self.assertIn("lon=-0.130000", called_url)
            # Second call hits in-memory cache (1 HTTP call total)
            self.assertEqual(mock_http.call_count, 1)

    def test_osm_failed_search_is_not_cached(self):
        fake_photon = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.5469, 12.9056]},
                    "properties": {
                        "name": "Uttarahalli",
                        "city": "Bengaluru",
                        "country": "India",
                    },
                }
            ],
        }
        with patch.object(
            geo_provider,
            "_http_get_json",
            side_effect=[
                OSError("temporary timeout"),
                fake_photon,
            ],
        ):
            first = geo_provider.search_places("Uttarahalli", limit=5)
            second = geo_provider.search_places("Uttarahalli", limit=5)
            self.assertEqual(first, [])
            self.assertEqual(len(second), 1)
            self.assertEqual(second[0]["title"], "Uttarahalli")
            self.assertIn("Uttarahalli", second[0]["label"])

    def test_osm_travel_matrix_uses_osrm_and_falls_back_to_haversine(self):
        fake_osrm = {
            "durations": [[900.0]],
            "distances": [[5200.0]],
        }
        with patch.object(geo_provider, "_http_get_json", return_value=fake_osrm):
            mat = geo_provider.calculate_travel_matrix(
                [LONDON_SHOREDITCH], [LONDON_SOHO], mode="car"
            )
            self.assertEqual(mat["provider"], "osm")
            self.assertEqual(mat["rows"][0][0]["duration_mins"], 15)
            self.assertEqual(mat["rows"][0][0]["distance_km"], 5.2)

        geo_provider.reset_geo_caches()
        # Simulate offline/OSRM outage -> Haversine + road-factor fallback still returns valid numbers
        with patch.object(
            geo_provider, "_http_get_json", side_effect=OSError("network offline")
        ):
            fallback = geo_provider.calculate_travel_matrix(
                [LONDON_SHOREDITCH], [LONDON_SOHO], mode="car"
            )
            self.assertGreater(fallback["rows"][0][0]["duration_mins"], 5)
            self.assertGreater(fallback["rows"][0][0]["distance_km"], 1.0)

    def test_aws_geo_provider_places_and_route_matrix(self):
        os.environ["GEO_PROVIDER"] = "aws"
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"

        mock_places = MagicMock()
        mock_places.search_text.return_value = {
            "ResultItems": [
                {
                    "Title": "Shibuya Crossing",
                    "Address": {"Label": "Shibuya, Tokyo, Japan"},
                    "Position": [139.7016, 35.6595],
                }
            ]
        }

        mock_routes = MagicMock()
        mock_routes.calculate_route_matrix.return_value = {
            "RouteMatrix": [[{"Duration": 1200, "Distance": 7400}]]
        }

        def fake_client(service_name, **kwargs):
            if service_name == "geo-places":
                return mock_places
            return mock_routes

        mock_boto = MagicMock()
        mock_boto.client.side_effect = fake_client

        with patch.object(geo_provider, "boto3", mock_boto):
            self.assertEqual(geo_provider.get_active_geo_provider(), "aws")
            self.assertEqual(geo_provider.get_geo_provider_label(), "Amazon Location")

            places = geo_provider.search_places("Shibuya", limit=5)
            self.assertEqual(places[0]["label"], "Shibuya, Tokyo, Japan")
            self.assertAlmostEqual(places[0]["lat"], 35.6595, places=4)

            car_mat = geo_provider.calculate_travel_matrix(
                [LONDON_SHOREDITCH], [LONDON_SOHO], mode="car"
            )
            self.assertEqual(car_mat["rows"][0][0]["duration_mins"], 20)
            self.assertEqual(car_mat["rows"][0][0]["distance_km"], 7.4)
            self.assertEqual(car_mat["traffic_source"], "live_aws")
            car_call_kwargs = mock_routes.calculate_route_matrix.call_args.kwargs
            self.assertEqual(car_call_kwargs["TravelMode"], "Car")
            self.assertEqual(car_call_kwargs["DepartureTime"], "Now")

            # Verify bike maps to TravelMode="Scooter" with live DepartureTime="Now"
            bike_mat = geo_provider.calculate_travel_matrix(
                [LONDON_SHOREDITCH], [LONDON_SOHO], mode="bike"
            )
            self.assertEqual(bike_mat["traffic_source"], "live_aws")
            last_call_kwargs = mock_routes.calculate_route_matrix.call_args.kwargs
            self.assertEqual(last_call_kwargs["TravelMode"], "Scooter")
            self.assertEqual(last_call_kwargs["DepartureTime"], "Now")

            # Verify metro maps to TravelMode="Pedestrian"
            metro_mat = geo_provider.calculate_travel_matrix(
                [LONDON_SHOREDITCH], [LONDON_SOHO], mode="metro"
            )
            self.assertEqual(metro_mat["traffic_source"], "live_aws")
            metro_call_kwargs = mock_routes.calculate_route_matrix.call_args.kwargs
            self.assertEqual(metro_call_kwargs["TravelMode"], "Pedestrian")

            # Verify AWS candidate spots uses reverse_geocode/search_text and keeps only areas (no POIs)
            mock_places.reverse_geocode.return_value = {
                "ResultItems": [
                    {
                        "Title": "Third Wave Coffee",
                        "PlaceType": "PointOfInterest",
                        "Address": {
                            "Label": "Third Wave Coffee, Indiranagar, Bengaluru",
                            "District": "Indiranagar",
                            "Locality": "Bengaluru",
                        },
                        "Position": [77.6408, 12.9784],
                    },
                    {
                        "Title": "Indiranagar",
                        "PlaceType": "District",
                        "Address": {
                            "Label": "Indiranagar, Bengaluru, India",
                            "District": "Indiranagar",
                            "Locality": "Bengaluru",
                        },
                        "Position": [77.6412, 12.9784],
                    },
                ]
            }
            mock_places.search_text.return_value = {
                "ResultItems": [
                    {
                        "Title": "Koramangala",
                        "PlaceType": "SubDistrict",
                        "Address": {
                            "Label": "Koramangala, Bengaluru",
                            "SubDistrict": "Koramangala",
                            "Locality": "Bengaluru",
                        },
                        "Position": [77.6245, 12.9352],
                    },
                    {
                        "Title": "Taj Hotel",
                        "PlaceType": "PointOfInterest",
                        "Address": {"Label": "Taj Hotel, MG Road, Bengaluru"},
                        "Position": [77.619, 12.973],
                    },
                ]
            }
            aws_spots = geo_provider.find_candidate_spots(12.975, 77.638, limit=5)
            spot_titles = [s["title"] for s in aws_spots]
            self.assertIn("Indiranagar", spot_titles)
            self.assertIn("Koramangala", spot_titles)
            self.assertNotIn("Third Wave Coffee", spot_titles)
            self.assertNotIn("Taj Hotel", spot_titles)

    def test_osm_find_candidate_spots_area_tags_and_grid_sampling(self):
        fake_photon_nearby = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.59, 12.93]},
                    "properties": {"country": "India"},  # unnamed point -> excluded
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.610, 12.916]},
                    "properties": {
                        "name": "Third Wave Coffee",
                        "osm_key": "amenity",
                        "osm_value": "cafe",
                        "city": "Bengaluru",
                    },  # cafe POI -> excluded
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.610, 12.916]},
                    "properties": {
                        "name": "BTM Layout",
                        "osm_key": "place",
                        "osm_value": "suburb",
                        "city": "Bengaluru",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.610, 12.916]},
                    "properties": {
                        "name": "BTM Layout",
                        "osm_key": "place",
                        "osm_value": "suburb",
                        "city": "Bengaluru",
                    },  # duplicate -> deduped
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.585, 12.929]},
                    "properties": {
                        "name": "Jayanagar 4th Block",
                        "osm_key": "place",
                        "osm_value": "neighbourhood",
                        "city": "Bengaluru",
                    },
                },
            ],
        }
        seen_urls = []

        def fake_photon_http(url, headers=None, timeout=6):
            seen_urls.append(url)
            return fake_photon_nearby

        with patch.object(geo_provider, "_http_get_json", side_effect=fake_photon_http):
            spots = geo_provider.find_candidate_spots(12.93, 77.60, limit=5)
            self.assertEqual([s["title"] for s in spots], ["BTM Layout", "Jayanagar 4th Block"])
            self.assertTrue(len(seen_urls) > 1)  # sampled grid offsets when < limit found
            for called_url in seen_urls:
                self.assertIn("place%3Asuburb", called_url)
                self.assertIn("place%3Aneighbourhood", called_url)
                self.assertIn("place%3Aquarter", called_url)
                self.assertIn("place%3Alocality", called_url)
                self.assertNotIn("cafe", called_url.lower())
                self.assertNotIn("restaurant", called_url.lower())
                self.assertNotIn("amenity", called_url.lower())

    def test_places_search_api_endpoint(self):
        fake_photon = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-73.9442, 40.6782]},
                    "properties": {
                        "name": "Brooklyn",
                        "city": "New York",
                        "country": "USA",
                    },
                }
            ],
        }
        with patch.object(
            geo_provider,
            "_http_get_json",
            return_value=fake_photon,
        ):
            res = lambda_handler(
                {
                    "httpMethod": "GET",
                    "path": "/places/search",
                    "queryStringParameters": {
                        "q": "Brooklyn",
                        "limit": "5",
                        "lat": "40.7",
                        "lng": "-73.9",
                    },
                },
                None,
            )
            self.assertEqual(res["statusCode"], 200)
            body = json.loads(res["body"])
            self.assertEqual(body["geo_provider_label"], "OpenStreetMap (Local)")
            self.assertEqual(body["results"][0]["title"], "Brooklyn")
            self.assertEqual(body["results"][0]["subtitle"], "New York, USA")
            self.assertEqual(body["results"][0]["label"], "Brooklyn, New York, USA")

    def test_places_reverse_api_endpoint(self):
        fake_reverse = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.6408, 12.9784]},
                    "properties": {
                        "name": "100 Feet Road",
                        "district": "Indiranagar",
                        "city": "Bengaluru",
                        "country": "India",
                    },
                }
            ],
        }
        with patch.object(geo_provider, "_http_get_json", return_value=fake_reverse):
            res = lambda_handler(
                {
                    "httpMethod": "GET",
                    "path": "/places/reverse",
                    "queryStringParameters": {"lat": "12.9784", "lng": "77.6408"},
                },
                None,
            )
            self.assertEqual(res["statusCode"], 200)
            body = json.loads(res["body"])
            self.assertEqual(body["result"]["title"], "100 Feet Road")
            self.assertEqual(body["result"]["subtitle"], "Indiranagar, Bengaluru, India")
            self.assertAlmostEqual(body["result"]["lat"], 12.9784, places=4)
            self.assertAlmostEqual(body["result"]["lng"], 77.6408, places=4)


class TestGlobalFairnessAndTransportMath(unittest.TestCase):
    """Verify geographic centroid, dynamic travel matrix fairness, and mode math."""

    def setUp(self):
        db.reset_in_memory_store()
        geo_provider.reset_geo_caches()
        os.environ["GEO_PROVIDER"] = "osm"

    def test_geographic_centroid_and_minimax_ranking(self):
        participants = [
            {"id": "p1", "name": "Aarav", "origin": LONDON_SHOREDITCH, "mode": "metro"},
            {"id": "p2", "name": "Rohan", "origin": LONDON_CAMDEN, "mode": "bike"},
            {"id": "p3", "name": "Priya", "origin": LONDON_BRIXTON, "mode": "car"},
        ]
        suggestions = [
            {"id": "s1", "venue_name": "Dishoom Soho", "location": LONDON_SOHO}
        ]

        centroid = compute_geographic_centroid(
            [LONDON_SHOREDITCH, LONDON_CAMDEN, LONDON_BRIXTON]
        )
        self.assertAlmostEqual(centroid["lat"], 51.5077, places=3)

        fake_photon = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-0.1246, 51.5129]},
                    "properties": {
                        "name": "Covent Garden",
                        "osm_key": "place",
                        "osm_value": "neighbourhood",
                        "city": "London",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-0.1143, 51.5033]},
                    "properties": {
                        "name": "South Bank",
                        "osm_key": "place",
                        "osm_value": "locality",
                        "city": "London",
                    },
                },
            ],
        }
        fake_osrm = {
            "durations": [[900.0, 720.0, 600.0]],
            "distances": [[4200.0, 3100.0, 2600.0]],
        }

        def fake_http(url, headers=None, timeout=6):
            if "photon.komoot.io" in url:
                return fake_photon
            return fake_osrm

        with patch.object(geo_provider, "_http_get_json", side_effect=fake_http):
            report = score_candidate_spots(
                participants=participants,
                suggestions=suggestions,
                occasion="Dinner",
            )

        self.assertEqual(report["traffic_source"], "estimated_osm")
        rankings = report["rankings"]
        # 2 real Photon areas + Dishoom Soho custom suggestion = 3 candidate spots (no Near <participant>)
        self.assertEqual(len(rankings), 3)
        spot_names = [r["name"] for r in rankings]
        self.assertIn("Covent Garden", spot_names)
        self.assertIn("South Bank", spot_names)
        self.assertIn("Dishoom Soho", spot_names)
        for spot in rankings:
            self.assertNotIn("Centroid", spot["name"])
            self.assertFalse(spot["name"].startswith("Near "))
            self.assertNotRegex(spot["name"], r"^-?\d+\.\d+\s*,\s*-?\d+\.\d+$")
        for i in range(len(rankings) - 1):
            self.assertLessEqual(
                rankings[i]["fairness_score_mins"],
                rankings[i + 1]["fairness_score_mins"],
            )
        self.assertTrue(rankings[0]["is_recommended"])

    def test_transport_mode_buffers_and_delay_immunity(self):
        res_mins = parse_time_to_minutes("19:30")
        now_mins = parse_time_to_minutes("18:35")
        live_delays = {"Soho, London": 20}

        with patch.object(
            geo_provider,
            "_http_get_json",
            return_value={"durations": [[1200.0]], "distances": [[5000.0]]},
        ):
            # Car: 20m matrix + 20m road delay + 10m park = 50m -> arrives 19:25 (margin +20m)
            car_res = compute_car_leave_window(
                car_config={"id": "c1", "name": "Priya", "origin": LONDON_BRIXTON, "mode": "car"},
                venue_location=LONDON_SOHO,
                reservation_minutes=res_mins,
                grace_period_mins=15,
                parking_buffer_mins=10,
                current_minutes=now_mins,
                congestion_buffer_mins=0,
                live_delays=live_delays,
            )
            self.assertEqual(car_res["base_drive_mins"], 20)
            self.assertEqual(car_res["live_delay_mins"], 20)
            self.assertEqual(car_res["parking_buffer_mins"], 10)
            self.assertEqual(car_res["total_trip_mins"], 50)

        geo_provider.reset_geo_caches()
        with patch.object(
            geo_provider, "_http_get_json", side_effect=OSError("use haversine")
        ):
            # Bike: 50% of 20m delay = 10m + 3m park
            bike_res = compute_car_leave_window(
                car_config={"id": "b1", "name": "Rohan", "origin": LONDON_CAMDEN, "mode": "bike"},
                venue_location=LONDON_SOHO,
                reservation_minutes=res_mins,
                grace_period_mins=15,
                parking_buffer_mins=10,
                current_minutes=now_mins,
                congestion_buffer_mins=0,
                live_delays=live_delays,
            )
            self.assertEqual(bike_res["live_delay_mins"], 10)
            self.assertEqual(bike_res["parking_buffer_mins"], 3)

            # Metro: 0m road delay + 8m station walk
            metro_res = compute_car_leave_window(
                car_config={"id": "m1", "name": "Aarav", "origin": LONDON_SHOREDITCH, "mode": "metro"},
                venue_location=LONDON_SOHO,
                reservation_minutes=res_mins,
                grace_period_mins=15,
                parking_buffer_mins=10,
                current_minutes=now_mins,
                congestion_buffer_mins=0,
                live_delays=live_delays,
            )
            self.assertEqual(metro_res["live_delay_mins"], 0)
            self.assertEqual(metro_res["parking_buffer_mins"], 8)


class TestGlobalRoomLifecycle(unittest.TestCase):
    """Verify global room creation, edits, notes, locking, and traffic delays."""

    def setUp(self):
        db.reset_in_memory_store()
        geo_provider.reset_geo_caches()
        os.environ["GEO_PROVIDER"] = "osm"

    def test_global_room_edit_lock_notes_and_traffic_flow(self):
        now_dt = datetime.now().replace(second=0, microsecond=0)
        event_dt = now_dt + timedelta(minutes=60)

        fake_photon_spots = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-0.1246, 51.5129]},
                    "properties": {"name": "Covent Garden", "osm_key": "place", "osm_value": "neighbourhood", "city": "London"},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-0.1143, 51.5033]},
                    "properties": {"name": "South Bank", "osm_key": "place", "osm_value": "locality", "city": "London"},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-0.105, 51.515]},
                    "properties": {"name": "Clerkenwell", "osm_key": "place", "osm_value": "suburb", "city": "London"},
                },
            ],
        }

        def fake_room_http(url, headers=None, timeout=6):
            if "photon.komoot.io" in url:
                return fake_photon_spots
            raise OSError("use haversine")

        with patch.object(
            geo_provider, "_http_get_json", side_effect=fake_room_http
        ):
            create_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": "/plans",
                    "body": json.dumps(
                        {
                            "create_new": True,
                            "occasion": "New Year's Eve",
                            "host_name": "Ananya",
                            "host_origin": LONDON_SHOREDITCH,
                            "host_mode": "metro",
                            "event_datetime": event_dt.strftime("%Y-%m-%dT%H:%M"),
                        }
                    ),
                },
                None,
            )
            self.assertEqual(create_res["statusCode"], 200)
            created = json.loads(create_res["body"])
            plan_id = created["plan"]["plan_id"]
            host_token = created["host_token"]

            self.assertTrue(plan_id.startswith("nye-"))
            self.assertGreater(created["plan"]["ttl"], int(time.time()))
            self.assertEqual(created["traffic_source"], "estimated_osm")
            self.assertGreaterEqual(len(created["plan"]["fairness"]["rankings"]), 1)

            # Guest joins with { label, lat, lng }
            join_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": f"/plans/{plan_id}/participants",
                    "body": json.dumps(
                        {
                            "name": "Kabir",
                            "origin": LONDON_BRIXTON,
                            "mode": "car",
                        }
                    ),
                },
                None,
            )
            self.assertEqual(join_res["statusCode"], 200)
            join_body = json.loads(join_res["body"])
            kabir_id = join_body["participant"]["id"]
            kabir_token = join_body["participant_token"]
            self.assertGreaterEqual(len(join_body["plan"]["fairness"]["rankings"]), 3)

            # Kabir updates his origin using X-Participant-Token
            edit_res = lambda_handler(
                {
                    "httpMethod": "PATCH",
                    "path": f"/plans/{plan_id}/participants/{kabir_id}",
                    "headers": {"X-Participant-Token": kabir_token},
                    "body": json.dumps({"origin": LONDON_CAMDEN}),
                },
                None,
            )
            self.assertEqual(edit_res["statusCode"], 200)
            kabir_updated = [
                p
                for p in json.loads(edit_res["body"])["plan"]["participants"]
                if p["id"] == kabir_id
            ][0]
            self.assertEqual(kabir_updated["origin"]["label"], LONDON_CAMDEN["label"])

            # Add custom suggestion with real coordinates
            sug_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": f"/plans/{plan_id}/suggestions",
                    "body": json.dumps(
                        {
                            "venue_name": "Dishoom Soho",
                            "location": LONDON_SOHO,
                            "suggested_by": "Kabir",
                        }
                    ),
                },
                None,
            )
            self.assertEqual(sug_res["statusCode"], 200)

            # Update shared room notes (legacy string + post-it list items)
            notes_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": f"/plans/{plan_id}/notes",
                    "body": json.dumps({"room_notes": "Ask for courtyard table"}),
                },
                None,
            )
            self.assertEqual(notes_res["statusCode"], 200)
            self.assertEqual(
                json.loads(notes_res["body"])["plan"]["room_notes"],
                "Ask for courtyard table",
            )

            add_note_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": f"/plans/{plan_id}/notes",
                    "body": json.dumps({"text": "Window seats please", "author": "Kabir"}),
                },
                None,
            )
            self.assertEqual(add_note_res["statusCode"], 200)
            added_notes = json.loads(add_note_res["body"])["plan"]["notes"]
            self.assertEqual(len(added_notes), 1)
            self.assertEqual(added_notes[0]["text"], "Window seats please")
            self.assertEqual(added_notes[0]["author"], "Kabir")

            del_note_res = lambda_handler(
                {
                    "httpMethod": "DELETE",
                    "path": f"/plans/{plan_id}/notes/{added_notes[0]['id']}",
                },
                None,
            )
            self.assertEqual(del_note_res["statusCode"], 200)
            self.assertEqual(json.loads(del_note_res["body"])["plan"]["notes"], [])

            # Host selects Dishoom Soho and locks
            lock_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": f"/plans/{plan_id}/lock",
                    "headers": {"X-Host-Token": host_token},
                    "body": json.dumps(
                        {
                            "is_locked": True,
                            "venue_name": "Dishoom Soho",
                            "venue_location": LONDON_SOHO,
                        }
                    ),
                },
                None,
            )
            self.assertEqual(lock_res["statusCode"], 200)
            self.assertTrue(json.loads(lock_res["body"])["plan"]["is_locked"])

            # Report live road delay -> Kabir (Car) shifts to MISSED_GRACE, Ananya (Metro) stays ON_TRACK
            traffic_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": f"/plans/{plan_id}/traffic",
                    "body": json.dumps(
                        {
                            "zone": "Soho, London",
                            "delay_mins": 40,
                            "note": "Regent St roadworks",
                        }
                    ),
                },
                None,
            )
            self.assertEqual(traffic_res["statusCode"], 200)
            t_plan = json.loads(traffic_res["body"])["plan"]
            by_name = {p["name"]: p for p in t_plan["participants"]}
            self.assertEqual(by_name["Ananya"]["status"], "ON_TRACK")
            self.assertEqual(by_name["Kabir"]["status"], "MISSED_GRACE")

            check = run_scheduled_check()
            self.assertEqual(check["alerts_generated"], 1)

    def test_aws_regional_discovery_rejects_city_totals_and_pois(self):
        """Ensure Bengaluru ToT, bare city names, and POIs are rejected while real areas remain."""
        os.environ["GEO_PROVIDER"] = "aws"
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
        geo_provider.reset_geo_caches()

        mock_places = MagicMock()
        mock_places.reverse_geocode.return_value = {
            "ResultItems": [
                {
                    "Title": "Bengaluru ToT",
                    "PlaceType": "Locality",
                    "Address": {"Locality": "Bengaluru", "SubRegion": "Bengaluru Urban"},
                    "Position": [77.5946, 12.9716],
                },
                {
                    "Title": "Bengaluru",
                    "PlaceType": "Locality",
                    "Address": {"Locality": "Bengaluru", "SubRegion": "Bengaluru Urban"},
                    "Position": [77.5946, 12.9716],
                },
                {
                    "Title": "Third Wave Coffee",
                    "PlaceType": "PointOfInterest",
                    "Address": {"District": "Indiranagar", "Locality": "Bengaluru"},
                    "Position": [77.6408, 12.9784],
                },
                {
                    "Title": "100 Ft Rd",
                    "PlaceType": "Street",
                    "Address": {"SubDistrict": "Indiranagar", "Locality": "Bengaluru"},
                    "Position": [77.6410, 12.9780],
                },
                {
                    "Title": "Koramangala",
                    "PlaceType": "District",
                    "Address": {"District": "Koramangala", "Locality": "Bengaluru"},
                    "Position": [77.6245, 12.9352],
                },
            ]
        }
        mock_places.search_text.return_value = {
            "ResultItems": [
                {
                    "Title": "Bengaluru ToT",
                    "PlaceType": "Locality",
                    "Address": {"Locality": "Bengaluru"},
                    "Position": [77.5946, 12.9716],
                },
                {
                    "Title": "Truffles Cafe",
                    "PlaceType": "PointOfInterest",
                    "Address": {"District": "Koramangala", "Locality": "Bengaluru"},
                    "Position": [77.6140, 12.9330],
                },
                {
                    "Title": "HSR Layout",
                    "PlaceType": "SubDistrict",
                    "Address": {"SubDistrict": "HSR Layout", "Locality": "Bengaluru"},
                    "Position": [77.6387, 12.9121],
                },
                {
                    "Title": "Indiranagar",
                    "PlaceType": "District",
                    "Address": {"District": "Indiranagar", "Locality": "Bengaluru"},
                    "Position": [77.6412, 12.9784],
                },
            ]
        }

        mock_boto = MagicMock()
        mock_boto.client.return_value = mock_places
        with patch.object(geo_provider, "boto3", mock_boto):
            spots = geo_provider.find_candidate_spots(12.955, 77.620, limit=5)

        titles = [s["title"] for s in spots]
        self.assertIn("Koramangala", titles)
        self.assertIn("HSR Layout", titles)
        self.assertIn("Indiranagar", titles)
        self.assertNotIn("Bengaluru ToT", titles)
        self.assertNotIn("Bengaluru", titles)
        self.assertNotIn("Third Wave Coffee", titles)
        self.assertNotIn("Truffles Cafe", titles)
        for call in mock_places.search_text.call_args_list:
            self.assertNotEqual(call.kwargs.get("QueryText"), "Bengaluru")

    def test_aws_traffic_aware_minimax_prefers_lowest_worst_travel_over_centroid(self):
        """Traffic-aware Minimax ranks by (Worst Travel, Avg Travel, Max Dist), not centroid distance."""
        os.environ["GEO_PROVIDER"] = "aws"
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
        geo_provider.reset_geo_caches()

        participants = [
            {
                "id": "p1",
                "name": "Aarav",
                "origin": {"label": "Whitefield, Bengaluru", "lat": 12.9698, "lng": 77.7500},
                "mode": "car",
            },
            {
                "id": "p2",
                "name": "Meera",
                "origin": {"label": "Jayanagar, Bengaluru", "lat": 12.9250, "lng": 77.5938},
                "mode": "car",
            },
        ]

        mock_places = MagicMock()
        # Grid order places "Domlur" near centroid [12.9474, 77.6719], "HSR Layout" & "Koramangala" slightly offset
        mock_places.reverse_geocode.return_value = {
            "ResultItems": [
                {
                    "Title": "Domlur",
                    "PlaceType": "District",
                    "Address": {"District": "Domlur", "Locality": "Bengaluru"},
                    "Position": [77.6719, 12.9474],
                },
                {
                    "Title": "HSR Layout",
                    "PlaceType": "SubDistrict",
                    "Address": {"SubDistrict": "HSR Layout", "Locality": "Bengaluru"},
                    "Position": [77.6387, 12.9121],
                },
                {
                    "Title": "Koramangala",
                    "PlaceType": "District",
                    "Address": {"District": "Koramangala", "Locality": "Bengaluru"},
                    "Position": [77.6245, 12.9352],
                },
            ]
        }
        mock_places.search_text.return_value = {"ResultItems": []}

        # Domlur (closer to centroid) has heavy traffic (worst=38+10=48); HSR & Koramangala tie on worst=25+10=35,
        # HSR wins tie-break on lower Avg Travel (18m vs 22m -> 28m vs 32m with 10m park).
        mock_routes = MagicMock()
        mock_routes.calculate_route_matrix.return_value = {
            "RouteMatrix": [
                [
                    {"Duration": 2280, "Distance": 9000},   # Domlur: 38m drive
                    {"Duration": 1500, "Distance": 11000},  # HSR Layout: 25m drive
                    {"Duration": 1500, "Distance": 12000},  # Koramangala: 25m drive
                ],
                [
                    {"Duration": 900, "Distance": 8000},    # Domlur: 15m drive
                    {"Duration": 660, "Distance": 6000},    # HSR Layout: 11m drive (avg 18+10=28)
                    {"Duration": 1140, "Distance": 7500},   # Koramangala: 19m drive (avg 22+10=32)
                ],
            ]
        }

        def fake_client(service_name, **kwargs):
            return mock_places if service_name == "geo-places" else mock_routes

        mock_boto = MagicMock()
        mock_boto.client.side_effect = fake_client
        with patch.object(geo_provider, "boto3", mock_boto):
            report = score_candidate_spots(
                participants=participants,
                occasion="Dinner",
                parking_buffer_mins=10,
            )

        self.assertFalse(report["is_fallback"])
        self.assertEqual(report["fallback_reason"], "")
        self.assertEqual(report["traffic_source"], "live_aws")
        self.assertEqual(report["recommended_name"], "HSR Layout")
        self.assertEqual([r["name"] for r in report["rankings"]], ["HSR Layout", "Koramangala", "Domlur"])
        route_kwargs = mock_routes.calculate_route_matrix.call_args.kwargs
        self.assertEqual(route_kwargs.get("Traffic"), {"Usage": "UseTrafficData"})

    def test_empty_search_and_routing_failure_return_explicit_fallbacks(self):
        """Empty geo-places or geo-routes failures must mark explicit fallback reasons and never fabricate a region."""
        os.environ["GEO_PROVIDER"] = "aws"
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
        geo_provider.reset_geo_caches()

        participants = [
            {
                "id": "p1",
                "name": "Aarav",
                "origin": {"label": "Whitefield, Bengaluru", "lat": 12.9698, "lng": 77.7500},
                "mode": "car",
            },
            {
                "id": "p2",
                "name": "Meera",
                "origin": {"label": "Jayanagar, Bengaluru", "lat": 12.9250, "lng": 77.5938},
                "mode": "car",
            },
        ]

        # 1. Empty / city-total-only search responses -> empty rankings with explicit fallback reason
        mock_places_empty = MagicMock()
        mock_places_empty.reverse_geocode.return_value = {
            "ResultItems": [
                {
                    "Title": "Bengaluru ToT",
                    "PlaceType": "Locality",
                    "Address": {"Locality": "Bengaluru"},
                    "Position": [77.5946, 12.9716],
                }
            ]
        }
        mock_places_empty.search_text.return_value = {"ResultItems": []}
        mock_boto = MagicMock()
        mock_boto.client.return_value = mock_places_empty

        with patch.object(geo_provider, "boto3", mock_boto):
            empty_report = score_candidate_spots(participants=participants)

        self.assertTrue(empty_report["is_fallback"])
        self.assertTrue(bool(empty_report["fallback_reason"].strip()))
        self.assertEqual(empty_report["recommended_name"], "")
        self.assertIsNone(empty_report["recommended_location"])
        self.assertEqual(empty_report["rankings"], [])

        # 2. Valid regions discovered, but geo-routes raises -> rankings preserved with explicit fallback flag
        geo_provider.reset_geo_caches()
        mock_places_valid = MagicMock()
        mock_places_valid.reverse_geocode.return_value = {
            "ResultItems": [
                {
                    "Title": "Indiranagar",
                    "PlaceType": "District",
                    "Address": {"District": "Indiranagar", "Locality": "Bengaluru"},
                    "Position": [77.6412, 12.9784],
                }
            ]
        }
        mock_places_valid.search_text.return_value = {"ResultItems": []}
        mock_routes_fail = MagicMock()
        mock_routes_fail.calculate_route_matrix.side_effect = RuntimeError("RouteMatrixThrottled")

        mock_boto_fail = MagicMock()
        mock_boto_fail.client.side_effect = lambda svc, **kw: (
            mock_places_valid if svc == "geo-places" else mock_routes_fail
        )
        with patch.object(geo_provider, "boto3", mock_boto_fail):
            route_fb_report = score_candidate_spots(participants=participants)

        self.assertTrue(route_fb_report["is_fallback"])
        self.assertIn("RouteMatrixThrottled", route_fb_report["fallback_reason"])
        self.assertEqual(route_fb_report["traffic_source"], "fallback_estimate")
        self.assertEqual(route_fb_report["recommended_name"], "")
        self.assertEqual(len(route_fb_report["rankings"]), 1)
        self.assertEqual(route_fb_report["rankings"][0]["name"], "Indiranagar")
        self.assertFalse(route_fb_report["rankings"][0]["is_recommended"])
        self.assertTrue(route_fb_report["rankings"][0]["is_fallback_estimate"])

    def test_custom_region_override_preserved_during_fallback(self):
        """Automated empty/routing fallbacks must never overwrite host's custom selected region."""
        os.environ["GEO_PROVIDER"] = "aws"
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
        geo_provider.reset_geo_caches()
        db.reset_in_memory_store()

        mock_places_empty = MagicMock()
        mock_places_empty.reverse_geocode.return_value = {"ResultItems": []}
        mock_places_empty.search_text.return_value = {"ResultItems": []}
        mock_routes_fail = MagicMock()
        mock_routes_fail.calculate_route_matrix.side_effect = RuntimeError("NoTrafficService")
        mock_boto = MagicMock()
        mock_boto.client.side_effect = lambda svc, **kw: (
            mock_places_empty if svc == "geo-places" else mock_routes_fail
        )

        with patch.object(geo_provider, "boto3", mock_boto):
            create_res = lambda_handler(
                {
                    "httpMethod": "POST",
                    "path": "/plans",
                    "body": json.dumps(
                        {
                            "create_new": True,
                            "occasion": "Team Dinner",
                            "host_name": "Ananya",
                            "host_origin": {
                                "label": "Indiranagar, Bengaluru",
                                "lat": 12.9784,
                                "lng": 77.6408,
                            },
                            "host_mode": "car",
                            "venue_name": "Lavelle Road Custom",
                            "venue_location": {
                                "label": "Lavelle Road, Bengaluru",
                                "lat": 12.9718,
                                "lng": 77.5992,
                            },
                        }
                    ),
                },
                None,
            )
            self.assertEqual(create_res["statusCode"], 200)
            created = json.loads(create_res["body"])
            plan_id = created["plan"]["plan_id"]
            host_token = created["host_token"]

            # Host updates custom region explicitly -> stays preserved even when fairness is fallback
            patch_res = lambda_handler(
                {
                    "httpMethod": "PATCH",
                    "path": f"/plans/{plan_id}",
                    "headers": {"X-Host-Token": host_token},
                    "body": json.dumps(
                        {
                            "venue_name": "Sadashivanagar Override",
                            "venue_location": {
                                "label": "Sadashivanagar, Bengaluru",
                                "lat": 13.0068,
                                "lng": 77.5813,
                            },
                        }
                    ),
                },
                None,
            )
            self.assertEqual(patch_res["statusCode"], 200)
            patched_plan = json.loads(patch_res["body"])["plan"]
            self.assertEqual(patched_plan["venue_name"], "Sadashivanagar Override")
            self.assertAlmostEqual(patched_plan["venue_location"]["lat"], 13.0068, places=4)
            self.assertTrue(patched_plan["fairness"]["is_fallback"])
            self.assertEqual(patched_plan["fairness"]["recommended_name"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
