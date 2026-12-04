from __future__ import annotations

import io
import math
import re
from datetime import date

import pandas as pd


ORIGIN_COLUMNS = (
    "Code_Herkomst",
    "origin_id",
    "origin",
    "from",
    "from_id",
    "origin_name",
    "movement_from",
    "source_node",
)
DESTINATION_COLUMNS = (
    "Code_Bestemming",
    "destination_id",
    "destination",
    "to",
    "to_id",
    "destination_name",
    "movement_to",
    "target",
    "target_node",
)
COUNT_COLUMNS = (
    "result_value",
    "count",
    "traffic_count",
    "vehicle_count",
    "vehicles",
    "traffic",
    "volume",
    "amount",
    "total",
    "value",
    "Fiets",
    "Licht",
    "Medium",
    "Zwaar",
    "Voetganger",
    "Trams",
)
COUNT_COLUMN_EXCLUSIONS = (
    "code",
    "location",
    "locatie",
    "meetpunt",
    "device",
    "station",
    "site",
    "coordinate",
    "coordinaten",
    "latitude",
    "longitude",
    "openlr",
    "weather",
    "weer",
    "temperature",
    "temperatuur",
    "rain",
    "precipitation",
    "wind",
    "humidity",
    "qc",
    "quality",
    "kwaliteit",
    "validity",
    "validiteit",
    "date",
    "datum",
    "time",
    "tijd",
    "timestamp",
    "datetime",
    "phenomenon",
    "start",
    "end",
    "speed",
    "snelheid",
    "velocity",
    "v85",
    "direction",
    "richting",
    "id",
    "status",
    "unit",
    "eenheid",
)
VEHICLE_CLASS_ALIASES = {
    "fiets": ("fiets", "fietsen", "bicycle", "bicycles", "bike", "bikes"),
    "motorfiets": (
        "motorfiets",
        "motorfietsen",
        "motorcycle",
        "motorcycles",
        "motorbike",
        "motorbikes",
    ),
    "step": ("step", "steps", "e_step", "elektrische_step"),
    "voetganger": ("voetganger", "voetgangers", "pedestrian", "pedestrians"),
    "auto": ("auto", "autos", "personenwagen", "personenwagens", "car", "cars"),
    "bestelwagen": ("bestelwagen", "bestelwagens", "van", "vans"),
    "lichte_vracht": (
        "lichte_vracht",
        "light_truck",
        "light_trucks",
        "light_goods_vehicle",
    ),
    "zware_vracht": (
        "zware_vracht",
        "heavy_truck",
        "heavy_trucks",
        "heavy_goods_vehicle",
    ),
    "bus": ("bus", "bussen", "busse", "buses"),
    "tram": ("tram", "trams"),
}
DERIVED_COUNT_COMPONENTS = {
    "tweewieler": {"fiets": 1.0, "motorfiets": 1.0, "step": 1.0},
    "zachte_weggebruiker": {
        "fiets": 1.0,
        "step": 1.0,
        "voetganger": 1.0,
    },
    "lichte_voertuigen": {
        "motorfiets": 1.0,
        "auto": 1.0,
        "bestelwagen": 1.0,
    },
    "vracht": {"lichte_vracht": 1.0, "zware_vracht": 1.0},
    "zware_voertuigen": {"vracht": 1.0, "bus": 1.0, "tram": 1.0},
    "PAE25": {"lichte_voertuigen": 1.0, "zware_voertuigen": 2.5},
}
DERIVED_COUNT_COLUMNS = tuple(DERIVED_COUNT_COMPONENTS)
DATETIME_COLUMNS = (
    "phenomenon_time_start",
    "timestamp",
    "datetime",
    "date_time",
    "measurement_datetime",
    "start_datetime",
    "TIME_MEASURED",
    "time_start",
)
DATE_COLUMNS = (
    "Datum",
    "date",
    "measurement_date",
    "observation_date",
    "phenomenon_date",
)
TIME_COLUMNS = (
    "Starttijd",
    "start_time",
    "measurement_time",
    "time",
)
WEEKDAYS = ("Maandag", "Dinsdag", "Woensdag", "Donderdag", "Vrijdag", "Zaterdag", "Zondag")
DAY_FILTERS = ("Alle dagen", "Werkdagen", "Weekend", "Specifieke weekdagen")
LINE_MOVEMENT_MODES = ("Per beweging", "Totaal van bewegingen")
LINE_DAY_MODES = ("Per dag", "Gemiddelde van dagen", "Mediaan van dagen")
LOCATION_COLUMNS = (
    "Meetlocatie",
    "feature_of_interest_id",
    "deviceId",
    "device_id",
    "location_id",
    "location",
)
BICYCLE_USAGE_COLUMNS = ("Fiets", "Fietsen", "Bicycle", "Bike")
AUTO_USAGE_COLUMNS = ("Auto", "Autos", "Personenwagen", "Personenwagens", "Car")
ORIGIN_COORDINATE_COLUMNS = (
    "Coordinaten_Herkomst",
    "origin_coordinates",
    "origin_coordinate",
    "coordinates_origin",
)
DESTINATION_COORDINATE_COLUMNS = (
    "Coordinaten_Bestemming",
    "destination_coordinates",
    "destination_coordinate",
    "coordinates_destination",
)


def _normalized_column_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def detect_column(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    """Return a matching column name, prioritizing the supplied alias order."""
    by_normalized_name = {_normalized_column_name(column): column for column in columns}
    for candidate in candidates:
        match = by_normalized_name.get(_normalized_column_name(candidate))
        if match is not None:
            return match
    return None


def add_derived_count_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Add vehicle-class totals only when every required input is available."""
    result = frame.copy()
    normalized_columns = {
        _normalized_column_name(str(column)): str(column)
        for column in result.columns
    }
    class_columns: dict[str, str] = {}
    for vehicle_class, aliases in VEHICLE_CLASS_ALIASES.items():
        for alias in aliases:
            source_column = normalized_columns.get(_normalized_column_name(alias))
            if (
                source_column is not None
                and pd.to_numeric(
                    result[source_column], errors="coerce"
                ).notna().any()
            ):
                class_columns[vehicle_class] = source_column
                break

    for target, components in DERIVED_COUNT_COMPONENTS.items():
        source_columns = [
            (class_columns.get(source), weight)
            for source, weight in components.items()
        ]
        if any(source_column is None for source_column, _ in source_columns):
            continue
        result[target] = pd.concat(
            [
                pd.to_numeric(result[source_column], errors="coerce") * weight
                for source_column, weight in source_columns
                if source_column is not None
            ],
            axis=1,
        ).sum(axis=1, min_count=len(source_columns))
        class_columns[target] = target
    return result


def count_column_options(frame: pd.DataFrame) -> list[str]:
    """Return numeric count fields, excluding identifiers, metadata, and speeds."""
    eligible = []
    for column in frame.columns:
        normalized = _normalized_column_name(str(column))
        if normalized.endswith("id") or any(
            excluded in normalized
            for excluded in COUNT_COLUMN_EXCLUSIONS
            if excluded != "id"
        ):
            continue
        if pd.to_numeric(frame[column], errors="coerce").notna().any():
            eligible.append(str(column))
    preferred = [
        candidate
        for alias in COUNT_COLUMNS
        if (candidate := detect_column(eligible, (alias,))) is not None
    ]
    return list(dict.fromkeys([*preferred, *eligible]))


def default_count_composition(
    frame: pd.DataFrame,
    value_column: str,
) -> pd.DataFrame:
    """Build editable source-column weights for the selected count field."""
    source_columns = [
        column
        for column in count_column_options(frame)
        if column not in DERIVED_COUNT_COLUMNS
    ]
    default_weights: dict[str, float] = {}

    def add_component(vehicle_class: str, weight: float) -> None:
        nested_components = DERIVED_COUNT_COMPONENTS.get(vehicle_class)
        if nested_components is not None:
            for source_class, source_weight in nested_components.items():
                add_component(source_class, weight * source_weight)
            return

        source_column = detect_column(
            source_columns,
            VEHICLE_CLASS_ALIASES.get(vehicle_class, ()),
        )
        if source_column is not None:
            default_weights[source_column] = (
                default_weights.get(source_column, 0.0) + weight
            )

    if value_column in DERIVED_COUNT_COMPONENTS:
        add_component(value_column, 1.0)
    elif value_column in source_columns:
        default_weights[value_column] = 1.0

    return pd.DataFrame(
        {
            "Weggebruiker": source_columns,
            "Inbegrepen": [column in default_weights for column in source_columns],
            "Weging": [default_weights.get(column, 1.0) for column in source_columns],
        }
    )


def weighted_count_values(
    frame: pd.DataFrame,
    composition: pd.DataFrame,
) -> pd.Series:
    """Combine the included source count columns using their configured weights."""
    included = composition.loc[composition["Inbegrepen"].fillna(False).astype(bool)]
    if included.empty:
        raise ValueError("Selecteer minstens één waardenkolom om mee te tellen.")

    weighted_columns = []
    for column, raw_weight in included[["Weggebruiker", "Weging"]].itertuples(
        index=False,
        name=None,
    ):
        source_column = str(column)
        weight_value = pd.to_numeric(
            pd.Series([raw_weight]),
            errors="coerce",
        ).iloc[0]
        if (
            source_column not in frame.columns
            or pd.isna(weight_value)
            or not math.isfinite(float(weight_value))
            or weight_value < 0
        ):
            raise ValueError("Controleer de gekozen waardenkolommen en wegingen.")
        if weight_value == 0:
            weighted_columns.append(pd.Series(0.0, index=frame.index))
            continue
        weighted_columns.append(
            pd.to_numeric(frame[source_column], errors="coerce")
            * float(weight_value)
        )

    return pd.concat(weighted_columns, axis=1).sum(
        axis=1,
        min_count=len(weighted_columns),
    )


def count_composition_has_custom_inclusions(
    composition: pd.DataFrame,
    default_composition: pd.DataFrame,
) -> bool:
    """Return whether included fields differ from the selected value's defaults."""

    def included_columns(frame: pd.DataFrame) -> set[str]:
        included = frame["Inbegrepen"].fillna(False).astype(bool)
        return set(frame.loc[included, "Weggebruiker"].astype(str))

    return included_columns(composition) != included_columns(default_composition)


def included_count_composition_summary(composition: pd.DataFrame) -> str:
    """Describe included source fields with their configured weights."""
    included = []
    for column, raw_weight in composition.loc[
        composition["Inbegrepen"].fillna(False).astype(bool),
        ["Weggebruiker", "Weging"],
    ].itertuples(index=False, name=None):
        weight = pd.to_numeric(pd.Series([raw_weight]), errors="coerce").iloc[0]
        weight_label = (
            f"{float(weight):g}".replace(".", ",")
            if pd.notna(weight)
            else "ongeldig"
        )
        included.append(f"{column} × {weight_label}")
    return ", ".join(included) or "geen"


def excluded_count_composition_summary(composition: pd.DataFrame) -> str:
    """Describe source fields that are excluded from the configured composition."""
    excluded = composition.loc[
        ~composition["Inbegrepen"].fillna(False).astype(bool),
        "Weggebruiker",
    ].astype(str)
    return f"Niet inbegrepen: {', '.join(excluded) or 'geen'}"


def movement_usage_columns(columns: list[str]) -> tuple[str | None, str | None]:
    """Find bicycle and car counts, using Licht as the fallback car category."""
    bicycle_column = detect_column(columns, BICYCLE_USAGE_COLUMNS)
    auto_column = detect_column(columns, AUTO_USAGE_COLUMNS)
    if auto_column is None:
        auto_column = detect_column(columns, ("Licht",))
    return bicycle_column, auto_column


def movement_usage_pairs(
    frame: pd.DataFrame,
    *,
    origin_column: str,
    destination_column: str,
    count_column: str,
) -> set[tuple[str, str]]:
    """Return movements with a positive count for a given road-user class."""
    origins = frame[origin_column].astype("string").str.strip()
    destinations = frame[destination_column].astype("string").str.strip()
    counts = pd.to_numeric(frame[count_column], errors="coerce")
    valid = (
        origins.notna()
        & origins.ne("")
        & destinations.notna()
        & destinations.ne("")
        & counts.gt(0)
    )
    return set(zip(origins.loc[valid], destinations.loc[valid]))


def filter_movement_totals_by_usage(
    totals: pd.DataFrame,
    *usage_pairs: set[tuple[str, str]],
) -> pd.DataFrame:
    """Keep movements present in every selected road-user class."""
    if not usage_pairs:
        return totals

    included_pairs = usage_pairs[0].copy()
    for pairs in usage_pairs[1:]:
        included_pairs.intersection_update(pairs)
    movement_index = pd.MultiIndex.from_frame(
        totals[["origin", "destination"]]
    )
    return totals.loc[movement_index.isin(included_pairs)].copy()


def graph_filter_summary(
    *,
    meet_location: str,
    date_range: tuple[date, date] | None,
    day_filter: str,
    selected_weekdays: tuple[int, ...],
    hour_range: tuple[int, int] | None,
    usage_filters: tuple[str, ...] = (),
) -> str:
    """Format the selected location, time, and road-user filters for chart titles."""
    if date_range is None:
        dates = "niet beschikbaar"
    else:
        start_date, end_date = date_range
        dates = start_date.strftime("%d-%m-%Y")
        if end_date != start_date:
            dates += f" t/m {end_date.strftime('%d-%m-%Y')}"

    if day_filter == "Specifieke weekdagen":
        selected_days = [
            WEEKDAYS[index]
            for index in selected_weekdays
            if 0 <= index < len(WEEKDAYS)
        ]
        days = ", ".join(selected_days) if selected_days else "geen geselecteerd"
    else:
        days = day_filter

    hours = (
        f"{hour_range[0]:02d}:00–{hour_range[1]:02d}:00"
        if hour_range is not None
        else "niet beschikbaar"
    )
    road_users = " + ".join(usage_filters) if usage_filters else "alle"
    return (
        f"Meetlocatie: {meet_location} · Datums: {dates} · Dagen: {days} · "
        f"Uurbereik: {hours} · Bewegingen op: {road_users}"
    )


def movement_selection_options(
    frame: pd.DataFrame,
    *,
    origin_column: str,
    destination_column: str,
    count_column: str,
) -> tuple[list[str], list[str]]:
    """Return all movement labels and the labels with positive filtered counts."""
    origins = frame[origin_column].astype("string").str.strip()
    destinations = frame[destination_column].astype("string").str.strip()
    counts = pd.to_numeric(frame[count_column], errors="coerce")
    valid = (
        origins.notna()
        & origins.ne("")
        & destinations.notna()
        & destinations.ne("")
        & counts.notna()
        & counts.ge(0)
    )
    movements = pd.DataFrame(
        {
            "origin": origins.loc[valid],
            "destination": destinations.loc[valid],
            "count": counts.loc[valid],
        }
    )
    totals = movements.groupby(["origin", "destination"], sort=True)["count"].sum()
    options = [
        f"{origin} → {destination}"
        for origin, destination in totals.index
    ]
    selected = [
        f"{origin} → {destination}"
        for (origin, destination), total in totals.items()
        if total > 0
    ]
    return options, selected


def _parse_datetime_values(values: pd.Series) -> pd.Series:
    """Parse ISO dates as year-first and other dates in the Dutch day-first order."""
    raw_values = values.astype("string").str.strip()
    year_first = raw_values.str.match(r"^\d{4}-\d{1,2}-\d{1,2}", na=False)
    parsed_year_first = pd.to_datetime(
        raw_values.where(year_first),
        errors="coerce",
        format="mixed",
    )
    parsed_day_first = pd.to_datetime(
        raw_values.where(~year_first),
        errors="coerce",
        dayfirst=True,
        format="mixed",
    )
    return parsed_year_first.combine_first(parsed_day_first)


def read_count_csv(content: bytes) -> pd.DataFrame:
    """Read comma-, semicolon-, or tab-separated UTF-8/Windows CSV bytes."""
    if not content:
        raise ValueError("The CSV file is empty.")
    try:
        return pd.read_csv(
            io.BytesIO(content),
            sep=None,
            engine="python",
            encoding="utf-8-sig",
        )
    except UnicodeDecodeError:
        try:
            return pd.read_csv(
                io.BytesIO(content),
                sep=None,
                engine="python",
                encoding="cp1252",
            )
        except pd.errors.EmptyDataError as error:
            raise ValueError("The CSV file has no header or data rows.") from error
    except pd.errors.EmptyDataError as error:
        raise ValueError("The CSV file has no header or data rows.") from error


def observation_timestamps(frame: pd.DataFrame) -> tuple[pd.Series, str | None, bool]:
    """Detect and parse a timestamp column or a date/time column pair."""
    columns = [str(column) for column in frame.columns]
    timestamp_column = detect_column(columns, DATETIME_COLUMNS)
    if timestamp_column:
        raw_values = frame[timestamp_column].astype("string")
        parsed = _parse_datetime_values(raw_values)
        has_hour = raw_values.str.contains(
            r"(?:T|\s)\d{1,2}:\d{2}", regex=True, na=False
        ).any()
        return parsed, timestamp_column, bool(has_hour)

    date_column = detect_column(columns, DATE_COLUMNS)
    if not date_column:
        return (
            pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns]"),
            None,
            False,
        )

    date_values = frame[date_column].astype("string")
    time_column = detect_column(columns, TIME_COLUMNS)
    if time_column:
        raw_values = date_values.str.strip() + " " + frame[
            time_column
        ].astype("string").str.strip()
        parsed = _parse_datetime_values(raw_values)
        return parsed, f"{date_column} + {time_column}", True

    parsed = _parse_datetime_values(date_values)
    has_hour = date_values.str.contains(
        r"(?:T|\s)\d{1,2}:\d{2}", regex=True, na=False
    ).any()
    return parsed, date_column, bool(has_hour)


def filter_time_rows(
    frame: pd.DataFrame,
    timestamps: pd.Series,
    *,
    date_range: tuple[date, date] | None,
    hour_range: tuple[int, int] | None,
    day_filter: str,
    weekdays: tuple[int, ...] = (),
) -> tuple[pd.DataFrame, pd.Series, int]:
    """Apply date, hour, and weekday filters to rows with parsed timestamps."""
    row_times = timestamps.reindex(frame.index)
    matches = row_times.notna()
    if date_range is not None:
        start_date, end_date = date_range
        row_dates = row_times.dt.date
        matches &= row_dates.ge(start_date) & row_dates.le(end_date)
    if hour_range is not None:
        start_hour, end_hour = hour_range
        hours = row_times.dt.hour
        matches &= hours.ge(start_hour) & hours.le(end_hour)
    if day_filter == "Werkdagen":
        matches &= row_times.dt.dayofweek.lt(5)
    elif day_filter == "Weekend":
        matches &= row_times.dt.dayofweek.ge(5)
    elif day_filter == "Specifieke weekdagen":
        matches &= row_times.dt.dayofweek.isin(weekdays)

    return frame.loc[matches].copy(), row_times.loc[matches], int((~matches).sum())


def movement_totals(
    frame: pd.DataFrame,
    *,
    origin_column: str,
    destination_column: str,
    count_column: str,
    timestamps: pd.Series | None = None,
    aggregation: str = "total",
) -> tuple[pd.DataFrame, int]:
    """Aggregate counts by movement and return invalid or excluded row count."""
    origins = frame[origin_column].astype("string").str.strip()
    destinations = frame[destination_column].astype("string").str.strip()
    counts = pd.to_numeric(frame[count_column], errors="coerce")
    valid = (
        origins.notna()
        & origins.ne("")
        & destinations.notna()
        & destinations.ne("")
        & counts.notna()
        & counts.ge(0)
    )
    parsed_times: pd.Series | None = None
    if aggregation == "hourly_average":
        if timestamps is None:
            raise ValueError("Een uurgemiddelde vereist datum- en tijdgegevens.")
        parsed_times = timestamps.reindex(frame.index)
        valid &= parsed_times.notna()
    elif aggregation != "total":
        raise ValueError(f"Onbekende aggregatie: {aggregation}")

    excluded_rows = int((~valid).sum())
    movements = pd.DataFrame(
        {
            "origin": origins.loc[valid],
            "destination": destinations.loc[valid],
            "traffic_count": counts.loc[valid],
        }
    )
    if aggregation == "hourly_average":
        assert parsed_times is not None
        selected_times = parsed_times.loc[valid]
        movements["__date"] = selected_times.dt.date
        movements["__hour"] = selected_times.dt.hour
        hourly_totals = movements.groupby(
            ["__date", "__hour", "origin", "destination"],
            as_index=False,
            sort=False,
        )["traffic_count"].sum()
        totals = hourly_totals.groupby(
            ["origin", "destination"], as_index=False, sort=False
        )["traffic_count"].mean()
    else:
        totals = movements.groupby(
            ["origin", "destination"], as_index=False, sort=False
        )["traffic_count"].sum()
    totals = (
        totals.loc[totals["traffic_count"].gt(0)]
        .sort_values("traffic_count", ascending=False, kind="stable")
        .reset_index(drop=True)
    )
    return totals, excluded_rows


def hourly_profile_option(
    frame: pd.DataFrame,
    timestamps: pd.Series,
    *,
    origin_column: str,
    destination_column: str,
    count_column: str,
    movement_mode: str,
    day_mode: str,
    value_column: str,
    chart_subtitle: str = "",
    hour_range: tuple[int, int] | None = None,
    selected_movements: tuple[str, ...] | list[str] | None = None,
) -> dict[str, object]:
    """Build a line chart of hourly counts by day/movement or day profile."""
    if movement_mode not in LINE_MOVEMENT_MODES:
        raise ValueError(f"Onbekende bewegingsweergave: {movement_mode}")
    if day_mode not in LINE_DAY_MODES:
        raise ValueError(f"Onbekende dagweergave: {day_mode}")

    origins = frame[origin_column].astype("string").str.strip()
    destinations = frame[destination_column].astype("string").str.strip()
    counts = pd.to_numeric(frame[count_column], errors="coerce")
    selected_times = timestamps.reindex(frame.index)
    movement_labels = origins + " → " + destinations
    valid = (
        origins.notna()
        & origins.ne("")
        & destinations.notna()
        & destinations.ne("")
        & counts.notna()
        & counts.ge(0)
        & selected_times.notna()
    )
    if selected_movements is not None:
        valid &= movement_labels.isin(selected_movements)
    observations = pd.DataFrame(
        {
            "date": selected_times.loc[valid].dt.date,
            "hour": selected_times.loc[valid].dt.hour,
            "origin": origins.loc[valid],
            "destination": destinations.loc[valid],
            "traffic_count": counts.loc[valid],
        }
    )
    hourly = observations.groupby(
        ["date", "hour", "origin", "destination"],
        as_index=False,
        sort=True,
    )["traffic_count"].sum()

    if movement_mode == "Per beweging":
        if day_mode == "Per dag":
            grouped = hourly.copy()
            grouped["series"] = (
                grouped["date"].astype(str)
                + " · "
                + grouped["origin"]
                + " → "
                + grouped["destination"]
            )
        else:
            statistic = "mean" if day_mode == "Gemiddelde van dagen" else "median"
            grouped = (
                hourly.groupby(["hour", "origin", "destination"], as_index=False)[
                    "traffic_count"
                ]
                .agg(statistic)
            )
            grouped["series"] = (
                grouped["origin"] + " → " + grouped["destination"]
            )
    else:
        daily_totals = hourly.groupby(
            ["date", "hour"], as_index=False, sort=True
        )["traffic_count"].sum()
        if day_mode == "Per dag":
            grouped = daily_totals
            grouped["series"] = grouped["date"].astype(str)
        else:
            statistic = "mean" if day_mode == "Gemiddelde van dagen" else "median"
            grouped = daily_totals.groupby("hour", as_index=False)[
                "traffic_count"
            ].agg(statistic)
            grouped["series"] = f"Totaal · {day_mode.lower()}"

    if grouped.empty:
        profile = pd.DataFrame(columns=["Uur"])
        series_names: list[str] = []
    else:
        profile = grouped.pivot(
            index="hour",
            columns="series",
            values="traffic_count",
        )
        series_names = [str(name) for name in profile.columns]
        if hour_range is None:
            hours = sorted(int(hour) for hour in profile.index)
        else:
            hours = list(range(hour_range[0], hour_range[1] + 1))
        profile = (
            profile.reindex(hours)
            .rename_axis("Uur")
            .rename(index=lambda hour: f"{hour:02d}:00")
            .reset_index()
        )
        profile[series_names] = profile[series_names].round(1)

    chart_title = f"{value_column} per uur"
    chart_subtext = f"{movement_mode} · {day_mode}"
    if chart_subtitle:
        chart_subtext = f"{chart_subtext}\n{chart_subtitle}"
    return {
        "title": {
            "text": chart_title,
            "subtext": chart_subtext,
            "left": "center",
        },
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "line"}},
        "legend": {"type": "scroll", "bottom": 0},
        "dataset": {"source": profile},
        "xAxis": {"type": "category", "name": "Uur"},
        "yAxis": {"type": "value", "name": value_column},
        "series": [
            {
                "type": "line",
                "name": name,
                "encode": {"x": "Uur", "y": name},
                "connectNulls": False,
                "showSymbol": False,
            }
            for name in series_names
        ],
        "grid": {"left": 56, "right": 24, "top": 72, "bottom": 64},
    }


def _parse_coordinate(value: object) -> tuple[float, float] | None:
    if pd.isna(value):
        return None
    parts = str(value).strip().split(",")
    if len(parts) != 2:
        return None
    try:
        latitude, longitude = (float(part.strip()) for part in parts)
    except ValueError:
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


def endpoint_positions(
    frame: pd.DataFrame,
    *,
    origin_column: str,
    destination_column: str,
    origin_coordinate_column: str | None,
    destination_coordinate_column: str | None,
    node_names: list[str],
) -> tuple[dict[str, tuple[float, float]], bool]:
    """Lay out endpoint nodes from coordinates, falling back to a compass ring."""
    coordinates: dict[str, list[tuple[float, float]]] = {}
    if origin_coordinate_column and destination_coordinate_column:
        for origin, destination, origin_value, destination_value in frame[
            [
                origin_column,
                destination_column,
                origin_coordinate_column,
                destination_coordinate_column,
            ]
        ].itertuples(index=False, name=None):
            origin_coordinate = _parse_coordinate(origin_value)
            destination_coordinate = _parse_coordinate(destination_value)
            if origin_coordinate is not None:
                coordinates.setdefault(str(origin).strip(), []).append(
                    origin_coordinate
                )
            if destination_coordinate is not None:
                coordinates.setdefault(str(destination).strip(), []).append(
                    destination_coordinate
                )

    coordinates = {
        name: values for name, values in coordinates.items() if name in node_names
    }
    if coordinates:
        mean_latitude = sum(
            latitude
            for values in coordinates.values()
            for latitude, _ in values
        ) / sum(len(values) for values in coordinates.values())
        longitude_scale = math.cos(math.radians(mean_latitude))
        projected = {
            name: (
                sum(longitude * longitude_scale for _, longitude in values)
                / len(values),
                sum(latitude for latitude, _ in values) / len(values),
            )
            for name, values in coordinates.items()
        }
        min_x = min(x for x, _ in projected.values())
        max_x = max(x for x, _ in projected.values())
        min_y = min(y for _, y in projected.values())
        max_y = max(y for _, y in projected.values())
        x_range = max_x - min_x
        y_range = max_y - min_y
        if x_range > 0 or y_range > 0:
            scale = min(
                800 / x_range if x_range else float("inf"),
                440 / y_range if y_range else float("inf"),
            )
            positions = {
                name: (
                    500 + (x - (min_x + max_x) / 2) * scale,
                    300 - (y - (min_y + max_y) / 2) * scale,
                )
                for name, (x, y) in projected.items()
            }
            missing = sorted(set(node_names) - set(positions))
            if missing:
                positions.update(_ring_positions(missing, 500, 300, 240, 180))
            return positions, True

    return _ring_positions(node_names, 500, 300, 380, 220), False


def geographic_endpoint_positions(
    frame: pd.DataFrame,
    *,
    origin_column: str,
    destination_column: str,
    origin_coordinate_column: str | None,
    destination_coordinate_column: str | None,
    node_names: list[str],
) -> dict[str, tuple[float, float]]:
    """Return mean endpoint coordinates as longitude/latitude pairs."""
    coordinates: dict[str, list[tuple[float, float]]] = {}
    if origin_coordinate_column and destination_coordinate_column:
        for origin, destination, origin_value, destination_value in frame[
            [
                origin_column,
                destination_column,
                origin_coordinate_column,
                destination_coordinate_column,
            ]
        ].itertuples(index=False, name=None):
            origin_coordinate = _parse_coordinate(origin_value)
            destination_coordinate = _parse_coordinate(destination_value)
            if origin_coordinate is not None:
                latitude, longitude = origin_coordinate
                coordinates.setdefault(str(origin).strip(), []).append(
                    (longitude, latitude)
                )
            if destination_coordinate is not None:
                latitude, longitude = destination_coordinate
                coordinates.setdefault(str(destination).strip(), []).append(
                    (longitude, latitude)
                )

    return {
        name: (
            sum(longitude for longitude, _ in values) / len(values),
            sum(latitude for _, latitude in values) / len(values),
        )
        for name, values in coordinates.items()
        if name in node_names
    }


def _ring_positions(
    node_names: list[str],
    center_x: float,
    center_y: float,
    radius_x: float,
    radius_y: float,
) -> dict[str, tuple[float, float]]:
    count = len(node_names)
    if not count:
        return {}
    return {
        name: (
            center_x + radius_x * math.cos(-math.pi / 2 + 2 * math.pi * index / count),
            center_y + radius_y * math.sin(-math.pi / 2 + 2 * math.pi * index / count),
        )
        for index, name in enumerate(sorted(node_names))
    }


def junction_graph_option(
    totals: pd.DataFrame,
    *,
    value_column: str,
    positions: dict[str, tuple[float, float]],
    chart_title: str | None = None,
    chart_subtitle: str = "",
) -> dict[str, object]:
    """Build a junction-like directed graph with weighted movement connections."""
    node_names = sorted(
        set(totals["origin"].astype(str))
        | set(totals["destination"].astype(str))
    )
    outgoing = totals.groupby("origin")["traffic_count"].sum()
    incoming = totals.groupby("destination")["traffic_count"].sum()
    nodes = []
    for name in node_names:
        x, y = positions[name]
        in_total = round(float(incoming.get(name, 0)), 1)
        out_total = round(float(outgoing.get(name, 0)), 1)
        nodes.append(
            {
                "name": name,
                "x": x,
                "y": y,
                "value": max(in_total, out_total),
                "symbol": "circle",
                "symbolSize": 16,
                "label": {
                    "show": True,
                    "position": "right",
                    "fontSize": 10,
                    "formatter": (
                        f"{name}\nIn: {in_total:.1f}\nUit: {out_total:.1f}"
                    ),
                },
            }
        )

    max_count = float(totals["traffic_count"].max())
    links = [
        {
            "source": str(row.origin),
            "target": str(row.destination),
            "value": round(float(row.traffic_count), 1),
            "name": f"{row.origin} -> {row.destination}",
            "lineStyle": {
                "width": 0.6 + 2.6 * math.sqrt(float(row.traffic_count) / max_count),
            },
        }
        for row in totals.itertuples(index=False)
    ]
    return {
        "title": {
            "text": chart_title or f"{value_column} per beweging",
            "subtext": chart_subtitle,
            "left": "center",
        },
        "tooltip": {"trigger": "item", "formatter": "{b}: {c}"},
        "series": [
            {
                "type": "graph",
                "layout": "none",
                "data": nodes,
                "links": links,
                "roam": True,
                "edgeSymbol": ["none", "arrow"],
                "edgeSymbolSize": 8,
                "edgeLabel": {
                    "show": True,
                    "position": "middle",
                    "formatter": "{c}",
                    "fontSize": 10,
                },
                "lineStyle": {"opacity": 0.7, "curveness": 0.08},
                "emphasis": {"focus": "adjacency"},
            }
        ],
    }
