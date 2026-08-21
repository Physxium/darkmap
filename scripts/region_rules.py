import re


# ============================================================
# 광역단체 명칭 정규화
# ============================================================

# 경찰청 범죄 CSV에서 사용하는 광역단체 이름을
# Darkmap 표준 명칭으로 변환한다.
CRIME_PROVINCE_ALIASES = {
    "서울": "서울특별시",
    "부산": "부산광역시",
    "대구": "대구광역시",
    "인천": "인천광역시",
    "광주": "광주광역시",
    "대전": "대전광역시",
    "울산": "울산광역시",
    "경기도": "경기도",
    "강원도": "강원특별자치도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전북특별자치도",
    "전남": "전라남도",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
}


# ============================================================
# 센서스 공간정보 지역 코드
# ============================================================

# 국토교통부 센서스 공간정보 공식 지역 코드표 기준.
#
# 참고:
# raw/regions/region_codes.xlsx
#
# regions.shp의 SIGUNGU_CD 앞 2자리가 아래 시도코드에 해당한다.
# 일반적인 법정동 행정코드와는 다른 코드 체계이므로 주의한다.
PROVINCE_BY_CENSUS_CODE = {
    "11": "서울특별시",
    "21": "부산광역시",
    "22": "대구광역시",
    "23": "인천광역시",
    "24": "광주광역시",
    "25": "대전광역시",
    "26": "울산광역시",
    "29": "세종특별자치시",
    "31": "경기도",
    "32": "강원특별자치도",
    "33": "충청북도",
    "34": "충청남도",
    "35": "전북특별자치도",
    "36": "전라남도",
    "37": "경상북도",
    "38": "경상남도",
    "39": "제주특별자치도",
}


# ============================================================
# 행정구역 예외 처리
# ============================================================

# 향후 행정구역 명칭 변경이 생겼을 때
# 자동 매칭이 불가능한 경우만 여기에 추가한다.
#
# key   = 원본 데이터에 등장하는 이름
# value = Darkmap에서 사용할 표준 이름
REGION_ALIASES = {
    # 예:
    # "경기도 화성특례시": "경기도 화성시",
}


# 현재 행정구역에서 사용하지 않을 과거 지역.
#
# 2024 경찰청 데이터에는 '경북 군위군' 컬럼이 남아 있으나
# 현재 행정구역은 '대구광역시 군위군'이며,
# 해당 과거 컬럼의 범죄값은 0이다.
REGION_EXCLUSIONS = {
    "경상북도 군위군",
}


# ============================================================
# 공통 유틸리티
# ============================================================

def clean_spaces(value: str) -> str:
    """연속 공백 제거 + 앞뒤 공백 제거."""
    return re.sub(r"\s+", " ", str(value)).strip()


def apply_region_alias(name: str) -> str:
    """명시적 행정구역 alias 적용."""
    name = clean_spaces(name)
    return REGION_ALIASES.get(name, name)


# ============================================================
# 주민등록인구
# ============================================================

def parse_population_region(value: str):
    """
    주민등록인구 CSV의 행정구역 문자열을 파싱한다.

    예:
        '경기도 수원시 (4111000000)'
        ->
        ('경기도 수원시', '4111000000')
    """

    value = str(value)

    match = re.search(r"\((\d{10})\)", value)
    code = match.group(1) if match else None

    name = re.sub(r"\s*\(\d{10}\)\s*", "", value)
    name = clean_spaces(name)
    name = apply_region_alias(name)

    return name, code


def is_population_service_region(name: str, code: str) -> bool:
    """
    주민등록인구 데이터에서 Darkmap 서비스 지역만 골라낸다.

    기본 원칙:
    - 현재 행정구역 체계는 주민등록인구 데이터를 기준으로 한다.
    - 서비스 단위는 시·군·자치구 수준이다.
    - 일반 시 산하 일반구는 제외하고 상위 시를 사용한다.
    - 특별시·광역시의 자치구는 유지한다.
    - 세종특별자치시는 하나의 지역으로 사용한다.
    - 제주시·서귀포시는 서비스 지역으로 유지한다.
    """

    if not code:
        return False

    if "출장소" in name:
        return False

    parts = name.split()

    # 시도 전체 합계행 제거.
    #
    # 예:
    # 서울특별시 (1100000000)
    # 경기도     (4100000000)
    if code[2:5] == "000":
        return False

    # 일반 시 산하 일반구 제거.
    #
    # 예:
    # 경기도 수원시 장안구
    # 충청북도 청주시 상당구
    #
    # 반면:
    # 서울특별시 종로구 -> 2단계이므로 유지
    if len(parts) >= 3:
        return False

    return True


# ============================================================
# 경찰청 범죄 통계
# ============================================================

def normalize_crime_region(column_name: str):
    """
    경찰청 범죄 CSV의 지역 컬럼을 Darkmap 표준 이름으로 변환한다.

    예:
        서울 종로구
        -> 서울특별시 종로구

        경기도 수원시
        -> 경기도 수원시

        제주 제주시
        -> 제주특별자치도 제주시

        세종시
        -> 세종특별자치시
    """

    name = clean_spaces(column_name)

    # 해외 발생 통계는 지도에서 제외
    if name.startswith("외국 "):
        return None

    if name == "세종시":
        return "세종특별자치시"

    parts = name.split(" ", 1)

    if len(parts) != 2:
        return None

    province, local = parts

    province = CRIME_PROVINCE_ALIASES.get(
        province,
        province,
    )

    result = apply_region_alias(
        f"{province} {local}"
    )

    if result in REGION_EXCLUSIONS:
        return None

    return result


# ============================================================
# 국민권익위원회 청렴도
# ============================================================

def normalize_integrity_region(name: str):
    """청렴도 기관명을 Darkmap 표준 이름으로 변환."""
    return apply_region_alias(
        clean_spaces(name)
    )


# ============================================================
# 센서스 Polygon
# ============================================================

def polygon_local_name(sigungu_name: str) -> str:
    """
    센서스 SHP에서 일반구를 상위 시로 병합하기 위한 이름 변환.

    예:
        수원시 장안구 -> 수원시
        수원시 영통구 -> 수원시
        청주시 상당구 -> 청주시

        종로구 -> 종로구
        태안군 -> 태안군
        제주시 -> 제주시
    """

    name = clean_spaces(sigungu_name)
    parts = name.split()

    if (
        len(parts) == 2
        and parts[0].endswith("시")
        and parts[1].endswith("구")
    ):
        return parts[0]

    return name


def normalize_polygon_region(
    sigungu_code: str,
    sigungu_name: str,
):
    """
    센서스 SHP의 시군구를 Darkmap 표준 이름으로 변환한다.
    """

    code = str(sigungu_code).strip()

    if len(code) < 2:
        raise ValueError(
            f"잘못된 시군구 코드: {code} ({sigungu_name})"
        )

    province_code = code[:2]

    province = PROVINCE_BY_CENSUS_CODE.get(
        province_code
    )

    if province is None:
        raise ValueError(
            f"알 수 없는 센서스 시도 코드: "
            f"{code} ({sigungu_name})"
        )

    local = polygon_local_name(sigungu_name)

    # 세종은 광역단체 자체가 서비스 지역
    if province == "세종특별자치시":
        return "세종특별자치시"

    return apply_region_alias(
        f"{province} {local}"
    )