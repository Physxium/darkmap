const state = {
    mode: "crime",

    crimeCategory: "core_total",
    crimeMetric: "per_100k",
    includeOther: false,

    integrityMetric: "overall",

    selectedRegion: null,

    searchQuery: "",
    searchIndex: -1
};


let map;
let geoLayer;

let regionData = {};
let metadata = null;

let koreaBounds = null;

const regionLayers = new Map();


const INTEGRITY_METRICS = {
    overall: "종합청렴도",
    perception: "청렴체감도",
    effort: "청렴노력도"
};


/*
    울릉군의 위치 때문에 전체 GeoJSON bounds를
    초기 화면으로 사용하지 않는다.

    본토 + 제주 중심의 별도 카메라.
*/

const INITIAL_MAP_CENTER = [
    35.75,
    127.75
];

const INITIAL_MAP_ZOOM = 6.65;


// ============================================================
// Load
// ============================================================

async function loadData() {

    const [
        regionResponse,
        geoResponse
    ] = await Promise.all([
        fetch("./data/regions.json"),
        fetch("./data/regions.geojson")
    ]);


    if (!regionResponse.ok) {
        throw new Error(
            `regions.json HTTP ${regionResponse.status}`
        );
    }


    if (!geoResponse.ok) {
        throw new Error(
            `regions.geojson HTTP ${geoResponse.status}`
        );
    }


    const data =
        await regionResponse.json();

    const geojson =
        await geoResponse.json();


    metadata =
        data.metadata;


    regionData =
        Object.fromEntries(
            data.regions.map(
                region => [
                    region.region_name,
                    region
                ]
            )
        );


    initMap(
        geojson
    );

    renderTabs();
    renderCrimeFilters();
    renderIntegrityFilters();
    renderControls();

    renderMetricToggle();
    renderOtherOption();

    renderOtherInfo();
    renderIntegrityInfo();

    initHoldInfoButtons();
    initSearch();

    renderSource();
}


// ============================================================
// Map
// ============================================================

function initMap(
    geojson
) {

    map = L.map(
        "map",
        {
            zoomControl: false,

            attributionControl: false,

            zoomSnap: 0.25,
            zoomDelta: 0.5,

            maxZoom: 11,

            maxBoundsViscosity: 1.0
        }
    );


    geoLayer =
        L.geoJSON(
            geojson,
            {
                style:
                    feature =>
                        getFeatureStyle(
                            feature
                        ),

                onEachFeature
            }
        ).addTo(
            map
        );


    koreaBounds =
        geoLayer.getBounds();


    if (
        !koreaBounds ||
        !koreaBounds.isValid()
    ) {
        throw new Error(
            "대한민국 GeoJSON 범위를 계산하지 못했습니다."
        );
    }


    map.setMaxBounds(
        koreaBounds.pad(
            0.08
        )
    );


    map.setView(
        INITIAL_MAP_CENTER,
        INITIAL_MAP_ZOOM,
        {
            animate: false
        }
    );


    map.setMinZoom(
        INITIAL_MAP_ZOOM
    );


    requestAnimationFrame(
        () => {

            map.invalidateSize();

            map.setView(
                INITIAL_MAP_CENTER,
                INITIAL_MAP_ZOOM,
                {
                    animate: false
                }
            );
        }
    );
}


// ============================================================
// Polygon Events
// ============================================================

function onEachFeature(
    feature,
    layer
) {

    const regionName =
        feature.properties.region_name;


    regionLayers.set(
        regionName,
        layer
    );


    layer.on({

        mouseover() {

            if (
                state.selectedRegion !==
                regionName
            ) {

                layer.setStyle({
                    weight: 2,
                    color: "#ffffff"
                });
            }


            layer.bindTooltip(
                regionName,
                {
                    sticky: true,
                    direction: "top"
                }
            ).openTooltip();
        },


        mouseout() {

            refreshSingleLayer(
                regionName
            );
        },


        click() {

            selectRegion(
                regionName,
                false
            );
        }
    });
}


// ============================================================
// Selection
// ============================================================

function selectRegion(
    regionName,
    moveMap = false
) {

    const previous =
        state.selectedRegion;


    state.selectedRegion =
        regionName;


    if (previous) {

        refreshSingleLayer(
            previous
        );
    }


    refreshSingleLayer(
        regionName
    );


    if (moveMap) {

        const layer =
            regionLayers.get(
                regionName
            );


        if (layer) {

            map.fitBounds(
                layer.getBounds(),
                {
                    padding: [
                        45,
                        45
                    ],

                    maxZoom: 9.5
                }
            );
        }
    }


    renderDetail();
}


function clearSelectedRegion() {

    const previous =
        state.selectedRegion;


    state.selectedRegion =
        null;


    if (previous) {

        refreshSingleLayer(
            previous
        );
    }


    const card =
        document.getElementById(
            "detailCard"
        );


    card.hidden =
        true;
}


function refreshSingleLayer(
    regionName
) {

    const layer =
        regionLayers.get(
            regionName
        );


    if (!layer) {
        return;
    }


    layer.setStyle(
        getFeatureStyle(
            layer.feature
        )
    );
}


// ============================================================
// Crime Data
// ============================================================

function getCrimeKey() {

    if (
        state.crimeCategory ===
        "core_total"
        &&
        state.includeOther
    ) {

        return "official_total";
    }


    return state.crimeCategory;
}


function getCrimeValue(
    region
) {

    if (
        !region ||
        !region.crime
    ) {
        return null;
    }


    const crime =
        region.crime[
        getCrimeKey()
        ];


    if (!crime) {
        return null;
    }


    return crime[
        state.crimeMetric
    ];
}


// ============================================================
// Integrity Data
// ============================================================

function getIntegrityValue(
    region
) {

    if (
        !region ||
        !region.integrity
    ) {
        return null;
    }


    const value =
        region.integrity[
        state.integrityMetric
        ];


    return Number.isFinite(
        value
    )
        ? value
        : null;
}


// ============================================================
// Quantile
// ============================================================

function quantile(
    sorted,
    q
) {

    if (!sorted.length) {
        return 0;
    }


    const index =
        (sorted.length - 1) * q;


    const lower =
        Math.floor(index);

    const upper =
        Math.ceil(index);


    if (
        lower === upper
    ) {
        return sorted[lower];
    }


    const weight =
        index - lower;


    return (
        sorted[lower] *
        (1 - weight)
        +
        sorted[upper] *
        weight
    );
}


function getCrimeValues() {

    return Object
        .values(regionData)

        .map(
            getCrimeValue
        )

        .filter(
            value =>
                Number.isFinite(
                    value
                )
        )

        .sort(
            (a, b) =>
                a - b
        );
}


function getCrimeBreaks() {

    const values =
        getCrimeValues();


    return [
        quantile(values, 0.2),
        quantile(values, 0.4),
        quantile(values, 0.6),
        quantile(values, 0.8)
    ];
}


// ============================================================
// Colors
// ============================================================

function getCrimeColor(
    value
) {

    if (
        value === null ||
        value === undefined
    ) {
        return "#2c2c2e";
    }


    const [
        q20,
        q40,
        q60,
        q80
    ] =
        getCrimeBreaks();


    if (value <= q20) {
        return "#31343a";
    }

    if (value <= q40) {
        return "#4b4141";
    }

    if (value <= q60) {
        return "#654646";
    }

    if (value <= q80) {
        return "#814949";
    }


    return "#a94f4f";
}


function getIntegrityColor(
    grade
) {

    if (
        grade === null
    ) {
        return "#2c2c2e";
    }


    switch (grade) {

        case 1:
            return "#355c4b";

        case 2:
            return "#4c6655";

        case 3:
            return "#696253";

        case 4:
            return "#76544d";

        case 5:
            return "#7f4545";

        default:
            return "#2c2c2e";
    }
}


// ============================================================
// Polygon Style
// ============================================================

function getFeatureStyle(
    feature
) {

    const regionName =
        feature.properties.region_name;


    const region =
        regionData[
        regionName
        ];


    let fillColor;


    if (
        state.mode ===
        "crime"
    ) {

        fillColor =
            getCrimeColor(
                getCrimeValue(
                    region
                )
            );

    } else {

        fillColor =
            getIntegrityColor(
                getIntegrityValue(
                    region
                )
            );
    }


    const selected =
        state.selectedRegion ===
        regionName;


    return {
        fillColor,

        fillOpacity:
            selected
                ? 0.96
                : 0.80,

        color:
            selected
                ? "#ffffff"
                : "rgba(255,255,255,0.24)",

        weight:
            selected
                ? 2.4
                : 0.8
    };
}


function refreshMapStyle() {

    if (!geoLayer) {
        return;
    }


    geoLayer.setStyle(
        feature =>
            getFeatureStyle(
                feature
            )
    );


    renderDetail();
}


// ============================================================
// Main Tabs
// ============================================================

function renderTabs() {

    document
        .querySelectorAll(
            ".tab-btn"
        )
        .forEach(
            button => {

                button.classList.toggle(
                    "active",
                    button.dataset.mode ===
                    state.mode
                );
            }
        );
}


document
    .querySelectorAll(
        ".tab-btn"
    )
    .forEach(
        button => {

            button.addEventListener(
                "click",
                () => {

                    state.mode =
                        button.dataset.mode;


                    hideAllPressInfo();

                    renderTabs();
                    renderControls();

                    refreshMapStyle();
                }
            );
        }
    );


// ============================================================
// Controls
// ============================================================

function renderControls() {

    const crimeControls =
        document.getElementById(
            "crimeControls"
        );


    const integrityControls =
        document.getElementById(
            "integrityControls"
        );


    crimeControls.hidden =
        state.mode !==
        "crime";


    integrityControls.hidden =
        state.mode !==
        "integrity";
}


// ============================================================
// Crime Filters
// ============================================================

function renderCrimeFilters() {

    const container =
        document.getElementById(
            "crimeFilters"
        );


    const categories =
        metadata.crime_categories;


    const visibleKeys = [
        "core_total",
        "violent",
        "sexual_violence",
        "theft",
        "violence_threat",
        "fraud_economic",
        "public_election",
        "drugs"
    ];


    container.innerHTML =
        visibleKeys
            .map(
                key => {

                    const category =
                        categories[
                        key
                        ];


                    return `
                        <button
                            type="button"
                            class="
                                filter-btn
                                ${state.crimeCategory === key
                            ? "active"
                            : ""
                        }
                            "
                            data-category="${key}"
                        >
                            ${category.label}
                        </button>
                    `;
                }
            )
            .join("");


    container
        .querySelectorAll(
            ".filter-btn"
        )
        .forEach(
            button => {

                button.addEventListener(
                    "click",
                    () => {

                        state.crimeCategory =
                            button.dataset.category;


                        if (
                            state.crimeCategory !==
                            "core_total"
                        ) {

                            state.includeOther =
                                false;
                        }


                        hideAllPressInfo();

                        renderCrimeFilters();

                        renderOtherOption();

                        refreshMapStyle();
                    }
                );
            }
        );
}


// ============================================================
// Metric
// ============================================================

function renderMetricToggle() {

    document
        .querySelectorAll(
            ".metric-btn"
        )
        .forEach(
            button => {

                button.classList.toggle(
                    "active",
                    button.dataset.metric ===
                    state.crimeMetric
                );
            }
        );
}


document
    .querySelectorAll(
        ".metric-btn"
    )
    .forEach(
        button => {

            button.addEventListener(
                "click",
                () => {

                    state.crimeMetric =
                        button.dataset.metric;


                    renderMetricToggle();

                    refreshMapStyle();
                }
            );
        }
    );


// ============================================================
// Other Crime
// ============================================================

function renderOtherOption() {

    const option =
        document.getElementById(
            "otherOption"
        );


    const checkbox =
        document.getElementById(
            "includeOther"
        );


    const visible =
        state.crimeCategory ===
        "core_total";


    option.hidden =
        !visible;


    checkbox.checked =
        state.includeOther;


    if (!visible) {

        document
            .getElementById(
                "otherInfo"
            )
            .hidden = true;
    }
}


document
    .getElementById(
        "includeOther"
    )
    .addEventListener(
        "change",
        event => {

            state.includeOther =
                event.target.checked;


            refreshMapStyle();
        }
    );


function renderOtherInfo() {

    const info =
        document.getElementById(
            "otherInfo"
        );


    const items =
        metadata
            .crime_categories
            .other
            .items;


    info.innerHTML = `
        <strong>기타 범죄</strong><br>
        기본 범죄 유형에 포함하지 않은 항목입니다.
        <br>
        ${items.join(" · ")}
    `;
}


// ============================================================
// Integrity Filters
// ============================================================

function renderIntegrityFilters() {

    const container =
        document.getElementById(
            "integrityFilters"
        );


    container.innerHTML =
        Object.entries(
            INTEGRITY_METRICS
        )

            .map(
                ([key, label]) => `

                    <button
                        type="button"
                        class="
                            filter-btn
                            ${state.integrityMetric === key
                        ? "active"
                        : ""
                    }
                        "
                        data-integrity="${key}"
                    >
                        ${label}
                    </button>

                `
            )

            .join("");


    container
        .querySelectorAll(
            ".filter-btn"
        )
        .forEach(
            button => {

                button.addEventListener(
                    "click",
                    () => {

                        state.integrityMetric =
                            button.dataset.integrity;


                        renderIntegrityFilters();

                        refreshMapStyle();
                    }
                );
            }
        );
}


// ============================================================
// Integrity Information
// ============================================================

function renderIntegrityInfo() {

    const info =
        document.getElementById(
            "integrityInfo"
        );


    info.innerHTML = `
        <strong>종합청렴도</strong><br>
        청렴체감도와 청렴노력도를 종합하고,
        부패실태를 감점 반영한 평가
        <br><br>

        <strong>청렴체감도</strong><br>
        기관 업무를 경험한 국민과 내부 구성원의
        설문을 중심으로 측정한 청렴 수준
        <br><br>

        <strong>청렴노력도</strong><br>
        기관의 반부패 추진 실적과
        청렴 개선 노력을 평가한 결과
        <br><br>

        1등급이 가장 높고 5등급이 가장 낮습니다.
    `;
}


// ============================================================
// Press-and-hold Info
// ============================================================

function initHoldInfoButtons() {

    setupHoldInfo(
        "otherInfoBtn",
        "otherInfo"
    );


    setupHoldInfo(
        "integrityInfoBtn",
        "integrityInfo"
    );
}


function setupHoldInfo(
    buttonId,
    panelId
) {

    const button =
        document.getElementById(
            buttonId
        );


    const panel =
        document.getElementById(
            panelId
        );


    if (
        !button ||
        !panel
    ) {
        return;
    }


    function showInfo(
        event
    ) {

        if (event) {
            event.preventDefault();
        }


        hideAllPressInfo(
            panel
        );


        panel.hidden =
            false;


        button.classList.add(
            "is-pressed"
        );
    }


    function hideInfo(
        event
    ) {

        if (event) {
            event.preventDefault();
        }


        panel.hidden =
            true;


        button.classList.remove(
            "is-pressed"
        );
    }


    button.addEventListener(
        "pointerdown",
        showInfo
    );


    button.addEventListener(
        "pointerup",
        hideInfo
    );


    button.addEventListener(
        "pointercancel",
        hideInfo
    );


    button.addEventListener(
        "pointerleave",
        hideInfo
    );


    button.addEventListener(
        "contextmenu",
        event =>
            event.preventDefault()
    );


    button.addEventListener(
        "keydown",
        event => {

            if (
                event.key === " " ||
                event.key === "Enter"
            ) {

                showInfo(
                    event
                );
            }
        }
    );


    button.addEventListener(
        "keyup",
        event => {

            if (
                event.key === " " ||
                event.key === "Enter"
            ) {

                hideInfo(
                    event
                );
            }
        }
    );


    button.addEventListener(
        "blur",
        () => {

            panel.hidden =
                true;


            button.classList.remove(
                "is-pressed"
            );
        }
    );


    /*
        pointerdown 이후 발생하는 click이
        별도의 토글 동작을 하지 않도록 한다.
    */

    button.addEventListener(
        "click",
        event => {

            event.preventDefault();
        }
    );
}


function hideAllPressInfo(
    exceptPanel = null
) {

    document
        .querySelectorAll(
            ".press-info"
        )
        .forEach(
            panel => {

                if (
                    panel !==
                    exceptPanel
                ) {

                    panel.hidden =
                        true;
                }
            }
        );


    document
        .querySelectorAll(
            ".info-btn"
        )
        .forEach(
            button => {

                button.classList.remove(
                    "is-pressed"
                );
            }
        );
}


// ============================================================
// Search
// ============================================================

function initSearch() {

    const input =
        document.getElementById(
            "regionSearch"
        );


    const results =
        document.getElementById(
            "searchResults"
        );


    input.addEventListener(
        "input",
        () => {

            state.searchQuery =
                input.value.trim();


            state.searchIndex =
                -1;


            renderSearchResults();
        }
    );


    input.addEventListener(
        "focus",
        () => {

            if (
                state.searchQuery
            ) {

                renderSearchResults();
            }
        }
    );


    input.addEventListener(
        "keydown",
        event => {

            const matches =
                getSearchMatches();


            if (
                event.key ===
                "ArrowDown"
            ) {

                event.preventDefault();


                if (!matches.length) {
                    return;
                }


                state.searchIndex =
                    Math.min(
                        state.searchIndex + 1,
                        matches.length - 1
                    );


                renderSearchResults();
            }


            if (
                event.key ===
                "ArrowUp"
            ) {

                event.preventDefault();


                if (!matches.length) {
                    return;
                }


                state.searchIndex =
                    Math.max(
                        state.searchIndex - 1,
                        0
                    );


                renderSearchResults();
            }


            if (
                event.key ===
                "Enter"
                &&
                matches.length
            ) {

                event.preventDefault();


                const index =
                    state.searchIndex >= 0
                        ? state.searchIndex
                        : 0;


                chooseSearchResult(
                    matches[index]
                );
            }


            if (
                event.key ===
                "Escape"
            ) {

                results.hidden =
                    true;


                input.blur();
            }
        }
    );


    document.addEventListener(
        "click",
        event => {

            if (
                !event.target.closest(
                    ".search-wrap"
                )
            ) {

                results.hidden =
                    true;
            }
        }
    );
}


function normalizeSearchText(
    value
) {

    return value
        .replace(
            /\s+/g,
            ""
        )
        .toLowerCase();
}


function getSearchMatches() {

    const query =
        normalizeSearchText(
            state.searchQuery
        );


    if (!query) {
        return [];
    }


    return Object
        .keys(regionData)

        .filter(
            regionName => {

                const normalized =
                    normalizeSearchText(
                        regionName
                    );


                return normalized.includes(
                    query
                );
            }
        )

        .slice(
            0,
            8
        );
}


function renderSearchResults() {

    const container =
        document.getElementById(
            "searchResults"
        );


    const matches =
        getSearchMatches();


    if (
        !state.searchQuery
    ) {

        container.hidden =
            true;


        return;
    }


    if (!matches.length) {

        container.innerHTML = `
            <div class="search-empty">
                검색 결과가 없습니다.
            </div>
        `;


        container.hidden =
            false;


        return;
    }


    container.innerHTML =
        matches
            .map(
                (
                    regionName,
                    index
                ) => `

                    <button
                        type="button"
                        class="
                            search-result
                            ${index ===
                        state.searchIndex
                        ? "active"
                        : ""
                    }
                        "
                        data-region="${regionName}"
                    >
                        ${regionName}
                    </button>

                `
            )
            .join("");


    container.hidden =
        false;


    container
        .querySelectorAll(
            ".search-result"
        )
        .forEach(
            button => {

                button.addEventListener(
                    "click",
                    () => {

                        chooseSearchResult(
                            button.dataset.region
                        );
                    }
                );
            }
        );
}


function chooseSearchResult(
    regionName
) {

    const input =
        document.getElementById(
            "regionSearch"
        );


    const results =
        document.getElementById(
            "searchResults"
        );


    input.value =
        regionName;


    state.searchQuery =
        regionName;


    state.searchIndex =
        -1;


    results.hidden =
        true;


    selectRegion(
        regionName,
        true
    );
}


// ============================================================
// Detail
// ============================================================

function renderDetail() {

    const card =
        document.getElementById(
            "detailCard"
        );


    if (
        !state.selectedRegion
    ) {

        card.hidden =
            true;


        return;
    }


    const region =
        regionData[
        state.selectedRegion
        ];


    if (!region) {

        card.hidden =
            true;


        return;
    }


    card.hidden =
        false;


    if (
        state.mode ===
        "crime"
    ) {

        renderCrimeDetail(
            card,
            region
        );

    } else {

        renderIntegrityDetail(
            card,
            region
        );
    }
}


function detailCloseButton() {

    return `
        <button
            type="button"
            class="detail-close"
            id="detailCloseBtn"
            aria-label="선택 지역 닫기"
            title="닫기"
        >
            ×
        </button>
    `;
}


function bindDetailCloseButton() {

    const button =
        document.getElementById(
            "detailCloseBtn"
        );


    if (!button) {
        return;
    }


    button.addEventListener(
        "click",
        event => {

            event.preventDefault();
            event.stopPropagation();


            clearSelectedRegion();
        }
    );
}


// ============================================================
// Crime Detail
// ============================================================

function renderCrimeDetail(
    card,
    region
) {

    const crimeKey =
        getCrimeKey();


    const crime =
        region.crime[
        crimeKey
        ];


    if (!crime) {

        card.innerHTML = `

            ${detailCloseButton()}

            <h2>
                ${region.region_name}
            </h2>

            <div class="detail-category">
                범죄 자료 없음
            </div>

        `;


        bindDetailCloseButton();


        return;
    }


    const category =
        metadata
            .crime_categories[
        state.crimeCategory
        ];


    const otherLabel =
        state.crimeCategory ===
            "core_total"
            &&
            state.includeOther

            ? " · 기타 범죄 포함"

            : "";


    card.innerHTML = `

        ${detailCloseButton()}


        <h2>
            ${region.region_name}
        </h2>


        <div class="detail-category">
            ${category.label}${otherLabel}
        </div>


        <div class="detail-stats">

            <div class="detail-stat">

                <div class="detail-stat-label">
                    발생건수
                </div>

                <div class="detail-stat-value">
                    ${crime.count.toLocaleString()}건
                </div>

            </div>


            <div class="detail-stat">

                <div class="detail-stat-label">
                    인구 10만 명당
                </div>

                <div class="detail-stat-value">
                    ${crime.per_100k.toLocaleString()}건
                </div>

            </div>


            <div class="detail-stat">

                <div class="detail-stat-label">
                    인구
                </div>

                <div class="detail-stat-value">
                    ${region.population.toLocaleString()}명
                </div>

            </div>

        </div>


        <div class="detail-items">
            포함 항목:
            ${category.items.join(" · ")}
        </div>

    `;


    bindDetailCloseButton();
}


// ============================================================
// Integrity Detail
// ============================================================

function formatIntegrityGrade(
    value
) {

    return Number.isFinite(
        value
    )
        ? `${value}등급`
        : "자료 없음";
}


function renderIntegrityDetail(
    card,
    region
) {

    const integrity =
        region.integrity;


    if (!integrity) {

        card.innerHTML = `

            ${detailCloseButton()}

            <h2>
                ${region.region_name}
            </h2>

            <div class="detail-category">
                청렴도 평가 자료 없음
            </div>

        `;


        bindDetailCloseButton();


        return;
    }


    const fallbackNotice =
        integrity.level ===
            "province"
            &&
            integrity.region !==
            region.region_name

            ? `
                <div class="detail-items">
                    ※ ${integrity.region}
                    평가 결과를 표시합니다.
                </div>
            `

            : "";


    card.innerHTML = `

        ${detailCloseButton()}


        <h2>
            ${region.region_name}
        </h2>


        <div class="detail-category">
            청렴도 평가
        </div>


        <div class="detail-stats">

            <div class="detail-stat">

                <div class="detail-stat-label">
                    종합청렴도
                </div>

                <div class="detail-stat-value">
                    ${formatIntegrityGrade(
        integrity.overall
    )}
                </div>

            </div>


            <div class="detail-stat">

                <div class="detail-stat-label">
                    청렴체감도
                </div>

                <div class="detail-stat-value">
                    ${formatIntegrityGrade(
        integrity.perception
    )}
                </div>

            </div>


            <div class="detail-stat">

                <div class="detail-stat-label">
                    청렴노력도
                </div>

                <div class="detail-stat-value">
                    ${formatIntegrityGrade(
        integrity.effort
    )}
                </div>

            </div>

        </div>


        ${fallbackNotice}

    `;


    bindDetailCloseButton();
}


// ============================================================
// Sources
// ============================================================

function renderSource() {

    const source =
        metadata.sources;


    const el =
        document.getElementById(
            "dataSource"
        );


    el.innerHTML = `
        범죄:
        ${source.crime.name}
        (${source.crime.date})
        <br>

        인구:
        ${source.population.name}
        (${source.population.date})
        <br>

        청렴도:
        ${source.integrity.name}
        (${source.integrity.date})
    `;
}


// ============================================================
// Start
// ============================================================

loadData()
    .catch(
        error => {

            console.error(
                error
            );


            const card =
                document.getElementById(
                    "detailCard"
                );


            card.hidden =
                false;


            card.innerHTML = `
                <div class="detail-category">
                    데이터를 불러오지 못했습니다.
                </div>
            `;
        }
    );