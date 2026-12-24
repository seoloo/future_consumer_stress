"""실시간 상권현황 수집기 테스트. 서울시 서버에는 요청하지 않고 가짜 세션, 가짜 시계로 확인합니다."""

import json
from datetime import datetime, timedelta
from urllib.parse import unquote
from uuid import uuid4

import pandas as pd
import psycopg
import pytest
import requests

from future_stress.ingest import realtime_commercial as rc
from future_stress.storage.object_store import ObjectStore
from future_stress.storage.warehouse import Warehouse
from test_object_store import FakeS3Client

KEY = "secret-key"
PLACES = ["광화문·덕수궁", "강남역"]


def good_body(place, data_time="20261224 1010"):
    return json.dumps({"RESULT": {"RESULT.CODE": "INFO-000", "RESULT.MESSAGE": "정상"}, "AREA_NM": place,
                       "LIVE_CMRCL_STTS": {"AREA_CMRCL_LVL": "보통", "CMRCL_TIME": data_time}}, ensure_ascii=False)


def error_body(code):
    """json을 요청해도 오류는 XML로 오는 경우."""
    return f"<RESULT><CODE>{code}</CODE><MESSAGE>오류</MESSAGE></RESULT>"


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.content, self.status_code = body.encode("utf-8"), status_code


class FakeClock:
    def __init__(self, text):
        self.now = datetime.fromisoformat(text).replace(tzinfo=rc.KST)

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


class FakeSession:
    """장소마다 정해 둔 응답을 차례로 돌려줍니다. 정하지 않은 장소는 늘 정상 응답."""

    def __init__(self, responses=None, clock=None, seconds_per_call=0):
        self.responses, self.calls = responses or {}, []
        self.clock, self.seconds_per_call = clock, seconds_per_call

    def get(self, url, timeout):
        place = unquote(url.rsplit("/", 1)[1])
        self.calls.append(place)
        if self.clock:
            self.clock.sleep(self.seconds_per_call)
        queue = self.responses.get(place)
        response = queue.pop(0) if queue else FakeResponse(good_body(place))
        if isinstance(response, Exception):
            raise response
        return response


def collect(tmp_path, session, clock, places=PLACES, interval=30):
    client = rc.CommercialClient(KEY, session=session, clock=clock)
    return rc.collect_slot(client, places, interval, tmp_path, clock=clock, sleep=clock.sleep)


def status_of(run):
    return {record["place"]: record["status"] for record in run["records"]}


# --- 설정 -------------------------------------------------------------------

def test_place_list_has_82_unique_places():
    table = pd.read_csv(rc.PLACES_FILE)
    assert len(table) == table["장소명"].nunique() == 82
    assert table["수집순서"].tolist() == list(range(1, 83))


def test_settings_change_scope(monkeypatch):
    monkeypatch.setenv("REALTIME_PLACE_COUNT", "82")
    monkeypatch.setenv("REALTIME_INTERVAL_MINUTES", "10")
    assert (len(rc.read_places()), rc.read_interval_minutes()) == (82, 10)
    monkeypatch.setenv("REALTIME_PLACE_COUNT", "83")
    monkeypatch.setenv("REALTIME_INTERVAL_MINUTES", "7")
    with pytest.raises(ValueError):
        rc.read_places()
    with pytest.raises(ValueError):
        rc.read_interval_minutes()


def test_slot_is_korean_time():
    utc = datetime.fromisoformat("2026-12-23T15:47:12+00:00")
    assert rc.slot_of(utc, 30).isoformat() == "2026-12-24T00:30:00+09:00"


# --- 응답 판단 ----------------------------------------------------------------

@pytest.mark.parametrize("status, body, reason, retryable", [
    (503, "", "HTTP 503", True),
    (404, "", "HTTP 404", False),
    (200, '{"잘린', "JSON이 아닌 응답", True),
    (200, error_body("ERROR-500"), "ERROR-500", True),
    (200, error_body("INFO-200"), "INFO-200", False),
    (200, json.dumps({"RESULT": {"RESULT.CODE": "ERROR-500"}}), "ERROR-500", True),
    (200, json.dumps({"RESULT": {"RESULT.CODE": "INFO-000"}, "LIVE_CMRCL_STTS": {}}), "상권 값 없음", False),
    (200, good_body("광화문·덕수궁"), "다른 장소의 응답: 광화문·덕수궁", False),
])
def test_bad_responses_are_failures(status, body, reason, retryable):
    result = rc.judge_response("강남역", status, body)
    assert (result["status"], result["reason"], result["retryable"]) == (rc.FAILED, reason, retryable)


def test_good_response_ignores_symbol_difference_in_place_name():
    result = rc.judge_response("광화문·덕수궁", 200, good_body("광화문ㆍ 덕수궁"))
    assert (result["status"], result["data_time"]) == (rc.SUCCESS, "20261224 1010")


# --- 수집 한 번 ----------------------------------------------------------------

def test_body_is_kept_as_received(tmp_path):
    clock = FakeClock("2026-12-24 10:07")
    collect(tmp_path, FakeSession(), clock)
    run = rc.read_run(tmp_path / "date=2026-12-24" / "1000.json.gz")
    assert run["slot"] == "2026-12-24T10:00:00+09:00"
    assert [record["body"] for record in run["records"]] == [good_body(place) for place in PLACES]
    assert run["records"][0]["received_at"] == "2026-12-24T10:07:00+09:00"


def test_only_failed_place_is_retried(tmp_path):
    session = FakeSession({"강남역": [FakeResponse("", 503), requests.Timeout()]})
    run = collect(tmp_path, session, FakeClock("2026-12-24 10:00"))
    assert session.calls == ["광화문·덕수궁", "강남역", "강남역", "강남역"]
    assert set(status_of(run).values()) == {rc.SUCCESS}
    assert rc.summarize_run(run)["calls"] == 4


def test_rerun_in_same_slot_calls_only_failed_places(tmp_path):
    clock = FakeClock("2026-12-24 10:00")
    collect(tmp_path, FakeSession({"강남역": [FakeResponse("", 503)] * 3}), clock)
    again = FakeSession()
    run = collect(tmp_path, again, clock)
    assert again.calls == ["강남역"]
    assert set(status_of(run).values()) == {rc.SUCCESS}
    assert run["records"][1]["attempts"] == 4
    complete = FakeSession()
    collect(tmp_path, complete, clock)
    assert complete.calls == []


def test_permanent_error_is_not_retried(tmp_path):
    session = FakeSession({"강남역": [FakeResponse(error_body("INFO-200"))]})
    run = collect(tmp_path, session, FakeClock("2026-12-24 10:00"))
    assert session.calls == PLACES
    assert status_of(run)["강남역"] == rc.FAILED


def test_key_error_stops_calling_but_is_recorded(tmp_path):
    session = FakeSession({"광화문·덕수궁": [FakeResponse(error_body("INFO-100"))]})
    run = collect(tmp_path, session, FakeClock("2026-12-24 10:00"))
    assert session.calls == ["광화문·덕수궁"]
    assert rc.summarize_run(run)["failed"] == {"광화문·덕수궁": "INFO-100", "강남역": "인증키 오류(INFO-100)로 부르지 않음"}


def test_stops_when_next_slot_begins(tmp_path):
    clock = FakeClock("2026-12-24 10:09:55")
    run = collect(tmp_path, FakeSession(clock=clock, seconds_per_call=10), clock, interval=10)
    assert status_of(run) == {"광화문·덕수궁": rc.SUCCESS, "강남역": rc.FAILED}
    assert run["slot"] == "2026-12-24T10:00:00+09:00"


def test_key_never_reaches_file(tmp_path):
    session = FakeSession({"광화문·덕수궁": [requests.ConnectionError(f"http://x/{KEY}/json")] * 3,
                           "강남역": [FakeResponse(f"bad url /{KEY}/", 404)]})
    run = collect(tmp_path, session, FakeClock("2026-12-24 10:00"))
    assert KEY not in json.dumps(run, ensure_ascii=False)


# --- 누락 기록 -----------------------------------------------------------------

def test_missing_covers_failures_and_slots_that_never_ran(tmp_path):
    collect(tmp_path, FakeSession(), FakeClock("2026-12-24 10:00"))
    collect(tmp_path, FakeSession({"강남역": [FakeResponse(error_body("INFO-200"))]}), FakeClock("2026-12-24 11:30"))
    as_of = FakeClock("2026-12-24 12:35")()        # 12:00은 끝났고 12:30은 진행 중
    log = rc.collection_log(tmp_path, as_of)
    missing = rc.missing_table(log)
    found = [(f"{row.slot:%H:%M}", row.place, row.status) for row in missing.itertuples()]
    assert found == [
        ("10:30", "광화문·덕수궁", rc.NOT_RUN), ("10:30", "강남역", rc.NOT_RUN),
        ("11:00", "광화문·덕수궁", rc.NOT_RUN), ("11:00", "강남역", rc.NOT_RUN),
        ("11:30", "강남역", rc.FAILED),
        ("12:00", "광화문·덕수궁", rc.NOT_RUN), ("12:00", "강남역", rc.NOT_RUN),
    ]
    assert rc.daily_success(log).values.tolist() == [["2026-12-24", 10, 3, 30.0]]
    assert log.equals(rc.collection_log(tmp_path, as_of))


def test_slot_is_missing_exactly_when_it_ends(tmp_path):
    collect(tmp_path, FakeSession(), FakeClock("2026-12-24 10:00"))
    assert len(rc.missing_table(rc.collection_log(tmp_path, FakeClock("2026-12-24 10:59:59")()))) == 0
    assert len(rc.missing_table(rc.collection_log(tmp_path, FakeClock("2026-12-24 11:00:00")()))) == 2


def test_changing_scope_does_not_rewrite_past_expectation(tmp_path):
    collect(tmp_path, FakeSession(), FakeClock("2026-12-24 10:00"), places=PLACES[:1], interval=30)
    collect(tmp_path, FakeSession(), FakeClock("2026-12-24 11:00"), places=PLACES, interval=10)
    log = rc.collection_log(tmp_path, FakeClock("2026-12-24 11:20")())
    assert log.groupby(log["slot"].map(lambda slot: f"{slot:%H:%M}")).size().to_dict() == {
        "10:00": 1, "10:30": 1, "11:00": 2, "11:10": 2}


def test_empty_folder_gives_empty_log(tmp_path):
    assert rc.collection_log(tmp_path).empty


# --- 저장소, DB ----------------------------------------------------------------

def test_upload_catches_up_and_updates_changed_file(tmp_path):
    store = ObjectStore(FakeS3Client(), rc.BUCKET)
    for moment in ("2026-12-20 10:00", "2026-12-22 10:00", "2026-12-23 10:00"):
        collect(tmp_path, FakeSession(), FakeClock(moment))
    clock = FakeClock("2026-12-24 10:00")
    collect(tmp_path, FakeSession({"강남역": [FakeResponse("", 503)] * 3}), clock)
    assert rc.upload_runs(store, tmp_path) == 4
    assert rc.upload_runs(store, tmp_path) == 0
    collect(tmp_path, FakeSession(), clock)
    assert rc.upload_runs(store, tmp_path) == 1
    assert "seoul_commercial/date=2026-12-24/1000.json.gz" in store.list_keys()


@pytest.mark.integration
def test_missing_is_queryable_in_postgres(tmp_path):
    schema = f"test_realtime_{uuid4().hex[:8]}"
    try:
        warehouse = Warehouse.from_environment(schema=schema)
        warehouse.connect().close()
    except (ValueError, psycopg.OperationalError):
        pytest.skip("PostgreSQL이 떠 있지 않음")
    collect(tmp_path, FakeSession(), FakeClock("2026-12-24 10:00"))
    as_of = FakeClock("2026-12-24 11:00")()
    try:
        assert rc.load_collection_log(warehouse, tmp_path, as_of)["행 수"] == 4
        assert rc.load_collection_log(warehouse, tmp_path, as_of)["상태"] == "변경 없음"
        with warehouse.connect() as connection:
            rows = connection.execute(
                f"SELECT to_char(slot AT TIME ZONE 'Asia/Seoul', 'HH24:MI'), place FROM {schema}.collection_log "
                "WHERE status <> '성공' ORDER BY place DESC").fetchall()
        assert rows == [("10:30", "광화문·덕수궁"), ("10:30", "강남역")]
    finally:
        with warehouse.connect() as connection:
            connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
