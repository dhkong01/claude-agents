"""
PWA용 JSON 데이터 내보내기
trend_result, vcp, canslim, portfolio → docs/data/*.json
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from data_utils import market_today, YF_SESSION

BASE_DIR  = Path(__file__).parent
CACHE_DIR = BASE_DIR / "cache"
REPO_ROOT = BASE_DIR.parent.parent
DOCS_DATA = REPO_ROOT / "docs" / "data"
DOCS_DATA.mkdir(parents=True, exist_ok=True)


def _read(path: Path) -> dict | list | None:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except Exception:
        return None


def export_trend(today: str) -> bool:
    src = CACHE_DIR / f"trend_result_{today}.json"
    if not src.exists():
        # 가장 최근 결과 파일 사용
        files = sorted(CACHE_DIR.glob("trend_result_*.json"), reverse=True)
        if not files:
            print("[export] trend_result 파일 없음", file=sys.stderr)
            return False
        src = files[0]
        print(f"[export] 최신 결과 사용: {src.name}")

    data = _read(src)
    if not data:
        return False

    out = DOCS_DATA / "trend_latest.json"
    # 기존 파일이 더 최신 날짜면 덮어쓰지 않음 (로컬 수동 실행 시 퇴행 방지)
    existing = _read(out)
    if existing and existing.get("date", "") > data.get("date", ""):
        print(f"[export] trend_latest.json 유지 (기존={existing['date']} > 캐시={data.get('date')})")
        return True
    # 새 데이터가 비어있는데 기존 데이터에 내용이 있으면 덮어쓰지 않음 (다운로드 실패 방지)
    new_rs90 = data.get("rs90_count", 0)
    if new_rs90 == 0 and existing and existing.get("rs90_count", 0) > 0:
        print(f"[export] trend_latest.json 유지 (새 데이터 rs90=0, 기존 rs90={existing['rs90_count']})")
        return True

    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[export] trend_latest.json → {out}")
    return True


def export_vcp() -> bool:
    src  = CACHE_DIR / "vcp_top20.json"
    data = _read(src)
    if not data:
        print("[export] vcp_top20.json 없음", file=sys.stderr)
        return False
    out = DOCS_DATA / "vcp_top20.json"
    existing = _read(out)
    # 새 데이터가 비어있는데 기존 데이터가 있으면 덮어쓰지 않음
    if not data.get("stocks") and existing and existing.get("stocks"):
        print(f"[export] vcp_top20.json 유지 (새 데이터 빈값, 기존 {len(existing['stocks'])}종목)")
        return True
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[export] vcp_top20.json → {out}")
    return True


def export_canslim() -> bool:
    src  = CACHE_DIR / "canslim_top10.json"
    data = _read(src)
    if not data:
        print("[export] canslim_top10.json 없음", file=sys.stderr)
        return False
    out = DOCS_DATA / "canslim_top10.json"
    existing = _read(out)
    # 빈 데이터 보호: top10이 비어있는데 기존에 데이터 있으면 유지
    if not data.get("top10") and existing and existing.get("top10"):
        print(f"[export] canslim_top10.json 유지 (새 데이터 빈값, 기존 {len(existing['top10'])}종목)")
        return True
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[export] canslim_top10.json → {out}")
    return True


def export_portfolio(today: str) -> bool:
    """보유 정보는 공개 웹에 내보내지 않는다 (대시보드는 브라우저에 저장한 값을 사용)."""
    return True


def export_rs(top_n: int = 30) -> bool:
    """RS 순위 데이터 내보내기: cache/rs90.json → docs/data/rs_top30.json"""
    src = CACHE_DIR / "rs90.json"
    data = _read(src)
    if not data:
        print("[export] rs90.json 없음", file=sys.stderr)
        return False

    stocks = data.get("stocks", [])
    out = DOCS_DATA / "rs_top30.json"
    existing = _read(out)
    # 빈 데이터 보호: rs90=0인데 기존 데이터 있으면 유지
    if data.get("rs90_count", 0) == 0 and existing and existing.get("rs90_count", 0) > 0:
        print(f"[export] rs_top30.json 유지 (새 데이터 rs90=0, 기존 rs90={existing['rs90_count']})")
        return True

    # 이미 rs_rating 내림차순 정렬되어 있음. top_n만 내보냄
    out_data = {
        "date":      data.get("date", ""),
        "rs90_count": data.get("rs90_count", len(stocks)),
        "stocks":    stocks[:top_n],
    }

    out.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[export] rs_top30.json → {out} ({len(out_data['stocks'])}종목)")
    return True


def export_reversal() -> bool:
    """역배열→정배열 전환 + VCP 돌파 스크리너: cache/reversal_top20.json → docs/data/reversal_top20.json"""
    src  = CACHE_DIR / "reversal_top20.json"
    data = _read(src)
    if not data:
        print("[export] reversal_top20.json 없음", file=sys.stderr)
        return False
    out = DOCS_DATA / "reversal_top20.json"
    existing = _read(out)
    if not data.get("stocks") and existing and existing.get("stocks"):
        print(f"[export] reversal_top20.json 유지 (새 데이터 빈값, 기존 {len(existing['stocks'])}종목)")
        return True
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[export] reversal_top20.json → {out} ({len(data.get('stocks', []))}종목)")
    return True


if __name__ == "__main__":
    today = market_today()
    print(f"[export] PWA 데이터 내보내기 시작 ({today})")
    export_trend(today)
    export_vcp()
    export_canslim()
    export_portfolio(today)
    export_rs()
    export_reversal()
    print("[export] 완료")
