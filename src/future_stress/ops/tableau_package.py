"""Tableau Public에 올릴 패키지 통합 문서(`.twbx`)를 만든다.

.twbx는 .twb와 데이터 파일을 zip으로 묶은 것이다. 통합 문서가 읽는 합성 CSV만 넣는다.
원본 카드 결제 집계(`tableau/data/original/`)는 어떤 경우에도 넣지 않는다. Tableau Public에 올린
통합 문서는 누구나 데이터까지 내려받을 수 있기 때문이다.

    python -m future_stress.ops.tableau_package

결과는 `tableau/dist/future_consumer_stress.twbx`. git에는 올리지 않는다(tableau/.gitignore).
zip 안의 CSV 위치는 .twb가 읽는 상대 경로(data/synthetic/)와 같게 둔다.
"""
from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

from future_stress.ops import tableau_workbook as tw

PACKAGE_PATH = tw.TABLEAU_DIR / "dist" / "future_consumer_stress.twbx"


def package_members(tableau_dir: Path = tw.TABLEAU_DIR) -> list[tuple[Path, str]]:
    """(디스크 위 파일, zip 안 이름) 목록. 규칙을 어기거나 CSV가 모자라면 ValueError."""
    if "original" in tw.DATA_DIR.lower():
        raise ValueError(f"원본 데이터 폴더는 패키지에 넣을 수 없습니다: {tw.DATA_DIR}")
    workbook = tableau_dir / tw.WORKBOOK_PATH.name
    if not workbook.exists():
        raise ValueError(f"통합 문서가 없습니다: {workbook}. 먼저 tableau_workbook을 실행하세요")
    if "original" in workbook.read_text(encoding="utf-8").lower():
        raise ValueError("통합 문서가 원본 데이터 폴더를 가리킵니다")
    data_dir = tableau_dir / tw.DATA_DIR
    missing = [t for t in tw.TABLE_COLUMNS if not (data_dir / f"{t}.csv").exists()]
    if missing:
        raise ValueError(f"합성 CSV가 없습니다({', '.join(missing)}). tableau/README.md 1번 순서로 내보내세요")
    problems = tw.check_against_csv(data_dir)
    if problems:
        raise ValueError("CSV 머리글이 생성기와 다릅니다: " + "; ".join(problems))
    members = [(workbook, workbook.name)]
    members += [(data_dir / f"{t}.csv", f"{tw.DATA_DIR}/{t}.csv") for t in tw.TABLE_COLUMNS]
    return members


def build_package(output: Path = PACKAGE_PATH, tableau_dir: Path = tw.TABLEAU_DIR) -> Path:
    members = package_members(tableau_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".twbx.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for path, name in members:
            z.write(path, name)
    tmp.replace(output)
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    try:
        path = build_package()
    except ValueError as e:
        print("문제:", e)
        return 1
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            print(f"{info.file_size:>12,}  {info.filename}")
    print(f"썼습니다: {path.relative_to(tw.ROOT)} ({path.stat().st_size:,} 바이트)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
