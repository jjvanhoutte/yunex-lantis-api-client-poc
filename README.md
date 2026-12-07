### Downloading counts from Yunex

Dependency: Streamlit

Language: Dutch

Install the project and start the downloader UI:

```powershell
.\Scripts\python.exe -m pip install -e .
.\Scripts\python.exe -m streamlit run src\verkeerstellingen_yunex\app.py
```

Set `YUNEX_CLIENT_SECRET` in the environment or enter it in the password field
in the app. Do not commit credentials. The app obtains a short-lived OAuth
client-credentials token for each download and requests the raw CSV with the
Yunex API's `Accept: text/csv` format. Dates and times are sent in UTC; the
selected end time is passed as-is to the API.

The password field uses the standard `current-password` autocomplete hint for
Bitwarden. Save the secret as a Bitwarden Login item associated with the app's
URL (including its local hostname and port), then use the browser extension to
fill the field. A value entered in the field takes precedence over the
environment variable.

The API information currently available does not include a device-discovery
endpoint. Select **All locations** to omit `deviceId`, choose a configured
location, or enter a device ID manually. Add known locations to
`yunex_devices.csv` in the repository root using `location_name,device_id`
columns; the catalog is optional, and the app remains usable with **All
locations** or a manually entered device ID when it is absent. The response is
downloaded unchanged and previewed in the app. Graphing and later dm27b
conversion are separate from the API client.

### Traffic flows and chart

The app builds a junction-style, directed graph from the latest download and/or
previously saved CSV files uploaded in the app. `Code_Herkomst` and
`Code_Bestemming` are preferred automatically when present; otherwise, common
origin and destination names are detected and can be changed manually. The
Meetlocatie, movement columns, value column, and time filters are grouped to
the right of the graph. The Meetlocatie filter can show one site or all sites.
The graph title identifies the selected value column and
whether it shows totals or an hourly average. The results table shows each
movement value plus incoming and outgoing totals per endpoint. Values in the
graph and table are rounded to one decimal place. The filter panel reports both
the number of rows included and excluded by the time filters.

For files with time-of-day data, a line chart also shows the filtered hourly
values. Choose separate series per movement or the total across movements, and
show each day, the average day, or the median day. Intervals within each
movement/hour are summed first; days are then averaged or compared by median.
Hours without observations remain gaps rather than being treated as zero.
Values are rounded to one decimal place.

When a date/time column (or a date and time column pair) is available, filter by
an inclusive date range, an inclusive hour range, all days, weekdays, weekends,
or selected weekdays. Hourly average first sums intervals for each movement
within each observed date/hour, then averages those hourly totals over the
filtered period. Explicit zero-count rows participate; hours with no source
rows are not assumed to be zero. The hourly-average option requires recognized
time-of-day data; total mode remains available for files without timestamps.

When both endpoint-coordinate columns are available (for example
`Coordinaten_Herkomst` and `Coordinaten_Bestemming`), those coordinates position
the graph nodes with north at the top. Otherwise, endpoint nodes are arranged
in a circle. OpenLR codes are not decoded. Existing observation CSVs with
`origin_id`, `destination_id`, and `result_value` are supported, as are raw
crossing files that include movement coordinates. Avoid selecting files with
overlapping time periods, as that would double-count traffic.

The **Kaart** view uses those endpoint coordinates to place the movements on a
map; movements without coordinates are omitted. Choose OpenStreetMap, GRB, or
the Flemish orthophoto as the background. By default, OpenStreetMap is shown in
light grayscale with low contrast, and map labels use clear black Arial text.
Movement values sit parallel to their lines on the right-hand side of travel;
arrowheads indicate direction. Origin/destination labels are offset outward
from their points, and lines render above the points. You can change the
background, color mode, and contrast in the graph filters. Map tiles are loaded
by the browser from the selected public map provider.

The Yunex downloader interface is Dutch and uses a compact, wide layout. The
project-level `.streamlit/config.toml` sets its smaller font and page padding.
