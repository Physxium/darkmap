from pathlib import Path
import json
import sys

import pandas as pd
import geopandas as gpd

from region_rules import (
    parse_population_region,
    is_population_service_region,
    normalize_crime_region,
    normalize_integrity_region,
    normalize_polygon_region,
)


# ============================================================
# 경로
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

RAW_DIR = ROOT / "raw"
DATA_DIR = ROOT / "data"

CRIME_FILE = RAW_DIR / "crime.csv"
INTEGRITY_FILE = RAW_DIR / "integrity.csv"
POPULATION_FILE = RAW_DIR / "population.csv"
SOURCES_FILE = RAW_DIR / "sources.json"

REGIONS_SHP = RAW_DIR / "regions" / "regions.shp"

OUTPUT_JSON = DATA_DIR / "regions.json"
OUTPUT_GEOJSON = DATA_DIR / "regions.geojson"


# 웹용 경계 단순화 수준.
# EPSG:5179 투영좌표계에서 약 100 m 단위로 단순화한다.
SIMPLIFY_METERS = 100


# ============================================================
# Darkmap 사용자용 범죄 분류
# ============================================================

CRIME_GROUPS = {
    "violent": {
        "label": "강력범죄",
        "items": [
            "살인기수",
            "살인미수등",
            "강도",
            "방화",
        ],
    },

    "sexual_violence": {
        "label": "성폭력",
        "items": [
            "강간",
            "유사강간",
            "강제추행",
            "기타 강간/강제추행등",
        ],
    },

    "theft": {
        "label": "절도",
        "items": [
            "절도범죄",
        ],
    },

    "violence_threat": {
        "label": "폭력·위협",
        "items": [
            "상해",
            "폭행",
            "체포/감금",
            "협박",
            "약취/유인",
            "폭력행위등",
            "공갈",
            "손괴",
        ],
    },

    "fraud_economic": {
        "label": "사기·경제",
        "items": [
            "사기",
            "횡령",
            "배임",
            "특별경제범죄",
            "통화",
            "문서/인장",
            "유가증권인지",
        ],
    },

    "public_election": {
        "label": "공직·선거",
        "items": [
            "직무유기",
            "직권남용",
            "증수뢰",
            "선거범죄",
        ],
    },

    "drugs": {
        "label": "마약",
        "items": [
            "마약범죄",
        ],
    },
}


# ============================================================
# 공통 유틸리티
# ============================================================

def fail(message):
    print()
    print(f"❌ {message}")
    sys.exit(1)


def read_csv_auto(path):
    """
    공공데이터 CSV에서 흔히 사용하는 인코딩을 순서대로 시도한다.
    """

    encodings = (
        "utf-8-sig",
        "cp949",
        "euc-kr",
    )

    last_error = None

    for encoding in encodings:
        try:
            return pd.read_csv(
                path,
                encoding=encoding,
            )
        except UnicodeDecodeError as exc:
            last_error = exc

    fail(
        f"CSV 인코딩을 읽을 수 없습니다: {path}\n"
        f"{last_error}"
    )


def parse_int(value):
    """쉼표가 포함된 숫자 등을 int로 변환."""

    if pd.isna(value):
        return 0

    if isinstance(value, (int, float)):
        return int(value)

    value = str(value)
    value = value.replace(",", "")
    value = value.strip()

    if not value:
        return 0

    return int(float(value))


def parse_grade(value):
    """
    청렴도 등급 파싱.

    '2등급' -> 2
    '-' / 빈값 -> None
    """

    if pd.isna(value):
        return None

    value = str(value).strip()

    if not value or value == "-":
        return None

    digits = "".join(
        ch for ch in value
        if ch.isdigit()
    )

    if not digits:
        return None

    return int(digits)


def load_sources():
    if not SOURCES_FILE.exists():
        fail(
            "raw/sources.json 파일이 없습니다."
        )

    try:
        with open(
            SOURCES_FILE,
            "r",
            encoding="utf-8",
        ) as f:
            return json.load(f)

    except json.JSONDecodeError as exc:
        fail(
            "raw/sources.json 형식이 잘못되었습니다.\n"
            f"{exc}"
        )


def print_set_difference(title, values):
    values = sorted(values)

    if not values:
        print(f"✓ {title}: 없음")
        return

    print(f"⚠ {title}: {len(values)}개")

    for value in values:
        print(f"  - {value}")


# ============================================================
# Population
# ============================================================

def build_population_master(df):
    """
    주민등록인구 데이터에서 Darkmap의 canonical region 목록을 생성한다.
    """

    if "행정구역" not in df.columns:
        fail(
            "population.csv에 '행정구역' 컬럼이 없습니다."
        )

    population_column = next(
        (
            column
            for column in df.columns
            if column.endswith("_총인구수")
        ),
        None,
    )

    if population_column is None:
        fail(
            "population.csv에서 "
            "총인구수 컬럼을 찾지 못했습니다."
        )

    regions = {}

    for _, row in df.iterrows():
        name, code = parse_population_region(
            row["행정구역"]
        )

        if not is_population_service_region(
            name,
            code,
        ):
            continue

        if name in regions:
            fail(
                f"인구 데이터 지역 중복: {name}"
            )

        population = parse_int(
            row[population_column]
        )

        if population <= 0:
            fail(
                f"인구가 0 이하입니다: "
                f"{name} ({population})"
            )

        regions[name] = {
            "region_code": code,
            "region_name": name,
            "population": population,
        }

    if not regions:
        fail(
            "population.csv에서 서비스 지역을 "
            "하나도 만들지 못했습니다."
        )

    return regions


# ============================================================
# Crime
# ============================================================

def validate_crime_groups(crime_df):
    """
    CRIME_GROUPS의 항목이 실제 원자료에 존재하는지,
    중복 배정되지는 않았는지 검증한다.
    """

    required = {
        "범죄대분류",
        "범죄중분류",
    }

    missing = required - set(crime_df.columns)

    if missing:
        fail(
            "crime.csv 필수 컬럼 누락: "
            + ", ".join(sorted(missing))
        )

    source_items = set(
        crime_df["범죄중분류"]
        .astype(str)
        .str.strip()
    )

    assigned = {}

    for group_key, group in CRIME_GROUPS.items():
        for item in group["items"]:

            if item not in source_items:
                fail(
                    f"범죄 항목 '{item}'이 "
                    "crime.csv에 없습니다.\n"
                    "원본 통계 구조가 변경됐는지 "
                    "확인하세요."
                )

            if item in assigned:
                fail(
                    f"범죄 항목 '{item}'이 "
                    f"'{assigned[item]}'와 "
                    f"'{group_key}'에 중복 배정됐습니다."
                )

            assigned[item] = group_key

    other_items = sorted(
        source_items - set(assigned)
    )

    return source_items, assigned, other_items


def build_crime_data(df):
    """
    경찰청 원자료를 사용자용 범죄 그룹으로 재분류한다.
    """

    _, _, other_items = validate_crime_groups(
        df
    )

    # 첫 두 컬럼은 범죄대분류 / 범죄중분류
    region_columns = df.columns[2:]

    crime_data = {}

    for column in region_columns:

        canonical = normalize_crime_region(
            column
        )

        if canonical is None:
            continue

        if canonical not in crime_data:
            crime_data[canonical] = {
                "source_columns": [],
                "official_total": 0,
                "groups": {
                    key: 0
                    for key in CRIME_GROUPS
                },
                "other": 0,
            }

        entry = crime_data[canonical]

        entry["source_columns"].append(
            str(column)
        )

        values = {}

        for _, row in df.iterrows():
            item = str(
                row["범죄중분류"]
            ).strip()

            values[item] = parse_int(
                row[column]
            )

        # 경찰청 원자료 38개 중분류 전체
        official_total = sum(
            values.values()
        )

        entry["official_total"] += (
            official_total
        )

        # Darkmap 주요 그룹
        for key, group in CRIME_GROUPS.items():
            count = sum(
                values[item]
                for item in group["items"]
            )

            entry["groups"][key] += count

        # 주요 그룹에서 제외된 나머지
        other_count = sum(
            values[item]
            for item in other_items
        )

        entry["other"] += other_count

    return crime_data, other_items


# ============================================================
# Integrity
# ============================================================

def build_integrity_data(df):
    """
    청렴도를 기초자치단체와 광역자치단체로 나누어 저장한다.
    """

    required = {
        "기관명",
        "기관유형",
        "종합청렴도",
        "청렴체감도",
        "청렴노력도",
    }

    missing = required - set(df.columns)

    if missing:
        fail(
            "integrity.csv 필수 컬럼 누락: "
            + ", ".join(sorted(missing))
        )

    direct = {}
    province = {}

    for _, row in df.iterrows():

        organization_type = str(
            row["기관유형"]
        ).strip()

        name = normalize_integrity_region(
            row["기관명"]
        )

        payload = {
            "overall": parse_grade(
                row["종합청렴도"]
            ),
            "perception": parse_grade(
                row["청렴체감도"]
            ),
            "effort": parse_grade(
                row["청렴노력도"]
            ),
        }

        if organization_type == "기초자치단체":

            if name in direct:
                fail(
                    f"청렴도 기초자치단체 중복: "
                    f"{name}"
                )

            direct[name] = payload

        elif organization_type == "광역자치단체":

            if name in province:
                fail(
                    f"청렴도 광역자치단체 중복: "
                    f"{name}"
                )

            province[name] = payload

    return direct, province


def get_province_name(region_name):
    """
    Darkmap 지역명에서 광역단체 이름을 얻는다.

    경기도 수원시
    -> 경기도

    서울특별시 종로구
    -> 서울특별시

    세종특별자치시
    -> 세종특별자치시
    """

    parts = region_name.split()

    if len(parts) == 1:
        return region_name

    return parts[0]


# ============================================================
# Polygon
# ============================================================

def build_polygons():
    """
    센서스 시군구 SHP를 Darkmap의 229개 지역 단위로 변환한다.

    일반구는 상위 시 이름으로 정규화한 뒤 dissolve한다.
    """

    if not REGIONS_SHP.exists():
        fail(
            f"경계 SHP 파일이 없습니다: "
            f"{REGIONS_SHP}"
        )

    try:
        gdf = gpd.read_file(
            REGIONS_SHP,
            encoding="cp949",
        )
    except Exception as exc:
        fail(
            "regions.shp를 읽지 못했습니다.\n"
            f"{exc}"
        )

    required_columns = {
        "SIGUNGU_CD",
        "SIGUNGU_NM",
    }

    missing = (
        required_columns
        - set(gdf.columns)
    )

    if missing:
        fail(
            "regions.shp 필수 컬럼 누락: "
            + ", ".join(sorted(missing))
        )

    if gdf.crs is None:
        fail(
            "regions.shp의 좌표계(CRS)를 "
            "확인할 수 없습니다."
        )

    try:
        gdf["canonical_name"] = gdf.apply(
            lambda row: normalize_polygon_region(
                row["SIGUNGU_CD"],
                row["SIGUNGU_NM"],
            ),
            axis=1,
        )

    except Exception as exc:
        fail(
            "Polygon 행정구역 이름 정규화 실패.\n"
            f"{exc}"
        )

    # 일반구들을 상위 시 polygon으로 합침.
    #
    # 수원시 장안구 + 권선구 + 팔달구 + 영통구
    # -> 경기도 수원시
    try:
        gdf = gdf.dissolve(
            by="canonical_name",
            as_index=False,
        )
    except Exception as exc:
        fail(
            "Polygon dissolve 실패.\n"
            f"{exc}"
        )

    # 단순화를 미터 단위로 안정적으로 수행하기 위해
    # 한국 투영좌표계 EPSG:5179로 변환한다.
    try:
        projected = gdf.to_crs(
            epsg=5179
        )

        projected["geometry"] = (
            projected.geometry.simplify(
                tolerance=SIMPLIFY_METERS,
                preserve_topology=True,
            )
        )

        gdf = projected.to_crs(
            epsg=4326
        )

    except Exception as exc:
        fail(
            "Polygon 좌표계 변환/단순화 실패.\n"
            f"{exc}"
        )

    return gdf


# ============================================================
# Main
# ============================================================

def main():

    print()
    print("=== Darkmap 데이터 빌드 ===")
    print()

    # --------------------------------------------------------
    # 필수 파일 확인
    # --------------------------------------------------------

    required_files = [
        CRIME_FILE,
        INTEGRITY_FILE,
        POPULATION_FILE,
        SOURCES_FILE,
        REGIONS_SHP,
    ]

    print("[원본 파일]")

    for path in required_files:

        if path.exists():
            print(
                f"✓ {path.relative_to(ROOT)}"
            )

        else:
            fail(
                f"필수 파일 없음: "
                f"{path.relative_to(ROOT)}"
            )

    print()

    # --------------------------------------------------------
    # 로드
    # --------------------------------------------------------

    sources = load_sources()

    crime_df = read_csv_auto(
        CRIME_FILE
    )

    integrity_df = read_csv_auto(
        INTEGRITY_FILE
    )

    population_df = read_csv_auto(
        POPULATION_FILE
    )

    # --------------------------------------------------------
    # 변환
    # --------------------------------------------------------

    master = build_population_master(
        population_df
    )

    crime_data, other_crime_items = (
        build_crime_data(
            crime_df
        )
    )

    integrity_direct, integrity_province = (
        build_integrity_data(
            integrity_df
        )
    )

    polygons = build_polygons()

    # --------------------------------------------------------
    # 지역 검증
    # --------------------------------------------------------

    master_regions = set(
        master
    )

    crime_regions = set(
        crime_data
    )

    polygon_regions = set(
        polygons["canonical_name"]
    )

    print("[지역 기준]")
    print(
        f"인구 기반 표준 지역 : "
        f"{len(master_regions)}"
    )
    print(
        f"범죄 지역           : "
        f"{len(crime_regions)}"
    )
    print(
        f"Polygon 지역        : "
        f"{len(polygon_regions)}"
    )
    print()

    crime_missing = (
        master_regions
        - crime_regions
    )

    crime_extra = (
        crime_regions
        - master_regions
    )

    polygon_missing = (
        master_regions
        - polygon_regions
    )

    polygon_extra = (
        polygon_regions
        - master_regions
    )

    print("[매칭 검증]")

    print_set_difference(
        "범죄 미매칭",
        crime_missing,
    )

    print_set_difference(
        "범죄에만 존재",
        crime_extra,
    )

    print_set_difference(
        "Polygon 미매칭",
        polygon_missing,
    )

    print_set_difference(
        "Polygon에만 존재",
        polygon_extra,
    )

    # 범죄와 polygon은 서비스 핵심 데이터이므로
    # master 지역에서 하나라도 빠지면 빌드 실패.
    if crime_missing:
        fail(
            "범죄 데이터가 없는 서비스 지역이 있습니다.\n"
            "region_rules.py와 행정구역 개편 여부를 "
            "확인하세요."
        )

    if polygon_missing:
        fail(
            "Polygon이 없는 서비스 지역이 있습니다.\n"
            "region_rules.py 또는 regions.shp를 "
            "확인하세요."
        )

    print()

    # --------------------------------------------------------
    # 최종 서비스 데이터 생성
    # --------------------------------------------------------

    direct_count = 0
    fallback_count = 0
    no_integrity_count = 0

    fallback_regions = []
    no_integrity_regions = []

    output_regions = []

    for region_name in sorted(
        master_regions
    ):

        base = master[
            region_name
        ]

        population = base[
            "population"
        ]

        crime = crime_data[
            region_name
        ]

        # ----------------------------------------------------
        # 범죄 합계 검증
        # ----------------------------------------------------

        core_total = sum(
            crime["groups"].values()
        )

        other_total = crime[
            "other"
        ]

        official_total = crime[
            "official_total"
        ]

        # 모든 원자료 항목은 반드시
        # core 또는 other 중 정확히 하나에 속해야 함.
        if (
            core_total
            + other_total
            != official_total
        ):
            fail(
                f"범죄 합계 불일치: "
                f"{region_name}\n"
                f"  core_total     = "
                f"{core_total}\n"
                f"  other          = "
                f"{other_total}\n"
                f"  official_total = "
                f"{official_total}"
            )

        counts = {
            "core_total": core_total,
            "official_total": (
                official_total
            ),
            **crime["groups"],
            "other": other_total,
        }

        crime_output = {}

        for key, count in counts.items():

            per_100k = round(
                count
                / population
                * 100000,
                1,
            )

            crime_output[key] = {
                "count": count,
                "per_100k": per_100k,
            }

        # ----------------------------------------------------
        # 청렴도
        # ----------------------------------------------------

        # 기초자치단체 자체 평가를 우선 사용.
        integrity = (
            integrity_direct.get(
                region_name
            )
        )

        integrity_level = None
        integrity_region = None

        if integrity is not None:

            direct_count += 1

            integrity_level = "local"
            integrity_region = region_name

        else:

            province_name = (
                get_province_name(
                    region_name
                )
            )

            integrity = (
                integrity_province.get(
                    province_name
                )
            )

            if integrity is not None:

                fallback_count += 1

                integrity_level = (
                    "province"
                )

                integrity_region = (
                    province_name
                )

                fallback_regions.append(
                    (
                        region_name,
                        province_name,
                    )
                )

            else:

                no_integrity_count += 1

                no_integrity_regions.append(
                    region_name
                )

        # ----------------------------------------------------
        # 최종 지역 객체
        # ----------------------------------------------------

        output_regions.append(
            {
                "region_code": (
                    base["region_code"]
                ),

                "region_name": (
                    region_name
                ),

                "population": (
                    population
                ),

                "crime": (
                    crime_output
                ),

                "integrity": (
                    {
                        **integrity,
                        "level": (
                            integrity_level
                        ),
                        "region": (
                            integrity_region
                        ),
                    }
                    if integrity is not None
                    else None
                ),
            }
        )

    # --------------------------------------------------------
    # 청렴도 로그
    # --------------------------------------------------------

    print("[청렴도]")

    print(
        f"✓ 기초지자체 직접 평가 : "
        f"{direct_count}"
    )

    print(
        f"ℹ 광역 평가 fallback    : "
        f"{fallback_count}"
    )

    print(
        f"ℹ 데이터 없음           : "
        f"{no_integrity_count}"
    )

    if fallback_regions:

        print()
        print(
            "  광역 평가 적용 지역:"
        )

        for local, province in sorted(
            fallback_regions
        ):
            print(
                f"  - {local} "
                f"← {province}"
            )

    if no_integrity_regions:

        print()
        print(
            "  청렴도 데이터 없음:"
        )

        for region in sorted(
            no_integrity_regions
        ):
            print(
                f"  - {region}"
            )

    print()

    # --------------------------------------------------------
    # 범죄 분류 로그
    # --------------------------------------------------------

    print("[범죄 사용자 분류]")

    for key, group in CRIME_GROUPS.items():

        print(
            f"✓ {group['label']}: "
            + ", ".join(
                group["items"]
            )
        )

    print(
        "ℹ 기타: "
        + ", ".join(
            other_crime_items
        )
    )

    print()

    # --------------------------------------------------------
    # 출력 디렉터리
    # --------------------------------------------------------

    DATA_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    # --------------------------------------------------------
    # 프론트에서 범죄 태그 설명에 사용할 metadata
    # --------------------------------------------------------

    core_crime_items = [
        item
        for group in CRIME_GROUPS.values()
        for item in group["items"]
    ]
    
    # --------------------------------------------------------
    # regions.json
    # --------------------------------------------------------

    output = {
        "metadata": {
            "sources": sources,

            "region_count": (
                len(output_regions)
            ),

            "crime_categories": {
            "core_total": {
                "label": "전체",
                "items": core_crime_items,
            },

            **{
                key: {
                    "label": group["label"],
                    "items": group["items"],
                }
                for key, group
                in CRIME_GROUPS.items()
            },

            "other": {
                "label": "기타",
                "items": other_crime_items,
            },
        },

            "crime_total_definition": {
                "default": "core_total",

                "core_total": (
                    "Darkmap 주요 범죄 분류 합계 "
                    "(기타 제외)"
                ),

                "official_total": (
                    "경찰청 원자료 전체 "
                    "범죄 중분류 합계"
                ),

                "other": (
                    "Darkmap 주요 범죄 분류에 "
                    "포함되지 않은 범죄 합계"
                ),
            },
        },

        "regions": (
            output_regions
        ),
    }

    with open(
        OUTPUT_JSON,
        "w",
        encoding="utf-8",
    ) as f:

        json.dump(
            output,
            f,
            ensure_ascii=False,
            indent=2,
        )

    # --------------------------------------------------------
    # regions.geojson
    # --------------------------------------------------------

    web_polygons = polygons[
        polygons["canonical_name"]
        .isin(master_regions)
    ].copy()

    code_by_region = {
        name: data["region_code"]
        for name, data
        in master.items()
    }

    web_polygons[
        "region_code"
    ] = (
        web_polygons[
            "canonical_name"
        ].map(
            code_by_region
        )
    )

    web_polygons = web_polygons[
        [
            "region_code",
            "canonical_name",
            "geometry",
        ]
    ].rename(
        columns={
            "canonical_name": (
                "region_name"
            ),
        }
    )

    try:
        web_polygons.to_file(
            OUTPUT_GEOJSON,
            driver="GeoJSON",
            encoding="utf-8",
        )

    except Exception as exc:
        fail(
            "regions.geojson 저장 실패.\n"
            f"{exc}"
        )

    # --------------------------------------------------------
    # 완료
    # --------------------------------------------------------

    print("[출력]")

    print(
        f"✓ "
        f"{OUTPUT_JSON.relative_to(ROOT)}"
    )

    print(
        f"✓ "
        f"{OUTPUT_GEOJSON.relative_to(ROOT)}"
    )

    print()

    print(
        "✅ Darkmap 데이터 빌드 완료 "
        f"({len(output_regions)}개 지역)"
    )


if __name__ == "__main__":
    main()