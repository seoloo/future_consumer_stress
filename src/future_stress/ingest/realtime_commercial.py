"""서울시 실시간 상권현황(OA-22385)을 주기적으로 받아 원본 그대로 보관하고, 빠진 시각과 장소를 표로 남깁니다.

왜 필요한가요?
    이 API는 '지금' 값만 주고 과거 자료를 주지 않습니다. 못 받은 시각은 나중에 채울 수 없습니다.
    그래서 받은 응답을 가공하지 않고 그대로 저장하고, 못 받은 것도 '못 받았다'고 기록합니다.

말뜻
    수집 시각(slot)   하루를 주기(기본 30분)로 나눈 한국 시간. 10:07에 실행하면 10:00 수집입니다.
    수집 한 번        수집 시각 하나에서 정해진 장소를 모두 부르는 일. 파일 하나로 저장합니다.

지키는 것
    1. 응답 본문을 받은 글자 그대로, 요청 시각과 받은 시각과 함께 저장합니다.
    2. 실패한 장소만 다시 부릅니다. 같은 수집 시각에 다시 실행해도 성공한 장소는 부르지 않습니다.
    3. 지난 수집 시각은 채우지 않습니다. 지금 값을 지난 시각 값으로 저장하면 틀린 기록이 되기 때문입니다.
    4. 실행 자체가 없던 시각(PC가 꺼짐)도 앞뒤 파일의 간격에서 찾아 '미실행'으로 냅니다.
    5. 인증키는 파일, 화면, 오류 메시지에 남기지 않습니다. 이 API는 키가 주소에 들어가서 특히 주의합니다.

설정 (.env 또는 환경변수)
    SEOUL_API_KEY               서울 열린데이터광장 인증키
    REALTIME_PLACE_COUNT        장소 수 (기본 20, 최대 82). seoul_realtime_places.csv의 수집순서대로
    REALTIME_INTERVAL_MINUTES   주기, 분 (기본 30. 10, 15, 20, 30, 60 중 하나)

실행 방법 (저장소 루트에서)
    .venv\\Scripts\\python -m future_stress.ingest.realtime_commercial collect --sample   # 인증키 없이 광화문·덕수궁 한 곳 시험
    .venv\\Scripts\\python -m future_stress.ingest.realtime_commercial collect            # 수집 한 번
    .venv\\Scripts\\python -m future_stress.ingest.realtime_commercial missing            # 빠진 시각과 장소, 날짜별 성공률
    .venv\\Scripts\\python -m future_stress.ingest.realtime_commercial upload             # 객체 저장소에 올리기
    .venv\\Scripts\\python -m future_stress.ingest.realtime_commercial load-log           # 수집 기록을 PostgreSQL 표로
"""

import argparse
import gzip
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from .. import config
from ..io_utils import read_env_value

# 이 API는 https를 제공하지 않아 http로 부릅니다.
API_URL = "http://openapi.seoul.go.kr:8088/{key}/json/citydata_cmrcl/1/5/{place}"
SAMPLE_KEY = "sample"
SAMPLE_PLACE = "광화문·덕수궁"     # 샘플 키로 부를 수 있는 유일한 장소
PLACES_FILE = Path(__file__).parent / "data" / "seoul_realtime_places.csv"

KST = ZoneInfo(config.TIMEZONE)
ALLOWED_INTERVALS = (10, 15, 20, 30, 60)      # 한 시간을 나누어떨어지게 하는 값만. 원본이 10분 단위라 더 짧게는 뜻이 없음

SUCCESS, FAILED, NOT_RUN = "성공", "실패", "미실행"
SUCCESS_CODE = "INFO-000"
AUTH_ERROR_CODE = "INFO-100"                                  # 인증키 오류. 다른 장소를 불러도 똑같이 실패
RETRYABLE_CODES = {"ERROR-500", "ERROR-600", "ERROR-601"}     # 서버, DB 쪽 오류
RETRYABLE_HTTP = {429, 500, 502, 503, 504}

BUCKET = "bronze-realtime"                    # BC카드 원본과 섞이지 않게 버킷을 나눔
OBJECT_PREFIX = "seoul_commercial/"
LOG_SCHEMA = "raw_realtime"
LOG_COLUMNS = ["slot", "place", "status", "reason", "data_time", "attempts", "received_at", "source_file"]


def now_kst():
    return datetime.now(KST)


# ===========================================================================
# 설정
# ===========================================================================

def read_int_setting(name, default):
    try:
        value = read_env_value(name)
    except ValueError:
        return default               # 적지 않았으면 기본값
    if not value.isdigit():
        raise ValueError(f"{name}은(는) 숫자여야 합니다: {value}")
    return int(value)


def read_interval_minutes():
    minutes = read_int_setting("REALTIME_INTERVAL_MINUTES", config.REALTIME_INTERVAL_MINUTES)
    if minutes not in ALLOWED_INTERVALS:
        raise ValueError(f"REALTIME_INTERVAL_MINUTES는 {ALLOWED_INTERVALS} 중 하나여야 합니다: {minutes}")
    return minutes


def read_places():
    """수집할 장소 이름. 수집순서가 앞선 것부터 REALTIME_PLACE_COUNT곳."""
    places = pd.read_csv(PLACES_FILE).sort_values("수집순서")["장소명"].tolist()
    count = read_int_setting("REALTIME_PLACE_COUNT", config.REALTIME_PLACE_COUNT)
    if not 1 <= count <= len(places):
        raise ValueError(f"REALTIME_PLACE_COUNT는 1 ~ {len(places)}이어야 합니다: {count}")
    return places[:count]


def slot_of(moment, interval_minutes):
    """시각이 속한 수집 시각(한국 시간). 예: 30분 주기의 10:47 → 10:30"""
    local = moment.astimezone(KST)
    return local.replace(minute=local.minute - local.minute % interval_minutes, second=0, microsecond=0)


# ===========================================================================
# 호출 한 번
# ===========================================================================

def find_key(node, names):
    """중첩된 JSON에서 names 중 하나인 키의 값을 찾습니다. 없으면 None."""
    if isinstance(node, dict):
        for name in names:
            if name in node:
                return node[name]
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            found = find_key(child, names)
            if found is not None:
                return found
    return None


def same_place(left, right):
    """띄어쓰기, 가운뎃점 같은 기호 차이는 무시하고 장소 이름을 비교합니다."""
    # 'ㆍ'(아래아)는 가운뎃점 대신 자주 쓰이지만 글자로 분류되어 따로 적습니다.
    return re.sub(r"[\W_ㆍ]", "", left) == re.sub(r"[\W_ㆍ]", "", right)


def judge_response(place, http_status, body):
    """응답이 쓸 수 있는 것인지 판단합니다.

    서울시 API는 오류도 HTTP 200으로 보내고, json을 요청해도 오류는 XML로 올 수 있습니다. 그래서 상태 코드만 보지 않습니다.

    Returns: {'status', 'reason', 'code', 'data_time', 'retryable'}
    """
    def failed(reason, code=None, retryable=False):
        return {"status": FAILED, "reason": reason, "code": code, "data_time": None, "retryable": retryable}

    if http_status != 200:
        return failed(f"HTTP {http_status}", retryable=http_status in RETRYABLE_HTTP)
    try:
        payload = json.loads(body)
    except ValueError:
        found = re.search(r"(?:INFO|ERROR)-\d{3}", body)
        if found:
            return failed(found.group(), found.group(), found.group() in RETRYABLE_CODES)
        return failed("JSON이 아닌 응답", retryable=True)         # 중간에 잘렸을 수 있어 다시 부름

    code = find_key(payload, ["RESULT.CODE", "resultCode", "CODE"])
    if code not in (None, SUCCESS_CODE):
        return failed(str(code), str(code), code in RETRYABLE_CODES)
    commercial = find_key(payload, ["LIVE_CMRCL_STTS"])
    if not commercial:
        return failed("상권 값 없음", code)
    answered = find_key(payload, ["AREA_NM"])
    if answered and not same_place(str(answered), place):
        return failed(f"다른 장소의 응답: {answered}", code)
    data_time = find_key(commercial, ["CMRCL_TIME"])
    return {"status": SUCCESS, "reason": None, "code": code,
            "data_time": None if data_time is None else str(data_time), "retryable": False}


class CommercialClient:
    """장소 하나를 한 번 부릅니다. 다시 부를지는 collect_slot이 정합니다."""

    def __init__(self, api_key, session=None, timeout_seconds=10, clock=now_kst):
        self.api_key, self.timeout_seconds, self.clock = api_key, timeout_seconds, clock
        self.session = session or requests.Session()

    def fetch(self, place):
        record = {"place": place, "requested_at": self.clock().isoformat(), "http_status": None, "body": None}
        url = API_URL.format(key=quote(self.api_key, safe=""), place=quote(place, safe=""))
        try:
            response = self.session.get(url, timeout=self.timeout_seconds)
        except requests.RequestException as error:
            # requests의 오류 메시지에는 주소(인증키 포함)가 들어 있어 종류만 남깁니다.
            return {**record, "received_at": None, "status": FAILED, "code": None, "data_time": None,
                    "reason": f"연결 오류 ({type(error).__name__})", "retryable": True}
        body = response.content.decode("utf-8", errors="replace")
        if self.api_key != SAMPLE_KEY:
            body = body.replace(self.api_key, "***")         # 오류 응답이 요청 주소를 되돌려 주는 경우 대비
        return {**record, "received_at": self.clock().isoformat(), "http_status": response.status_code, "body": body,
                **judge_response(place, response.status_code, body)}


# ===========================================================================
# 수집 한 번 = 파일 하나
# ===========================================================================

def slot_path(output_dir, slot):
    """<output_dir>/date=2026-12-24/1030.json.gz"""
    return Path(output_dir) / f"date={slot:%Y-%m-%d}" / f"{slot:%H%M}.json.gz"


def write_run(path, run):
    """임시 파일에 다 쓴 뒤 이름을 바꿉니다. 쓰는 중에 꺼져도 반쯤 쓴 파일이 남지 않습니다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    content = json.dumps(run, ensure_ascii=False, sort_keys=True).encode("utf-8")
    temporary.write_bytes(gzip.compress(content, mtime=0))
    os.replace(temporary, path)


def read_run(path):
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def collect_slot(client, places, interval_minutes, output_dir=None, max_rounds=3, retry_wait_seconds=20,
                 clock=now_kst, sleep=time.sleep):
    """지금 수집 시각의 모든 장소를 받고, 실패한 장소만 최대 max_rounds번까지 부릅니다.

    한 바퀴 돌 때마다 저장하므로 다시 부르다가 꺼져도 앞에서 받은 것은 남습니다.
    다음 수집 시각이 되면 다시 부르기를 멈춥니다.

    Returns: 저장한 수집 기록 (dict)
    """
    slot = slot_of(clock(), interval_minutes)
    deadline = slot + timedelta(minutes=interval_minutes)
    path = slot_path(output_dir or config.REALTIME_DIR, slot)
    records = {}
    if path.exists():
        records = {record["place"]: record for record in read_run(path)["records"]}

    pending = [place for place in places if records.get(place, {}).get("status") != SUCCESS]
    stop_reason = None
    for round_number in range(1, max_rounds + 1):
        if not pending:
            break
        if round_number > 1:
            sleep(retry_wait_seconds * 2 ** (round_number - 2))
        for place in pending:
            attempts = records.get(place, {}).get("attempts", 0)
            if stop_reason is None and clock() >= deadline:
                stop_reason = "다음 수집 시각이 되어 부르지 못함"
            if stop_reason:
                # 이미 불러 본 장소는 그때의 실패 이유를 남겨 둡니다.
                records.setdefault(place, {"place": place, "status": FAILED, "reason": stop_reason, "code": None,
                                           "attempts": 0, "requested_at": None, "received_at": None,
                                           "http_status": None, "data_time": None, "body": None, "retryable": False})
                continue
            records[place] = {**client.fetch(place), "attempts": attempts + 1}
            if records[place]["code"] == AUTH_ERROR_CODE:
                stop_reason = f"인증키 오류({AUTH_ERROR_CODE})로 부르지 않음"
        run = {"slot": slot.isoformat(), "interval_minutes": interval_minutes, "places": list(records),
               "records": list(records.values())}
        write_run(path, run)
        if stop_reason:
            break
        pending = [place for place in pending if records[place]["retryable"]]
    return read_run(path)


def summarize_run(run):
    """화면과 Airflow 기록에 남길 요약. 응답 본문은 넣지 않습니다."""
    failed = {record["place"]: record["reason"] for record in run["records"] if record["status"] != SUCCESS}
    return {"slot": run["slot"], "places": len(run["records"]), "success": len(run["records"]) - len(failed),
            "calls": sum(record["attempts"] for record in run["records"]),
            "data_times": sorted({record["data_time"] for record in run["records"] if record["data_time"]}),
            "failed": failed}


# ===========================================================================
# 수집 기록: 받은 것, 실패한 것, 실행되지 않은 것
# ===========================================================================

def run_paths(output_dir=None):
    return sorted(Path(output_dir or config.REALTIME_DIR).glob("date=*/*.json.gz"))


def collection_log(output_dir=None, as_of=None):
    """예정된 수집 시각 × 장소마다 한 줄. 보관한 파일만 읽어 만들기 때문에 언제든 똑같이 다시 만들 수 있습니다.

    파일이 없는 시각은 바로 앞 파일의 주기와 장소로 채워 '미실행'으로 둡니다.
    그래서 주기나 장소 수를 중간에 바꿔도 지난 기록의 예정 수가 달라지지 않습니다.
    마지막 파일 뒤로는 as_of까지 이미 끝난 수집 시각만 셉니다(지금 진행 중인 시각은 누락이 아님).
    """
    output_dir = Path(output_dir or config.REALTIME_DIR)
    as_of = as_of or now_kst()
    paths = run_paths(output_dir)
    rows = []
    previous = None       # (수집 시각, 주기, 장소)

    def fill_gap(until):
        slot, interval, places = previous
        slot += interval
        while slot < until:
            rows.extend({"slot": slot, "place": place, "status": NOT_RUN, "reason": "수집이 실행되지 않음",
                         "attempts": 0} for place in places)
            slot += interval

    for path in paths:
        run = read_run(path)
        slot, interval = datetime.fromisoformat(run["slot"]), timedelta(minutes=run["interval_minutes"])
        if previous:
            fill_gap(slot)
        rows.extend({"slot": slot, "source_file": path.relative_to(output_dir).as_posix(),
                     **{name: record[name] for name in
                        ("place", "status", "reason", "data_time", "attempts", "received_at")}}
                    for record in run["records"])
        previous = slot, interval, run["places"]
    if previous:
        fill_gap(as_of - previous[1] + timedelta(microseconds=1))
    return pd.DataFrame(rows, columns=LOG_COLUMNS)


def missing_table(log):
    """빠진 시각과 장소만."""
    return log[log["status"] != SUCCESS].reset_index(drop=True)


def daily_success(log):
    """날짜별 예정, 성공, 성공률(%). 기획안의 '수집 신뢰성' (예정 호출 대비 성공)."""
    dates = log["slot"].map(lambda slot: slot.strftime("%Y-%m-%d"))
    success = (log["status"] == SUCCESS).groupby(dates).agg(["size", "sum"])
    table = success.rename(columns={"size": "예정", "sum": "성공"}).rename_axis("날짜").reset_index()
    table["성공률(%)"] = (table["성공"] / table["예정"] * 100).round(1)
    return table


# ===========================================================================
# 객체 저장소, PostgreSQL
# ===========================================================================

def upload_runs(store, output_dir=None, recheck_days=2):
    """저장소에 없는 파일을 올립니다. 저장소가 꺼져 있던 동안의 파일도 다음 실행 때 함께 올라갑니다.

    최근 recheck_days일 파일은 다시 부르기로 내용이 바뀔 수 있어 지문까지 비교합니다.
    Returns: 올린 파일 수
    """
    output_dir = Path(output_dir or config.REALTIME_DIR)
    paths = run_paths(output_dir)
    store.ensure_bucket()
    existing = set(store.list_keys(OBJECT_PREFIX))
    recent = set(sorted({path.parent.name for path in paths})[-recheck_days:])
    uploaded = 0
    for path in paths:
        key = OBJECT_PREFIX + path.relative_to(output_dir).as_posix()
        if key not in existing or path.parent.name in recent:
            uploaded += store.upload_if_changed(path, key) != "변경 없음"
    return uploaded


def load_collection_log(warehouse, output_dir=None, as_of=None):
    """수집 기록을 raw_realtime.collection_log에 넣습니다. 파일에서 전체를 다시 만들어 한 트랜잭션으로 바꿔 넣습니다."""
    from ..storage.warehouse import RawTable      # 수집만 할 때는 DB 라이브러리가 필요 없어 여기서 가져옴

    log = collection_log(output_dir, as_of)
    log["slot"] = log["slot"].map(lambda moment: moment.isoformat())
    table = RawTable(
        "collection_log",
        (("slot", "timestamptz"), ("place", "text"), ("status", "text"), ("reason", "text"), ("data_time", "text"),
         ("attempts", "integer"), ("received_at", "timestamptz"), ("source_file", "text")),
        "attempts",
        "서울 실시간 상권현황 수집 기록. 예정된 수집 시각 × 장소마다 한 줄. status가 '성공'이 아니면 누락",
    )
    fingerprint = hashlib.sha256(log.to_csv(index=False).encode("utf-8")).hexdigest()
    return warehouse.load(table, lambda: log, fingerprint)


# ===========================================================================
# 명령
# ===========================================================================

def collect_from_environment():
    client = CommercialClient(read_env_value("SEOUL_API_KEY"))
    return summarize_run(collect_slot(client, read_places(), read_interval_minutes()))


def upload_from_environment():
    from ..storage.object_store import ObjectStore
    return upload_runs(ObjectStore.from_environment(bucket=BUCKET))


def load_log_from_environment():
    from ..storage.warehouse import Warehouse
    return load_collection_log(Warehouse.from_environment(schema=LOG_SCHEMA))


def print_missing():
    log = collection_log()
    if log.empty:
        print("아직 수집한 파일이 없습니다.")
        return
    print(daily_success(log).to_string(index=False))
    missing = missing_table(log)
    print(f"\n빠진 것 {len(missing)}건")
    if len(missing):
        missing["slot"] = missing["slot"].map(lambda slot: slot.strftime("%Y-%m-%d %H:%M"))
        print(missing[["slot", "place", "status", "reason", "attempts"]].to_string(index=False))


def main():
    parser = argparse.ArgumentParser(description="서울시 실시간 상권현황 수집기")
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="지금 수집 시각의 장소를 모두 받아 저장")
    collect.add_argument("--sample", action="store_true",
                         help=f"인증키 없이 {SAMPLE_PLACE}만 시험. 결과는 data/realtime_sample에 따로 저장")
    commands.add_parser("missing", help="날짜별 성공률과 빠진 시각, 장소")
    commands.add_parser("upload", help="저장소에 없는 파일 올리기")
    commands.add_parser("load-log", help="수집 기록을 PostgreSQL 표로")
    arguments = parser.parse_args()

    try:
        if arguments.command == "collect":
            if arguments.sample:
                run = collect_slot(CommercialClient(SAMPLE_KEY), [SAMPLE_PLACE], read_interval_minutes(),
                                   config.REALTIME_SAMPLE_DIR)
                summary = summarize_run(run)
            else:
                summary = collect_from_environment()
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            if summary["success"] == 0:
                raise SystemExit("[실패] 한 곳도 받지 못했습니다. 위의 이유를 확인해 주세요.")
        elif arguments.command == "missing":
            print_missing()
        elif arguments.command == "upload":
            print(f"올린 파일 {upload_from_environment()}개")
        else:
            print(load_log_from_environment())
    except ValueError as error:
        raise SystemExit(f"[중단] {error}")


if __name__ == "__main__":
    main()
