from __future__ import annotations

import csv
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

from api import ( 
    CLIENT_ID,
    YunexAPIError, 
    download_counts
)
from charts import (
    COUNT_COLUMNS,
    DAY_FILTERS,
    DERIVED_COUNT_COLUMNS,
    DESTINATION_COLUMNS,
    DESTINATION_COORDINATE_COLUMNS,
    LINE_DAY_MODES,
    LINE_MOVEMENT_MODES,
    LOCATION_COLUMNS,
    ORIGIN_COLUMNS,
    ORIGIN_COORDINATE_COLUMNS,
    WEEKDAYS,
    add_derived_count_columns,
    count_column_options,
    count_composition_has_custom_inclusions,
    default_count_composition,
    detect_column,
    endpoint_positions,
    excluded_count_composition_summary,
    filter_movement_totals_by_usage,
    filter_time_rows,
    graph_filter_summary,
    geographic_endpoint_positions,
    hourly_profile_option,
    included_count_composition_summary,
    junction_graph_option,
    movement_totals,
    movement_selection_options,
    movement_usage_columns,
    movement_usage_pairs,
    observation_timestamps,
    read_count_csv,
    weighted_count_values,
)
from maps import (
    BACKGROUND_LAYERS,
    COLOR_MODES,
    CONTRAST_MODES,
    background_attribution,
    movement_map,
)

CATALOG_PATH = Path(__file__).resolve().parent / "yunex_devices.csv"
ALL_LOCATIONS = "Alle locaties"
ALL_MEET_LOCATIONS = "Alle meetlocaties"
MANUAL_LOCATION = "Voer een device-ID in"


def load_device_catalog(path: Path) -> list[tuple[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        required = {"location_name", "device_id"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            raise ValueError(
                f"{path} moet de kolommen location_name en device_id bevatten."
            )
        entries: list[tuple[str, str]] = []
        seen_ids: set[str] = set()
        for row in reader:
            name = (row.get("location_name") or "").strip()
            device_id = (row.get("device_id") or "").strip()
            if name and device_id and device_id not in seen_ids:
                entries.append((name, device_id))
                seen_ids.add(device_id)
        return entries


def reset_count_compositions() -> None:
    for key in ("yunex_main_count_composition", "yunex_hourly_count_composition"):
        st.session_state.pop(key, None)


def render_count_composition(
    frame: pd.DataFrame,
    *,
    value_column: str,
    key: str,
    label: str,
) -> pd.DataFrame:
    default_composition = default_count_composition(frame, value_column)
    with st.expander(f"Samenstelling aanpassen · {label}", expanded=False):
        composition = st.data_editor(
            default_composition,
            key=key,
            width="stretch",
            height=260,
            hide_index=True,
            num_rows="fixed",
            disabled=["Weggebruiker"],
            column_config={
                "Weggebruiker": st.column_config.TextColumn(
                    "Oorspronkelijke waardenkolom",
                    disabled=True,
                ),
                "Inbegrepen": st.column_config.CheckboxColumn(
                    "Inbegrepen",
                    help="Vink aan om deze waardenkolom mee te nemen.",
                ),
                "Weging": st.column_config.NumberColumn(
                    "Weging",
                    min_value=0,
                    step=0.1,
                    format="%.1f",
                ),
            },
            alt=f"Instellingen voor de weggebruikersamenstelling: {label}",
        )
    st.caption(excluded_count_composition_summary(composition))
    return composition


def run_app() -> None:
    st.set_page_config(
        page_title="Verkeerstellingen Yunex",
        page_icon="🚦",
        layout="wide",
    )
    st.title("Verkeerstellingen Yunex")

    try:
        locations = load_device_catalog(CATALOG_PATH)
    except FileNotFoundError:
        locations = []
        st.warning(
            "De Yunex-locatielijst ontbreekt. Je kunt Alle locaties gebruiken"
            " of zelf een device-ID invoeren."
        )
    except (OSError, ValueError) as error:
        st.error(f"De Yunex-locatielijst kon niet worden geladen: {error}")
        return

    labels = [ALL_LOCATIONS]
    device_by_label: dict[str, str] = {}
    for name, device_id in locations:
        label = f"{name} ({device_id})"
        labels.append(label)
        device_by_label[label] = device_id
    labels.append(MANUAL_LOCATION)

    download_tab, graph_tab, settings_tab = st.tabs(
        ["Nieuwe Tellingen ophalen", "Grafieken", "Instellingen"]
    )
    with download_tab:
        today = datetime.now(timezone.utc).date()
        default_start = today - timedelta(days=7)
        environment_secret = os.getenv("YUNEX_CLIENT_SECRET", "")
        with st.form("yunex_download", border=False):
            client_id = st.text_input(
                "API client-ID",
                value=CLIENT_ID,
                key="yunex_client_id",
            )
            entered_secret = st.text_input(
                "Geheim (Yunex)",
                type="password",
                autocomplete="current-password",
                key="yunex_client_secret",
                help="Wordt alleen voor deze aanvraag gebruikt en niet op schijf opgeslagen.",
            )
            if environment_secret and not entered_secret:
                st.caption("Omgevingsvariabele YUNEX_CLIENT_SECRET wordt gebruikt.")
            client_secret = entered_secret or environment_secret

            start_column, end_column = st.columns(2, gap="small")
            with start_column:
                start_date = st.date_input("Vanaf datum (UTC)", value=default_start)
                start_time = st.time_input("Vanaf tijd (UTC)", value=time.min)
            with end_column:
                end_date = st.date_input("Tot datum (UTC)", value=today)
                end_time = st.time_input("Tot tijd (UTC)", value=time.min)

            location_label = st.selectbox("Locatie", options=labels)
            device_id = None
            if location_label == MANUAL_LOCATION:
                device_id = st.text_input("Yunex-device-ID").strip() or None
            elif location_label != ALL_LOCATIONS:
                device_id = device_by_label[location_label]
            submitted = st.form_submit_button("Tellingen ophalen", type="primary")

        if submitted:
            start = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
            end = datetime.combine(end_date, end_time, tzinfo=timezone.utc)
            st.session_state.pop("yunex_csv", None)
            st.session_state.pop("yunex_filename", None)
            if not client_id.strip():
                st.error("Vul de Yunex API client-ID in.")
            elif not client_secret.strip():
                st.error("Vul het Yunex-geheim in of stel YUNEX_CLIENT_SECRET in.")
            elif location_label == MANUAL_LOCATION and device_id is None:
                st.error("Vul een device-ID in of kies Alle locaties.")
            else:
                try:
                    result = download_counts(
                        client_secret=client_secret,
                        client_id=client_id,
                        start=start,
                        end=end,
                        device_id=device_id,
                    )
                except (YunexAPIError, ValueError) as error:
                    st.error(str(error))
                else:
                    st.session_state["yunex_csv"] = result
                    st.session_state["yunex_filename"] = (
                        f"yunex_tellingen_{start:%Y%m%d}_{end:%Y%m%d}.csv"
                    )

        result = st.session_state.get("yunex_csv")
        if result is not None:
            st.download_button(
                "CSV downloaden",
                data=result,
                file_name=st.session_state["yunex_filename"],
                mime="text/csv",
                on_click="ignore",
            )
            try:
                preview = read_count_csv(result).head(100)
            except (ValueError, pd.errors.ParserError, UnicodeDecodeError) as error:
                st.error(f"De opgehaalde CSV kon niet worden gelezen: {error}")
            else:
                st.caption("Voorbeeld van maximaal 100 rijen; het CSV-bestand blijft ongewijzigd.")
                st.dataframe(preview, alt="Voorbeeld van opgehaalde Yunex-tellingen")

    chart_frames: list[pd.DataFrame] = []
    source_names: list[str] = []
    columns: list[str] = []
    origin_default: str | None = None
    destination_default: str | None = None
    with graph_tab:
        st.subheader("Verkeersstromen")
        st.caption(
            "Pijlen verbinden herkomst en bestemming. De lijndikte en labels tonen "
            "de getelde waarden."
        )
        uploaded_files = st.file_uploader(
            "Eerdere Yunex- of tellingen-CSV's toevoegen",
            type=["csv"],
            accept_multiple_files=True,
            key="yunex_historical_csvs",
            help=(
                "Voeg eerder opgeslagen Yunex-downloads of observatiebestanden toe."
            ),
        )

        if result is not None and st.checkbox(
            "Meest recente download meenemen",
            value=True,
            key="include_latest_yunex_download",
        ):
            try:
                latest_frame = read_count_csv(result)
            except (ValueError, pd.errors.ParserError, UnicodeDecodeError) as error:
                st.error(f"De nieuwste download kon niet als CSV worden gelezen: {error}")
            else:
                chart_frames.append(latest_frame)
                source_names.append("nieuwste download")

        for uploaded_file in uploaded_files or []:
            try:
                uploaded_frame = read_count_csv(uploaded_file.getvalue())
            except (ValueError, pd.errors.ParserError, UnicodeDecodeError) as error:
                st.error(f"{uploaded_file.name} kon niet worden gelezen: {error}")
            else:
                chart_frames.append(uploaded_frame)
                source_names.append(uploaded_file.name)

        if not chart_frames:
            st.info(
                "Haal tellingen op of voeg eerder opgeslagen CSV-bestanden toe."
            )
        else:
            chart_frame = add_derived_count_columns(
                pd.concat(chart_frames, ignore_index=True, sort=False)
            )
            columns = [str(column) for column in chart_frame.columns]
            if len(columns) < 3:
                st.error("De geselecteerde CSV-bestanden moeten minstens drie kolommen bevatten.")
            else:
                origin_guess = detect_column(columns, ORIGIN_COLUMNS)
                destination_guess = detect_column(columns, DESTINATION_COLUMNS)
                origin_default = origin_guess or columns[0]
                destination_default = destination_guess or columns[
                    min(1, len(columns) - 1)
                ]
                origin_column = st.session_state.get(
                    "yunex_graph_origin_column", origin_default
                )
                destination_column = st.session_state.get(
                    "yunex_graph_destination_column", destination_default
                )
                if origin_column not in columns:
                    origin_column = origin_default
                if destination_column not in columns:
                    destination_column = destination_default
                graph_column, filter_column = st.columns([3, 1], gap="small")
                with filter_column:
                    with st.container(border=True):
                        st.markdown("**Grafiekfilters**")
                        selected_location = ALL_MEET_LOCATIONS
                        location_column = detect_column(columns, LOCATION_COLUMNS)
                        if location_column:
                            location_values = sorted(
                                chart_frame[location_column]
                                .dropna()
                                .astype(str)
                                .str.strip()
                                .loc[lambda values: values.ne("")]
                                .unique()
                            )
                            if location_values:
                                location_label = (
                                    "Meetlocatie"
                                    if location_column
                                    == detect_column(columns, ("Meetlocatie",))
                                    else "Locatie"
                                )
                                selected_location = st.selectbox(
                                    location_label,
                                    options=[ALL_MEET_LOCATIONS, *location_values],
                                    key="yunex_graph_meetlocatie",
                                )
                                if selected_location != ALL_MEET_LOCATIONS:
                                    chart_frame = chart_frame.loc[
                                        chart_frame[location_column].astype(str).str.strip()
                                        == selected_location
                                    ]

                        count_options = count_column_options(chart_frame)
                        main_composition = pd.DataFrame()
                        if count_options:
                            count_guess = detect_column(
                                count_options, COUNT_COLUMNS
                            )
                            count_default = count_guess or count_options[0]
                            if (
                                st.session_state.get("yunex_graph_count_column")
                                not in count_options
                            ):
                                st.session_state["yunex_graph_count_column"] = (
                                    count_default
                                )
                            count_column = st.selectbox(
                                "Waardenkolom",
                                options=count_options,
                                index=(
                                    None
                                    if "yunex_graph_count_column" in st.session_state
                                    else count_options.index(count_default)
                                ),
                                key="yunex_graph_count_column",
                                on_change=reset_count_compositions,
                            )
                            main_composition = render_count_composition(
                                chart_frame,
                                value_column=count_column,
                                key="yunex_main_count_composition",
                                label="Kaart / kruispuntgrafiek",
                            )
                        else:
                            count_column = ""
                            st.error(
                                "Geen numerieke telkolommen gevonden in de gekozen "
                                "bestanden."
                            )
                        aggregation_label = st.segmented_control(
                            "Waarden tonen als",
                            options=["Totaal", "Uurgemiddelde"],
                            default="Totaal",
                            key="yunex_graph_aggregation",
                        )
                        chart_view = st.selectbox(
                            "Weergave",
                            options=["Kruispuntgrafiek", "Kaart"],
                            key="yunex_graph_view",
                        )
                        background_layer = BACKGROUND_LAYERS[0]
                        color_mode = COLOR_MODES[0]
                        contrast_mode = CONTRAST_MODES[0]
                        if chart_view == "Kaart":
                            background_layer = st.selectbox(
                                "Achtergrondlaag",
                                options=BACKGROUND_LAYERS,
                                key="yunex_map_background",
                            )
                            color_mode = st.selectbox(
                                "Kleurweergave",
                                options=COLOR_MODES,
                                key="yunex_map_colors",
                            )
                            contrast_mode = st.selectbox(
                                "Contrast",
                                options=CONTRAST_MODES,
                                key="yunex_map_contrast",
                            )

                        bicycle_usage_column, auto_usage_column = (
                            movement_usage_columns(columns)
                        )
                        show_bicycle_movements = False
                        show_auto_movements = False
                        if bicycle_usage_column is not None:
                            show_bicycle_movements = st.checkbox(
                                "Verberg bewegingen zonder fietsgebruik (rijbaan)",
                                key="yunex_graph_bicycle_usage_filter",
                                help=(
                                    "Behoud alleen bewegingen met een positieve "
                                    f"waarde in {bicycle_usage_column}."
                                ),
                            )
                        else:
                            st.caption(
                                "Fietsfilter niet beschikbaar: geen fietstelkolom."
                            )
                        if auto_usage_column is not None:
                            auto_filter_help = (
                                "Behoud alleen bewegingen met een positieve waarde "
                                f"in {auto_usage_column}."
                            )
                            if auto_usage_column == "Licht":
                                auto_filter_help += (
                                    " Dit is de fallback wanneer geen aparte "
                                    "Autokolom beschikbaar is."
                                )
                            show_auto_movements = st.checkbox(
                                "Verberg bewegingen zonder autogebruik "
                                "(fiets-/voetpad)",
                                key="yunex_graph_auto_usage_filter",
                                help=auto_filter_help,
                            )
                        else:
                            st.caption(
                                "Autofilter niet beschikbaar: geen Auto- of "
                                "Licht-telkolom."
                            )

                        timestamps, timestamp_source, has_hour = observation_timestamps(
                            chart_frame
                        )
                        date_range: tuple[date, date] | None = None
                        hour_range: tuple[int, int] | None = None
                        day_filter = "Alle dagen"
                        selected_weekdays: tuple[int, ...] = ()
                        filtered_frame = chart_frame
                        filtered_timestamps: pd.Series | None = None
                        excluded_time_rows = 0
                        valid_timestamps = timestamps.dropna()
                        if not valid_timestamps.empty:
                            first_date = valid_timestamps.min().date()
                            last_date = valid_timestamps.max().date()
                            date_selection = st.date_input(
                                "Datumbereik",
                                value=(first_date, last_date),
                                min_value=first_date,
                                max_value=last_date,
                                key="yunex_graph_date_range",
                            )
                            if isinstance(date_selection, tuple) and date_selection:
                                start_date = date_selection[0]
                                end_date = (
                                    date_selection[1]
                                    if len(date_selection) == 2
                                    else last_date
                                )
                                if start_date is not None and end_date is not None:
                                    date_range = (start_date, end_date)
                            elif isinstance(date_selection, date):
                                date_range = (date_selection, date_selection)

                            if has_hour:
                                hour_range = st.slider(
                                    "Uurbereik",
                                    min_value=0,
                                    max_value=23,
                                    value=(0, 23),
                                    key="yunex_graph_hour_range",
                                )
                            else:
                                st.caption("Geen tijdstip herkend; het uurbereik is niet beschikbaar.")

                            day_filter = st.selectbox(
                                "Dagen",
                                options=DAY_FILTERS,
                                key="yunex_graph_day_filter",
                            )
                            if day_filter == "Specifieke weekdagen":
                                selected_days = st.multiselect(
                                    "Weekdagen",
                                    options=WEEKDAYS,
                                    default=list(WEEKDAYS),
                                    key="yunex_graph_weekdays",
                                )
                                selected_weekdays = tuple(
                                    WEEKDAYS.index(day) for day in selected_days
                                )

                            filtered_frame, filtered_timestamps, excluded_time_rows = (
                                filter_time_rows(
                                    chart_frame,
                                    timestamps,
                                    date_range=date_range,
                                    hour_range=hour_range,
                                    day_filter=day_filter,
                                    weekdays=selected_weekdays,
                                )
                            )
                            st.caption(f"Datum/tijd: {timestamp_source}")
                            st.caption(
                                f"{len(filtered_frame)} rijen binnen filters; "
                                f"{excluded_time_rows} rijen buiten filters."
                            )
                        else:
                            st.info(
                                "Geen datum/tijd herkend; datum-, uur- en weekdagfilters "
                                "zijn niet beschikbaar."
                            )
                            st.caption(
                                f"{len(filtered_frame)} rijen binnen filters; "
                                "0 rijen buiten filters."
                            )

                main_graph_frame = filtered_frame.copy()
                composition_error = None
                if count_column and not main_composition.empty:
                    try:
                        main_graph_frame["__yunex_composed_count__"] = (
                            weighted_count_values(filtered_frame, main_composition)
                        )
                    except ValueError as error:
                        composition_error = str(error)
                main_has_custom_inclusions = (
                    not main_composition.empty
                    and count_composition_has_custom_inclusions(
                        main_composition,
                        default_count_composition(chart_frame, count_column),
                    )
                )
                main_value_label = (
                    "Geselecteerde weggebruikers"
                    if main_has_custom_inclusions
                    else count_column
                )

                with graph_column:
                    if (
                        count_column not in columns
                        or len({origin_column, destination_column, count_column}) < 3
                    ):
                        st.error(
                            "Kies verschillende kolommen voor herkomst, bestemming en waarde."
                        )
                    elif composition_error:
                        st.error(composition_error)
                    elif aggregation_label == "Uurgemiddelde" and (
                        filtered_timestamps is None or not has_hour
                    ):
                        st.warning(
                            "Voor een uurgemiddelde zijn datum- en tijdgegevens nodig."
                        )
                    else:
                        aggregation = (
                            "hourly_average"
                            if aggregation_label == "Uurgemiddelde"
                            else "total"
                        )
                        totals, excluded_rows = movement_totals(
                            main_graph_frame,
                            origin_column=origin_column,
                            destination_column=destination_column,
                            count_column="__yunex_composed_count__",
                            timestamps=filtered_timestamps,
                            aggregation=aggregation,
                        )
                        selected_usage_filters: list[str] = []
                        required_usage_pairs: list[set[tuple[str, str]]] = []
                        if show_bicycle_movements and bicycle_usage_column:
                            selected_usage_filters.append("fiets- en voetpaden")
                            required_usage_pairs.append(
                                movement_usage_pairs(
                                    filtered_frame,
                                    origin_column=origin_column,
                                    destination_column=destination_column,
                                    count_column=bicycle_usage_column,
                                )
                            )
                        if show_auto_movements and auto_usage_column:
                            selected_usage_filters.append("rijbaan")
                            required_usage_pairs.append(
                                movement_usage_pairs(
                                    filtered_frame,
                                    origin_column=origin_column,
                                    destination_column=destination_column,
                                    count_column=auto_usage_column,
                                )
                            )
                        totals = filter_movement_totals_by_usage(
                            totals, *required_usage_pairs
                        )
                        st.caption(
                            "Bronnen: "
                            + ", ".join(source_names)
                            + ". Gebruik geen overlappende perioden; die tellen verkeer dubbel."
                        )
                        if excluded_rows:
                            st.warning(
                                f"{excluded_rows} rijen overgeslagen wegens ontbrekende "
                                "eindpunten of ongeldige waarden."
                            )
                        if totals.empty:
                            st.info(
                                "Geen positieve waarden gevonden voor de gekozen filters."
                            )
                        else:
                            origin_coordinate_column = detect_column(
                                columns, ORIGIN_COORDINATE_COLUMNS
                            )
                            destination_coordinate_column = detect_column(
                                columns, DESTINATION_COORDINATE_COLUMNS
                            )
                            node_names = sorted(
                                set(totals["origin"].astype(str))
                                | set(totals["destination"].astype(str))
                            )
                            chart_value_label = (
                                f"{main_value_label} (uurgemiddelde)"
                                if aggregation == "hourly_average"
                                else f"{main_value_label} (totaal)"
                            )
                            main_composition_summary = (
                                included_count_composition_summary(main_composition)
                            )
                            filter_summary = graph_filter_summary(
                                meet_location=selected_location,
                                date_range=date_range,
                                day_filter=day_filter,
                                selected_weekdays=selected_weekdays,
                                hour_range=hour_range,
                                usage_filters=tuple(selected_usage_filters),
                            )
                            map_rendered = False
                            if chart_view == "Kaart":
                                map_positions = geographic_endpoint_positions(
                                    filtered_frame,
                                    origin_column=origin_column,
                                    destination_column=destination_column,
                                    origin_coordinate_column=origin_coordinate_column,
                                    destination_coordinate_column=destination_coordinate_column,
                                    node_names=node_names,
                                )
                                if map_positions:
                                    deck, visible_movements = movement_map(
                                        totals,
                                        map_positions,
                                        background=background_layer,
                                        color_mode=color_mode,
                                        contrast_mode=contrast_mode,
                                    )
                                    if visible_movements:
                                        if visible_movements < len(totals):
                                            st.warning(
                                                f"{len(totals) - visible_movements} "
                                                "bewegingen zonder coördinaten worden "
                                                "niet op de kaart getoond."
                                            )
                                        st.subheader(
                                            f"Kaart · {chart_value_label} · "
                                            f"{selected_location}"
                                        )
                                        st.caption(filter_summary)
                                        st.caption(
                                            "Weggebruikers: "
                                            f"{main_composition_summary}"
                                        )
                                        st.pydeck_chart(
                                            deck,
                                            key="yunex_traffic_map",
                                            height=600,
                                            alt=(
                                                "Kaart van verkeersstromen: "
                                                f"{chart_value_label}"
                                            ),
                                        )
                                        st.caption(
                                            f"Kaartbron: {background_layer} · "
                                            f"{background_attribution(background_layer)}"
                                        )
                                        map_rendered = True
                                    else:
                                        st.warning(
                                            "Geen bewegingen met coördinaten gevonden; "
                                            "de kruispuntgrafiek wordt getoond."
                                        )
                                else:
                                    st.warning(
                                        "Voor de kaart zijn herkomst- en "
                                        "bestemmingscoördinaten nodig; de "
                                        "kruispuntgrafiek wordt getoond."
                                    )

                            if not map_rendered:
                                positions, has_coordinates = endpoint_positions(
                                    filtered_frame,
                                    origin_column=origin_column,
                                    destination_column=destination_column,
                                    origin_coordinate_column=origin_coordinate_column,
                                    destination_coordinate_column=destination_coordinate_column,
                                    node_names=node_names,
                                )
                                if has_coordinates:
                                    st.caption(
                                        "Punten geplaatst op basis van coördinaten "
                                        "(noord boven)."
                                    )
                                else:
                                    st.caption(
                                        "Geen puntcoördinaten gevonden; eindpunten "
                                        "staan rondom."
                                    )
                                graph = junction_graph_option(
                                    totals,
                                    value_column=chart_value_label,
                                    positions=positions,
                                    chart_title=(
                                        f"Kruispuntgrafiek · {chart_value_label} · "
                                        f"{selected_location}"
                                    ),
                                    chart_subtitle=(
                                        f"{filter_summary}\nWeggebruikers: "
                                        f"{main_composition_summary}"
                                    ),
                                )
                                st.echarts_chart(
                                    graph,
                                    key="yunex_movement_graph",
                                    alt=(
                                        "Verkeersstromen: "
                                        f"{chart_value_label}, weergave: "
                                        f"{aggregation_label.lower()}"
                                    ),
                                )
                            origin_label = (
                                "Code_Herkomst"
                                if detect_column([origin_column], ("Code_Herkomst",))
                                else f"Herkomst ({origin_column})"
                            )
                            destination_label = (
                                "Code_Bestemming"
                                if detect_column(
                                    [destination_column], ("Code_Bestemming",)
                                )
                                else f"Bestemming ({destination_column})"
                            )
                            totals["Totaal herkomst"] = totals.groupby("origin")[
                                "traffic_count"
                            ].transform("sum").round(1)
                            totals["Totaal bestemming"] = totals.groupby("destination")[
                                "traffic_count"
                            ].transform("sum").round(1)
                            display_totals = pd.DataFrame(
                                {
                                    origin_label: totals["origin"],
                                    destination_label: totals["destination"],
                                    count_column: totals["traffic_count"].round(1),
                                    "Totaal herkomst": totals["Totaal herkomst"],
                                    "Totaal bestemming": totals["Totaal bestemming"],
                                }
                            )
                            st.dataframe(
                                display_totals,
                                column_config={
                                    count_column: st.column_config.NumberColumn(
                                        format="%.1f"
                                    ),
                                    "Totaal herkomst": st.column_config.NumberColumn(
                                        format="%.1f"
                                    ),
                                    "Totaal bestemming": st.column_config.NumberColumn(
                                        format="%.1f"
                                    ),
                                },
                                hide_index=True,
                                alt="Waarden en totalen per herkomst-bestemmingsbeweging",
                            )

                    if (
                        len({origin_column, destination_column, count_column}) == 3
                        and has_hour
                        and filtered_timestamps is not None
                    ):
                        hourly_chart_column, hourly_filter_column = st.columns(
                            [3, 1],
                            gap="small",
                        )
                        with hourly_filter_column:
                            st.markdown("**Filters uurverloop**")
                            hourly_composition = render_count_composition(
                                chart_frame,
                                value_column=count_column,
                                key="yunex_hourly_count_composition",
                                label="Uurverloop",
                            )
                            hourly_has_custom_inclusions = (
                                count_composition_has_custom_inclusions(
                                    hourly_composition,
                                    default_count_composition(
                                        chart_frame,
                                        count_column,
                                    ),
                                )
                            )
                            hourly_value_label = (
                                "Geselecteerde weggebruikers"
                                if hourly_has_custom_inclusions
                                else count_column
                            )
                            hourly_composition_summary = (
                                included_count_composition_summary(
                                    hourly_composition
                                )
                            )
                            line_movement_mode = st.selectbox(
                                "Lijnen",
                                options=LINE_MOVEMENT_MODES,
                                key="yunex_line_movement_mode",
                            )
                            line_day_mode = st.selectbox(
                                "Dagen samenvoegen",
                                options=LINE_DAY_MODES,
                                key="yunex_line_day_mode",
                            )
                            hourly_graph_frame = filtered_frame.copy()
                            hourly_composition_error = None
                            try:
                                hourly_graph_frame["__yunex_composed_count__"] = (
                                    weighted_count_values(
                                        filtered_frame,
                                        hourly_composition,
                                    )
                                )
                            except ValueError as error:
                                hourly_composition_error = str(error)

                            selected_line_movements: list[str] = []
                            if hourly_composition_error is None:
                                movement_options, positive_movements = (
                                    movement_selection_options(
                                        hourly_graph_frame,
                                        origin_column=origin_column,
                                        destination_column=destination_column,
                                        count_column="__yunex_composed_count__",
                                    )
                                )
                                movement_key = (
                                    f"yunex_line_movement_selection_{count_column}"
                                )
                                previous_movements = st.session_state.get(
                                    movement_key
                                )
                                if previous_movements is not None:
                                    valid_previous = [
                                        movement
                                        for movement in previous_movements
                                        if movement in movement_options
                                    ]
                                    if valid_previous != previous_movements:
                                        st.session_state[movement_key] = (
                                            valid_previous
                                        )
                                selected_line_movements = st.multiselect(
                                    "Bewegingen in uurverloop",
                                    options=movement_options,
                                    default=positive_movements,
                                    key=movement_key,
                                )

                        with hourly_chart_column:
                            if hourly_composition_error:
                                st.error(hourly_composition_error)
                            else:
                                line_graph = hourly_profile_option(
                                    hourly_graph_frame,
                                    filtered_timestamps,
                                    origin_column=origin_column,
                                    destination_column=destination_column,
                                    count_column="__yunex_composed_count__",
                                    movement_mode=line_movement_mode,
                                    day_mode=line_day_mode,
                                    value_column=hourly_value_label,
                                    chart_subtitle=(
                                        "Weggebruikers: "
                                        f"{hourly_composition_summary}"
                                    ),
                                    hour_range=hour_range,
                                    selected_movements=selected_line_movements,
                                )
                                if line_graph["series"]:
                                    st.subheader(
                                        f"Uurverloop · {hourly_value_label}"
                                    )
                                    st.echarts_chart(
                                        line_graph,
                                        key="yunex_hourly_profile",
                                        alt=(
                                            f"Uurverloop van {hourly_value_label}: "
                                            f"{line_movement_mode.lower()}, "
                                            f"{line_day_mode.lower()}"
                                        ),
                                    )
                                else:
                                    st.info(
                                        "Geen geldige uurwaarden gevonden voor "
                                        "de lijngrafiek."
                                    )

    with settings_tab:
        if chart_frames and len(columns) >= 3 and origin_default and destination_default:
            if (
                st.session_state.get("yunex_graph_origin_column") not in columns
            ):
                st.session_state["yunex_graph_origin_column"] = origin_default
            if (
                st.session_state.get("yunex_graph_destination_column") not in columns
            ):
                st.session_state["yunex_graph_destination_column"] = (
                    destination_default
                )
            st.selectbox(
                "Herkomstkolom",
                options=columns,
                index=(
                    None
                    if "yunex_graph_origin_column" in st.session_state
                    else columns.index(origin_default)
                ),
                key="yunex_graph_origin_column",
                help="Kies de kolom die de herkomst van een beweging bevat.",
            )
            st.selectbox(
                "Bestemmingskolom",
                options=columns,
                index=(
                    None
                    if "yunex_graph_destination_column" in st.session_state
                    else columns.index(destination_default)
                ),
                key="yunex_graph_destination_column",
                help="Kies de kolom die de bestemming van een beweging bevat.",
            )
            st.caption(
                "Afgeleide voertuigklassen worden alleen toegevoegd als alle "
                "benodigde bronkolommen aanwezig zijn: "
                + ", ".join(DERIVED_COUNT_COLUMNS)
                + "."
            )
        else:
            st.info("Voeg eerst een CSV met bewegingen toe in Grafieken.")


if __name__ == "__main__":
    run_app()
