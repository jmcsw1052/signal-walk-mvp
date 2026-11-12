import unittest
from unittest.mock import Mock, patch

from fastapi import BackgroundTasks

from backend import main as service


class NationalSignalShadowTests(unittest.TestCase):
    def test_extracts_api_json_response_with_list_and_single_item_shapes(self):
        listed = {"response": {"body": {"items": {"item": [
            {"crsrdId": "1"}, {"crsrdId": "2"}
        ]}}}}
        single = {"response": {"body": {"items": {"item": {"crsrdId": "3"}}}}}
        self.assertEqual(
            [item["crsrdId"] for item in service._nested_api_items(listed)],
            ["1", "2"],
        )
        self.assertEqual(
            [item["crsrdId"] for item in service._nested_api_items(single)],
            ["3"],
        )
        self.assertEqual(service._nested_total_count(listed), None)

    def test_normalizes_eight_direction_pedestrian_fields_without_exposing_raw_data(self):
        item = {
            "crsrdId": "101",
            "ntPdsgSttsNm": "stop-And-Remain",
            "ntPdsgRmndCs": "125",
            "wtPdsgSttsNm": "protected-Movement-Allowed",
            "wtPdsgRmndCs": "85",
            "vehicleRmdrCs": "900",
        }
        normalized = service.normalize_national_signal_item(item)
        self.assertEqual(normalized["intersectionId"], "101")
        self.assertEqual(
            normalized["pedestrianSignals"]["north"],
            {"status": "stop-And-Remain", "remainingSeconds": 12.5},
        )
        self.assertEqual(
            normalized["pedestrianSignals"]["west"]["remainingSeconds"], 8.5
        )
        self.assertNotIn("raw", normalized)

    def test_compares_status_and_remaining_time_by_intersection_id(self):
        samples = [{
            "intersection": {"intersectionId": "101", "lat": 37.5, "lon": 127.0},
            "source": "live",
            "signals": {
                "north": {"status": "stop-And-Remain", "remainingSeconds": 12.0},
                "west": {"status": "protected-Movement-Allowed", "remainingSeconds": 8.0},
            },
            "observedAt": 100,
        }]
        original = repr(samples)
        signal_rows = [{
            "crsrdId": "101",
            "ntPdsgSttsNm": "보행 정지",
            "ntPdsgRmndCs": "120",
            "wtPdsgSttsNm": "보행 진행",
            "wtPdsgRmndCs": "100",
        }]
        stats = service.compare_signal_sources(samples, [], signal_rows)
        self.assertEqual(stats["matchedIntersections"], 1)
        self.assertEqual(stats["comparableDirections"], 2)
        self.assertEqual(stats["matchingStatuses"], 2)
        self.assertEqual(stats["comparableRemainingTimes"], 2)
        self.assertEqual(stats["meanAbsoluteRemainingDifferenceSeconds"], 1.0)
        self.assertEqual(repr(samples), original)

    def test_uses_map_coordinates_when_national_intersection_id_differs(self):
        samples = [{
            "intersection": {"intersectionId": "local-1", "lat": 37.5, "lon": 127.0},
            "source": "live",
            "signals": {"north": {"status": "stop-And-Remain", "remainingSeconds": 3}},
        }]
        map_rows = [{"crsrdId": "national-8", "mapCtptIntLat": "37.50001", "mapCtptIntLot": "127.00001"}]
        signal_rows = [{"crsrdId": "national-8", "ntPdsgSttsNm": "stop-And-Remain"}]
        stats = service.compare_signal_sources(samples, map_rows, signal_rows)
        self.assertEqual(stats["matchedIntersections"], 1)
        self.assertEqual(stats["coordinateMatchedIntersections"], 1)


    def test_fetches_paged_data_with_the_seoul_code_and_backend_key(self):
        responses = []
        for ids in (["1"], ["2"]):
            response = Mock()
            response.raise_for_status.return_value = None
            response.json.return_value = {
                "response": {
                    "body": {
                        "totalCount": 2,
                        "items": {"item": [{"crsrdId": value} for value in ids]},
                    }
                }
            }
            responses.append(response)
        with patch.object(service, "KLID_SIGNAL_API_KEY", "test-service-key"), \
             patch.object(service.requests, "get", side_effect=responses) as get:
            items = service._fetch_national_pages("https://example.test/signals", page_size=1)
        self.assertEqual([item["crsrdId"] for item in items], ["1", "2"])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args_list[0].kwargs["params"]["stdgCd"], "1100000000")
        self.assertEqual(get.call_args_list[0].kwargs["params"]["serviceKey"], "test-service-key")

    def test_no_key_means_no_shadow_background_task(self):
        tasks = BackgroundTasks()
        sample = [{"source": "live", "intersection": {"intersectionId": "1"}, "signals": {}}]
        with patch.object(service, "KLID_SIGNAL_API_KEY", ""):
            scheduled = service.queue_signal_shadow_comparison(tasks, sample)
        self.assertFalse(scheduled)
        self.assertEqual(tasks.tasks, [])

    def test_shadow_collection_is_rate_limited_and_does_not_run_inline(self):
        tasks = BackgroundTasks()
        sample = [{"source": "live", "intersection": {"intersectionId": "1"}, "signals": {}}]
        with patch.object(service, "KLID_SIGNAL_API_KEY", "test-key"), \
             patch.object(service.time, "monotonic", return_value=1000):
            with service.shadow_collection_lock:
                service.shadow_last_scheduled_at = 0
            self.assertTrue(service.queue_signal_shadow_comparison(tasks, sample))
            self.assertFalse(service.queue_signal_shadow_comparison(tasks, sample))
        self.assertEqual(len(tasks.tasks), 1)
        self.assertEqual(tasks.tasks[0].func, service.collect_national_signal_shadow)

    def test_map_response_and_health_do_not_expose_shadow_diagnostics(self):
        crossing = {"intersectionId": "1", "name": "sample", "lat": 37.5, "lon": 127.0}
        directions = {"north": {"status": "stop-And-Remain", "remainingSeconds": 4}}
        with patch.object(service, "KLID_SIGNAL_API_KEY", ""), patch.object(service, "nearby_intersections", return_value={
            "intersections": [crossing], "dataSource": "T-Data CSV"
        }), patch.object(service, "get_route_signal_estimate", return_value=(
            "live", directions, 100
        )):
            result = service.map_signals(BackgroundTasks(), 37.5, 127.0)
        self.assertEqual(set(result), {"count", "signals", "dataSource"})
        self.assertEqual(result["signals"][0]["pedestrianSignals"], directions)
        health = service.health()
        self.assertNotIn("shadow", repr(health).casefold())


    def test_nationwide_fetch_omits_region_filter(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "response": {"body": {"totalCount": 1, "items": {"item": [{"crsrdId": "9"}]}}}
        }
        with patch.object(service, "KLID_SIGNAL_API_KEY", "test-service-key"), \
             patch.object(service.requests, "get", return_value=response) as get:
            rows = service._fetch_national_pages(
                "https://example.test/map", page_size=10, region_code=None, max_pages=1
            )
        self.assertEqual(rows[0]["crsrdId"], "9")
        self.assertNotIn("stdgCd", get.call_args.kwargs["params"])
        self.assertEqual(get.call_args.kwargs["params"]["serviceKey"], "test-service-key")

    def test_normalizes_national_map_name_coordinates_and_region(self):
        record = service._extract_map_intersection({
            "stdgCd": "4100000000",
            "lclgvNm": "경기도",
            "crsrdId": "22",
            "crsrdNm": "수원역사거리",
            "mapCtptIntLat": "37.2665",
            "mapCtptIntLot": "127.0001",
        })
        self.assertEqual(record, {
            "intersectionId": "22",
            "name": "수원역사거리",
            "lat": 37.2665,
            "lon": 127.0001,
            "regionCode": "4100000000",
            "regionName": "경기도",
        })

    def test_route_signal_estimate_uses_national_snapshot_by_region_and_id(self):
        directions = {
            "north": {"status": "stop-And-Remain", "remainingSeconds": 8.5},
        }
        snapshot = {
            "byIntersection": {("4100000000", "22"): {
                "intersectionId": "22",
                "regionCode": "4100000000",
                "pedestrianSignals": directions,
            }},
            "byId": {},
            "observedAt": 1234.0,
        }
        with patch.object(service, "load_national_signal_snapshot", return_value=snapshot), \
             patch.object(service, "route_signal_cache", {}):
            result = service.get_route_signal_estimate({
                "intersectionId": "22",
                "regionCode": "4100000000",
            })
        self.assertEqual(result, ("live", directions, 1234.0))

    def test_nearby_intersections_prefers_nationwide_map_snapshot(self):
        national_rows = [{
            "intersectionId": "22", "name": "수원역사거리",
            "lat": 37.2665, "lon": 127.0001,
            "regionCode": "4100000000", "regionName": "경기도",
        }]
        with patch.object(service, "load_national_intersections", return_value=national_rows):
            result = service.nearby_intersections(37.2665, 127.0001, radius_m=100, limit=4)
        self.assertEqual(result["dataSource"], "KLID nationwide API")
        self.assertEqual(result["intersections"][0]["intersectionId"], "22")

    def test_national_map_loader_queries_each_jurisdiction_code(self):
        codes = ("1100000000", "2600000000")

        def fake_fetch(url, region_code=None, max_pages=None, **kwargs):
            return [{
                "stdgCd": region_code,
                "lclgvNm": "서울특별시" if region_code == codes[0] else "부산광역시",
                "crsrdId": region_code[-2:],
                "crsrdNm": "교차로",
                "mapCtptIntLat": "37.5" if region_code == codes[0] else "35.1",
                "mapCtptIntLot": "127.0" if region_code == codes[0] else "129.0",
            }]

        with patch.object(service, "KLID_SIGNAL_API_KEY", "test-service-key"), patch.object(service, "NATIONAL_REGION_CODES", codes), patch.object(service, "national_map_cache", {"timestamp": 0.0, "records": None}), patch.object(service, "_fetch_national_pages", side_effect=fake_fetch) as fetch:
            records = service.load_national_intersections()
        self.assertEqual({row["regionCode"] for row in records}, set(codes))
        self.assertEqual(fetch.call_count, 2)

    def test_national_signal_snapshot_requests_the_selected_region(self):
        response = [{
            "stdgCd": "2600000000",
            "crsrdId": "55",
            "ntPdsgSttsNm": "stop-And-Remain",
            "ntPdsgRmndCs": "85",
        }]
        with patch.object(service, "KLID_SIGNAL_API_KEY", "test-service-key"), patch.object(service, "national_signal_cache", {}), patch.object(service, "_fetch_national_pages", return_value=response) as fetch:
            snapshot = service.load_national_signal_snapshot("2600000000")
        self.assertEqual(fetch.call_args.kwargs["region_code"], "2600000000")
        self.assertIn(("2600000000", "55"), snapshot["byIntersection"])


    def test_national_signal_snapshot_skips_region_without_map_records(self):
        empty_cache = {
            "timestamp": 1.0,
            "records": [{"intersectionId": "1", "regionCode": "1100000000"}],
            "availableRegions": frozenset({"1100000000"}),
        }
        with patch.object(service, "KLID_SIGNAL_API_KEY", "test-service-key"), \
             patch.object(service, "national_map_cache", empty_cache), \
             patch.object(service.time, "monotonic", return_value=2.0), \
             patch.object(service, "_fetch_national_pages") as fetch:
            snapshot = service.load_national_signal_snapshot("2600000000")
        self.assertIsNone(snapshot)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
