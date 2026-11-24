from __future__ import annotations

import json
import math
from urllib.parse import quote

import pandas as pd
import pydeck as pdk


BACKGROUND_LAYERS = (
    "OpenStreetMap",
    "GRB",
    "Luchtfoto Vlaanderen (Datavindplaats.be)",
)
COLOR_MODES = ("Grijswaarden", "Kleur")
CONTRAST_MODES = ("Laag contrast", "Standaard")

_BACKGROUND_SOURCES = {
    "OpenStreetMap": (
        "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "© OpenStreetMap contributors",
    ),
    "GRB": (
        "https://geo.api.vlaanderen.be/GRB/wmts?SERVICE=WMTS&VERSION=1.0.0"
        "&REQUEST=GetTile&LAYER=grb_bsk&STYLE=&TILEMATRIXSET=GoogleMapsVL"
        "&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=image/png",
        "© Digitaal Vlaanderen — GRB",
    ),
    "Luchtfoto Vlaanderen (Datavindplaats.be)": (
        "https://geo.api.vlaanderen.be/OMWRGBMRVL/wmts?SERVICE=WMTS"
        "&VERSION=1.0.0&REQUEST=GetTile&LAYER=omwrgbmrvl&STYLE="
        "&TILEMATRIXSET=GoogleMapsVL&TILEMATRIX={z}&TILEROW={y}"
        "&TILECOL={x}&FORMAT=image/png",
        "© Digitaal Vlaanderen — Orthofoto Vlaanderen",
    ),
}


def map_style(
    background: str,
    *,
    color_mode: str,
    contrast_mode: str,
) -> dict[str, object]:
    """Build a Mapbox-style raster background using a public tile source."""
    try:
        tiles_url, attribution = _BACKGROUND_SOURCES[background]
    except KeyError as error:
        raise ValueError(f"Onbekende achtergrondlaag: {background}") from error
    if color_mode not in COLOR_MODES:
        raise ValueError(f"Onbekende kleurweergave: {color_mode}")
    if contrast_mode not in CONTRAST_MODES:
        raise ValueError(f"Onbekend contrast: {contrast_mode}")

    return {
        "version": 8,
        "sources": {
            "background": {
                "type": "raster",
                "tiles": [tiles_url],
                "tileSize": 256,
                "attribution": attribution,
            }
        },
        "layers": [
            {
                "id": "background",
                "type": "raster",
                "source": "background",
                "paint": {
                    "raster-saturation": -1 if color_mode == "Grijswaarden" else 0,
                    "raster-contrast": (
                        -0.35 if contrast_mode == "Laag contrast" else 0
                    ),
                    "raster-brightness-min": (
                        0.12 if contrast_mode == "Laag contrast" else 0
                    ),
                },
            }
        ],
    }


def background_attribution(background: str) -> str:
    try:
        return _BACKGROUND_SOURCES[background][1]
    except KeyError as error:
        raise ValueError(f"Onbekende achtergrondlaag: {background}") from error


def _arrow_segments(
    source: tuple[float, float],
    target: tuple[float, float],
    width: float,
) -> list[dict[str, object]]:
    source_longitude, source_latitude = source
    target_longitude, target_latitude = target
    mean_latitude = math.radians((source_latitude + target_latitude) / 2)
    longitude_scale = math.cos(mean_latitude)
    delta_x = (target_longitude - source_longitude) * longitude_scale
    delta_y = target_latitude - source_latitude
    distance = math.hypot(delta_x, delta_y)
    if distance == 0:
        return []

    head_length = min(distance * 0.10, 0.00025)
    unit_x = delta_x / distance
    unit_y = delta_y / distance
    base_x = delta_x - unit_x * head_length
    base_y = delta_y - unit_y * head_length
    half_width = head_length * 0.55
    perpendicular_x = -unit_y * half_width
    perpendicular_y = unit_x * half_width
    target_local_x = delta_x / longitude_scale
    arrow_points = (
        (
            (base_x + perpendicular_x) / longitude_scale,
            base_y + perpendicular_y,
        ),
        (
            (base_x - perpendicular_x) / longitude_scale,
            base_y - perpendicular_y,
        ),
    )
    return [
        {
            "source": [
                source_longitude + base_longitude,
                source_latitude + base_latitude,
            ],
            "target": [
                source_longitude + target_local_x,
                target_latitude,
            ],
            "width": width,
        }
        for base_longitude, base_latitude in arrow_points
    ]


def _movement_label_data(
    source: tuple[float, float],
    target: tuple[float, float],
    count: float,
) -> dict[str, object]:
    source_longitude, source_latitude = source
    target_longitude, target_latitude = target
    mean_latitude = math.radians((source_latitude + target_latitude) / 2)
    longitude_scale = math.cos(mean_latitude)
    delta_x = (target_longitude - source_longitude) * longitude_scale
    delta_y = target_latitude - source_latitude
    distance = math.hypot(delta_x, delta_y)
    if distance == 0:
        angle = 0.0
        pixel_offset = [0, -10]
    else:
        angle = math.degrees(math.atan2(-delta_y, delta_x))
        if angle > 90:
            angle -= 180
        elif angle < -90:
            angle += 180
        pixel_offset = [
            round(10 * delta_y / distance),
            round(10 * delta_x / distance),
        ]

    return {
        "position": [
            (source_longitude + target_longitude) / 2,
            (source_latitude + target_latitude) / 2,
        ],
        "text": f"{count:.1f}",
        "angle": angle,
        "pixel_offset": pixel_offset,
    }


def movement_map(
    totals: pd.DataFrame,
    geographic_positions: dict[str, tuple[float, float]],
    *,
    background: str,
    color_mode: str,
    contrast_mode: str,
) -> tuple[pdk.Deck, int]:
    """Build an interactive basemap with movement links and endpoint totals."""
    max_count = float(totals["traffic_count"].max())
    line_segments: list[dict[str, object]] = []
    movement_labels: list[dict[str, object]] = []
    visible_movements = 0
    for row in totals.itertuples(index=False):
        source = geographic_positions.get(str(row.origin))
        target = geographic_positions.get(str(row.destination))
        if source is None or target is None:
            continue

        visible_movements += 1
        count = float(row.traffic_count)
        width = 0.6 + 2.6 * math.sqrt(count / max_count)
        label = f"{row.origin} → {row.destination}: {count:.1f}"
        segment = {
            "source": list(source),
            "target": list(target),
            "width": width,
            "label": label,
        }
        line_segments.append(segment)
        line_segments.extend(_arrow_segments(source, target, width))
        movement_labels.append(_movement_label_data(source, target, count))

    incoming = totals.groupby("destination")["traffic_count"].sum()
    outgoing = totals.groupby("origin")["traffic_count"].sum()
    longitudes = [position[0] for position in geographic_positions.values()]
    latitudes = [position[1] for position in geographic_positions.values()]
    center_longitude = sum(longitudes) / len(longitudes)
    center_latitude = sum(latitudes) / len(latitudes)
    node_data = []
    for name, position in geographic_positions.items():
        delta_x = (position[0] - center_longitude) * math.cos(
            math.radians(center_latitude)
        )
        delta_y = -(position[1] - center_latitude)
        distance = math.hypot(delta_x, delta_y)
        if distance:
            pixel_offset = [
                round(18 * delta_x / distance),
                round(18 * delta_y / distance),
            ]
            if abs(pixel_offset[0]) >= abs(pixel_offset[1]):
                text_anchor = "start" if pixel_offset[0] > 0 else "end"
                alignment_baseline = "center"
            else:
                text_anchor = "middle"
                alignment_baseline = "bottom" if pixel_offset[1] < 0 else "top"
        else:
            pixel_offset = [18, -18]
            text_anchor = "start"
            alignment_baseline = "bottom"
        node_data.append(
            {
                "position": list(position),
                "label": (
                    f"{name}\nIn: {float(incoming.get(name, 0)):.1f}\n"
                    f"Uit: {float(outgoing.get(name, 0)):.1f}"
                ),
                "pixel_offset": pixel_offset,
                "text_anchor": text_anchor,
                "alignment_baseline": alignment_baseline,
            }
        )
    coordinate_span = max(
        (max(longitudes) - min(longitudes))
        * math.cos(math.radians(center_latitude)),
        max(latitudes) - min(latitudes),
        0.0001,
    )
    zoom = max(6, min(18, math.log2(1000 / coordinate_span)))

    inline_map_style = (
        "data:application/json;charset=utf-8,"
        + quote(
            json.dumps(
                map_style(
                    background,
                    color_mode=color_mode,
                    contrast_mode=contrast_mode,
                )
            ),
            safe="",
        )
    )
    deck = pdk.Deck(
        layers=[
            pdk.Layer(
                "ScatterplotLayer",
                data=node_data,
                id="movement-endpoints",
                get_position="position",
                get_radius=4,
                radius_units="'pixels'",
                get_fill_color=[25, 80, 190, 230],
                get_line_color=[255, 255, 255, 255],
                stroked=True,
                line_width_min_pixels=1,
                pickable=True,
            ),
            pdk.Layer(
                "LineLayer",
                data=line_segments,
                id="movement-lines",
                get_source_position="source",
                get_target_position="target",
                get_width="width",
                get_color=[75, 135, 205, 170],
                width_units="'pixels'",
                width_min_pixels=1,
                width_max_pixels=6,
                pickable=True,
                auto_highlight=True,
            ),
            pdk.Layer(
                "TextLayer",
                data=movement_labels,
                id="movement-counts",
                get_position="position",
                get_text="text",
                get_size=13,
                get_color=[0, 0, 0, 255],
                font_family="'Arial'",
                get_angle="angle",
                get_pixel_offset="pixel_offset",
                size_units="'pixels'",
            ),
            pdk.Layer(
                "TextLayer",
                data=node_data,
                id="endpoint-labels",
                get_position="position",
                get_text="label",
                get_size=14,
                get_color=[0, 0, 0, 255],
                font_family="'Arial'",
                get_pixel_offset="pixel_offset",
                get_text_anchor="text_anchor",
                get_alignment_baseline="alignment_baseline",
                size_units="'pixels'",
            ),
        ],
        initial_view_state=pdk.ViewState(
            longitude=center_longitude,
            latitude=center_latitude,
            zoom=zoom,
        ),
        map_provider="maplibre",
        map_style=inline_map_style,
        tooltip={"text": "{label}"},
    )
    return deck, visible_movements
