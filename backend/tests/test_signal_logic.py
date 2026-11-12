import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend import main as service


class SignalLogicTests(unittest.TestCase):
    def test_tdata_remaining_is_tenths_of_a_second(self):
        self.assertEqual(service.to_seconds("15"), 1.5)
        self.assertEqual(service.to_seconds(0), 0)
        self.assertIsNone(service.to_seconds("not-a-number"))
        self.assertIsNone(service.to_seconds(36001))

    def test_normalize_item_maps_pedestrian_signal_fields(self):
        item = {
            "itstId": "123",
            "ntPdsgStatNm": "stop-And-Remain",
            "ntPdsgRmdrCs": "125",
        }
        normalized = service.normalize_item(item)
        self.assertEqual(normalized["intersectionId"], "123")
        self.assertEqual(normalized["pedestrianSignals"]["north"]["status"], "stop-And-Remain")
        self.assertEqual(normalized["pedestrianSignals"]["north"]["remainingSeconds"], 12.5)

    def test_route_crossings_are_filtered_and_sorted_by_progress(self):
        route = [(37.5665, 126.9780), (37.5665, 126.9790)]
        near_late = {"intersectionId": "late", "lat": 37.5665, "lon": 126.9788}
        near_early = {"intersectionId": "early", "lat": 37.5665, "lon": 126.9782}
        far = {"intersectionId": "far", "lat": 37.5670, "lon": 126.9785}
        matches = service.find_route_signal_crossings([near_late, far, near_early], route)
        self.assertEqual([item["intersectionId"] for item in matches], ["early", "late"])
        self.assertEqual(matches[0]["routeDistanceMeters"], 0.0)
        self.assertGreater(matches[0]["routeProgressMeters"], 0)

    def test_missing_signal_data_is_never_a_zero_wait_estimate(self):
        wait, direction, status, remaining, message = service.predict_signal_wait({}, 25)
        self.assertEqual(wait, service.FALLBACK_SIGNAL_WAIT_SECONDS)
        self.assertIsNone(direction)
        self.assertIn("30", message)
        confidence = service.classify_signal_estimate("fallback", 0)
        self.assertEqual(confidence[0], "very_low")
        self.assertEqual(confidence[1], "assumed_no_live_data")

    def test_live_signal_is_low_confidence_when_crossing_direction_is_unknown(self):
        confidence = service.classify_signal_estimate("live", 1)
        self.assertEqual(confidence[0], "low")
        self.assertEqual(confidence[1], "direction_unverified")

    def test_stale_live_signal_is_marked_very_low_confidence(self):
        confidence = service.classify_signal_estimate(
            "live", service.LIVE_SIGNAL_FRESHNESS_SECONDS + 1
        )
        self.assertEqual(confidence[0], "very_low")
        self.assertEqual(confidence[1], "stale_live_data")

    def test_route_time_selection_does_not_treat_unknown_as_zero_wait(self):
        unknown = {
            "id": "unknown", "signals": [], "liveSignalCount": 0,
            "walkingSeconds": 80, "estimatedTotalSeconds": 80, "distanceMeters": 100,
        }
        signal_aware = {
            "id": "signal", "signals": [{"intersectionId": "1"}], "liveSignalCount": 1,
            "walkingSeconds": 120, "estimatedTotalSeconds": 125, "distanceMeters": 130,
        }
        selected, basis = service.select_route_candidate([unknown, signal_aware], "time")
        self.assertEqual(selected["id"], "signal")
        self.assertEqual(basis, "low_confidence_live_signal")

    def test_distance_mode_still_selects_shortest_distance(self):
        candidates = [
            {"id": "short", "distanceMeters": 50, "walkingSeconds": 40,
             "estimatedTotalSeconds": 100, "signals": [], "liveSignalCount": 0},
            {"id": "fast", "distanceMeters": 70, "walkingSeconds": 30,
             "estimatedTotalSeconds": 80, "signals": [], "liveSignalCount": 0},
        ]
        selected, basis = service.select_route_candidate(candidates, "distance")
        self.assertEqual(selected["id"], "short")
        self.assertEqual(basis, "shortest_distance")

    def test_no_live_signal_candidates_fall_back_to_walking_time(self):
        candidates = [
            {"id": "short", "signals": [], "liveSignalCount": 0, "walkingSeconds": 100,
             "estimatedTotalSeconds": 100, "distanceMeters": 75},
            {"id": "fast_walk", "signals": [], "liveSignalCount": 0, "walkingSeconds": 90,
             "estimatedTotalSeconds": 90, "distanceMeters": 100},
        ]
        selected, basis = service.select_route_candidate(candidates, "time")
        self.assertEqual(selected["id"], "fast_walk")
        self.assertEqual(basis, "walking_time_no_live_signal")


class ExternalFailureTests(unittest.TestCase):
    def test_kakao_place_timeout_returns_504(self):
        with patch.object(service, "KAKAO_REST_API_KEY", "test-key"), patch.object(
            service.requests, "get", side_effect=service.requests.exceptions.Timeout()
        ):
            with self.assertRaises(HTTPException) as error:
                service.search_kakao_places("signal-walk-timeout-check")
        self.assertEqual(error.exception.status_code, 504)

    def test_kakao_empty_search_is_a_valid_empty_result(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"documents": []}
        with patch.object(service, "KAKAO_REST_API_KEY", "test-key"), patch.object(
            service.requests, "get", return_value=response
        ):
            result = service.search_kakao_places("signal-walk-empty-check")
        self.assertEqual(result["results"], [])

    def test_kakao_walk_timeout_is_isolated_to_one_candidate(self):
        with patch.object(service.requests, "get", side_effect=service.requests.exceptions.Timeout()):
            result = service.fetch_kakao_walk_candidate(
                "BROAD_FIRST", 37.5, 127.0, 37.6, 127.1, "test-key"
            )
        self.assertIsNone(result["data"])
        self.assertEqual(result["failure"], "timeout")
        self.assertGreaterEqual(result["durationMs"], 0)

    def test_invalid_coordinates_are_rejected_before_external_calls(self):
        with self.assertRaises(HTTPException) as error:
            service.nearby_intersections(91, 126.9)
        self.assertEqual(error.exception.status_code, 422)


    def test_health_does_not_return_api_key_values(self):
        secret = "never-return-this-key"
        with patch.object(service, "API_KEY", secret), patch.object(
            service, "KAKAO_REST_API_KEY", secret
        ):
            response = service.health()
        serialized = repr(response)
        self.assertNotIn(secret, serialized)
        self.assertIn("integrations", response)


if __name__ == "__main__":
    unittest.main()
