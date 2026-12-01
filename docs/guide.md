# Using Runmap

Runmap uses one map with a compact **Plan run** panel, independent **Map layers**
controls, a shared **Run settings** view in the planning panel, and a **Map settings** dialog.
The planner and Distance from start share the home/start location and routing
policies. Changing routing inputs marks an
existing run out of date. Map appearance changes affect presentation only.

To plan a run, choose a mode and endpoints, adjust Run settings, then Generate.
See [Plan run](#plan-run) for the workflow, [Map layers](#map-layers) for independent
exploration, and [presets](#preference-presets) for saving settings. Data coverage
and missing-source behavior are described under [prepared coverage](#prepared-coverage).

## Map layers

The Map layers panel has separate switches for **Background gradient**, **Path
gradient**, and **Distance from start**. They can be displayed together and remain
available while planning a run. Background gradient starts on; the other two
layers start off. Expand a layer heading to access its options. On narrow
screens, the Map layers panel starts collapsed.

Background gradient colors terrain slope using fixed 40 m smoothing. Its options
include background opacity, initially 75%, and Highlight flat paths. Terrain
colors are softened while distance shading is on.

Path gradient colors prepared path intervals by absolute along-path grade.
Elevation exploration is available for complete planned routes. Individual path
segments no longer open an inspection panel.

**Highlight flat paths**, under Background gradient, emphasizes measured stretches
of at least 50 m within one graph segment. The maximum absolute-grade threshold
starts at 3%, ranges from 1–10% in 0.5% steps, and applies in either direction.
Missing measurements, bridges, tunnels, stairs, and gaps break stretches. Highlighting affects display
only; it does not remove hill connections or change routing costs. It is active
while Background gradient is on, independently of the Path gradient switch.

### Distance from start

Turn on Distance from start. If no start exists, selection begins automatically;
otherwise it uses the shared start. Its options include Set start on map and
Clear start. Snapping chooses the nearest eligible prepared segment.
The connector shows the snap offset, not a
validated access path.

The budget defaults to **3 km of forward network distance**. Return distance is
excluded, and a return connection is not guaranteed. Under Advanced options,
choose Grid or Filtered triangulation to display filled 0.5 km distance bands
over the basemap; the final band can be shorter. The method selector reports
generation time.

The bands interpolate shortest legal outward distances sampled along the network.
Filled ground between paths is approximate and does not establish that it can be
traversed. Both methods clip to prepared coverage but have no water or barrier
polygons. Unfilled areas do not establish why distance is unavailable.
See [distance shells](distance-shells.md) for approximation and method details.

Distance shading can appear with path-gradient colors and flat-path highlights.
Clearing the start removes distance shading and updates the planner's shared
start; the other layer switches keep their settings. Shell display requires a
prepared SQLite network and matching numeric routing artifact. Datasets without numeric routing retain gradient
display and route elevation, with the distance control disabled.

## Plan run

For round trips, choose the start, then choose a turnaround directly on the map.
**Choose on map** is the default. Select **Estimate** to focus **Loop length (km)**:
enter a distance and wait
for the region, then select a turnaround directly on the map. Choose on map
starts selection immediately. Dark teal means an estimated distance within
±5% of the target; the lighter fringe shows empirical prediction uncertainty.
Adjust Loop width to update
the region, then choose a turnaround and generate the run normally. This estimate
uses network access restrictions and a fitted cubic width allowance; hill detours
are not estimated. Actual run lengths may differ. See
[turnaround shading](distance-shells.md#estimated-turnaround-region) for limits.

Choose **Off / One way / Round trip / loop** in the Plan run heading. Off is the
initial selection. Either planning choice reveals endpoint controls and Generate
run in the panel footer. **Run settings** in the Plan run heading replaces the
left planning panel with shared preferences and path policy for both modes.
Its heading and **Back to plan** button stay visible while settings scroll.
Changes apply immediately; **Back to plan** returns to endpoints and Generate
run. Escape also returns to planning when focus is in settings, after dismissing
any open help popup or preset name form. The map remains interactive.
On phones, settings use the same bottom planning panel.

1. Choose a Start if the shared start is not already selected. For One way,
   destination selection starts automatically. For round trips, choose the
   turnaround method described above. Choose a distinct second point.
   Drag either marker to adjust it.
2. For round trips, open Run settings to choose Orientation and adjust Loop width
   with the slider, or adjust width on the map
   by dragging the midpoint circle edge or handle. The centre stays at the
   endpoint midpoint. One-way planning hides these controls.
3. In Run settings, adjust Avoid hills and surroundings preferences where supported,
   then select Back to plan and Generate run. Generate again
   after moving endpoints or changing routing settings.
4. The floating **Your run** card at the lower right shows the selected route's
   distance beside the title and direction underneath, independently of the
   settings panel. Compact actions offer **Fit**, **Elevation**, **GPX**, and
   **Suunto** when configured. They share one row where space permits and wrap
   on narrow screens. Elevation toggles the plot above the distance and actions;
   accessible labels and tooltips describe each action. Touch controls retain
   larger targets.
   On phones, the card sits above the settings sheet
   and replaces the map legend while visible.
   Use Fit to frame the route with space for the card.
   Details help shows the destination distance for one-way routes;
   round-trip details include outbound/return distances, repetition, and shape
   diagnostics. Click the route or select **Elevation** to open its profile.
   Cancel stops waiting and requests server cancellation. The server checks for
   disconnection and stops cooperatively; its deadline also bounds work.

Use **GPX** in the results card to download the displayed route as a
GPX 1.1 track. The track follows the shown travel direction, including both legs
of round trips and repeated stretches, with the shared turnaround point included
once. One-way tracks end at the destination. The filename includes the route
direction/type and distance. Export happens in the browser after a
route profile request to include smoothed ground elevation in metres at sampled
track points. Points without elevation data omit elevation; bridges and tunnels
use ground height. Timestamps and turn-by-turn instructions are not included.
If loading elevation fails, export reports an error so you can retry.
If settings have changed since planning,
export still downloads the displayed route; generate again to apply new settings.

One way finds one legal directed path to the destination, minimizing distance
plus enabled route preferences. It can succeed where no legal return exists.
Round-trip shape settings have no effect on a one-way route.

Round trips return to the start. Nonzero Loop width produces up to two candidates
using opposite side preferences around the midpoint; Orientation chooses the
candidate displayed. Centre, side, and reuse preferences are soft: crossing the
centre, retracing, and equivalent candidates remain possible. Increasing width
does not guarantee a longer run or enclosure of the midpoint. Zero width still
plans a round trip, disabling shape penalties while keeping supported avoidance preferences active;
both Orientation choices show the single candidate.
Loop planning uses approximate optimization to keep searches responsive; it does
not guarantee the minimum possible preference cost.
The Distance from start budget does not constrain either planner type.
Numeric planning loads a circular area around the endpoint midpoint, initially
with radius 1.1 times endpoint separation. When needed, it grows the radius by
1.5× and shifts toward the reached search boundary while retaining the previous
area. Prepared
routing data is retained between edits with a default 1 GiB budget per API
process. See [loaded-area limits](reference/api.md#bounded-search-areas).
If planning reaches a limit, the status identifies region size, path count,
memory, or expansion attempts. Reduce loop width or move the endpoints closer;
one-way routes suggest closer endpoints.

Changing route type retains endpoints and loop settings, cancels pending browser
requests, and clears the previous result. Switching Off hides controls and editing
markers while keeping the last generated route visible. Returning to the same
type retains its result; changed routing inputs are marked out of date. Clear
resets the run and shared start. Map layers retain their settings throughout.
Endpoint and distance-start selection take priority over route inspection.

### Send a route to Suunto

When the [local Suunto integration](development/suunto.md#local-suunto-integration) is
configured, **Suunto** opens a dialog for the displayed route. Edit the
name, choose **Use on watch** (enabled by default), and select **Send**. It shares
GPX export's elevation preparation and captures the selected route when the
dialog opens. Changing planner settings does not regenerate that route.

**Selected for watch sync** confirms account-side selection. Sync the Suunto app
to transfer the route to the watch. Physical delivery is not observable in Runmap.
The user confirmed the Runmap workflow and successful watch sync on 2026-11-11.
The importer uses an unofficial API; its separate evidence confirms sync on a
Suunto Vertical. Broader watch support and elevation display still need acceptance.

The dialog remembers the latest operation ID locally. Reopen it and use
**Check status** after a lost response or restart. After a confirmed successful
export (watch selection, or creation when **Use on watch** was off), reopening
starts a new export with an editable name for the displayed route. Pending
exports keep the name locked; **Start new export** unlocks it for another export.
**Retry watch selection**
uses the existing route without creating another. If creation is unconfirmed,
check the Suunto library before **Start new export**; creation is never retried
automatically. Earlier receipts remain on the server even after starting a new
export. At most 10,000 points and 2 MiB of GPX are accepted, without automatic
geometry simplification. Turn instructions are not included.

### Traffic-light avoidance

**Avoid traffic lights** offers Off, Low, and High when a matching signal sidecar
is prepared. Low adds 60 equivalent metres per recognized crossing passage;
High adds 180. These initial weights allow a finite detour and still return a
route when lights are unavoidable. Other routing preferences also affect that
tradeoff. The preference stays active at zero loop width and in one-way mode.

Route details distinguish mapped passages from uncertain candidate passages.
Both receive the selected penalty. Repeated crossings count again; merely
touching a charging boundary or turning back on it does not count. Missing mapping
can hide lights, and mapped stages do not establish actual waiting times.
The environment **Avoid traffic** preference remains independent.
To inspect the source data, open the main map's **Environment** section and enable
**Traffic lights** with the Environment switch On. At street zoom levels, red
points show mapped pedestrian signals and amber points show other or uncertain
signals. Select or hover for a source-info popup; the question-mark popup explains
the legend and limitations. This layer works independently of
the route preference and raster environment layers; points do not count waits.
See [evidence and attribution limits](traffic-light-avoidance.md).

### Route elevation

Click the selected route, or use **Elevation** while planning is enabled.
The chart shows sampled smoothed ground elevation in metres against cumulative
route distance. Round trips include both legs and mark the turnaround. Repeated
stretches appear each time they are travelled. Hover over the chart or focus the
distance slider and use arrow keys to locate a sample on the map and read its
elevation and signed grade. Close or Escape dismisses the panel.

The profile shows estimated ascent/descent and elevation coverage independently
of Avoid hills. The info button beside Route elevation explains smoothing,
gaps, and terrain uncertainty. Missing heights break the line and make totals incomplete;
later samples retain their absolute heights. Dashed purple sections flag uncertain
terrain, including bridges, tunnels, stairs, and pedestrian-area perimeters.
Ground elevations may differ from the actual path, particularly on structures.
Profile totals come from sampled heights and can differ from the gradient-based
hill-avoidance diagnostics. Profiles load on demand and clear when route inputs,
orientation, or planning mode change. A displayed route with previous settings
can still be inspected explicitly.

Existing elevation installations need their height tiles prepared once; see
[Prepare elevation](development/data-preparation.md#prepare-elevation). Missing tiles show gaps
or an unavailable message. Route planning still works.

Avoid hills offers **Off / Low / High** when prepared measurements are available.
It penalizes terrain-derived excess effort, with an additional preference for
gentler climbs. Flat ground and moderate descents add no hill penalty. Missing,
bridge, and tunnel measurements use a conservative fallback reported separately.
The weights and formula are in the [routing reference](reference/routing-mathematics.md).
Traffic-light avoidance is described above. Separate legacy busy-road and
greenery controls remain unavailable; use the delivered environment preferences
for mapped surroundings.

The summary shows actual route distance; round-trip details include repeated distance.
Hill-enabled results include estimated ascent/descent and terrain coverage;
Off results leave terrain observations unavailable. A retraced route is labeled
“Out and back”. Completed candidates can survive the second candidate's
deadline expiry. Running time, fixed target distance, editable waypoints, retained
sections are not available.

## Shared settings and coverage

Open **Run settings** from the Plan run heading, including when planning is Off.
**Paths & routing** offers all prepared candidates or **Paved & maintained paths**.
The latter accepts explicit paved/gravel surfaces, wooden surfaces (including
short bridges), and pedestrian-accessible `highway=cycleway` ways with
`surface=unpaved` or missing surface tags. These are suitability candidates,
not verified maintenance. Explicit dirt, ground, mud, and other unaccepted
surface values remain excluded even on cycleways. A missing surface or `unpaved`
alone does not qualify a `footway`, `path`, or `track`. Material classifications retain
their original meaning: missing surfaces remain “unknown”, and accepted
`unpaved` and `wood` remain “other”. Ski-route tags do not grant eligibility.
The exact material allowlist is in the
[prepared-data reference](reference/prepared-data.md#published-graph-and-measurements).
Stairs are avoided by default. Access, pedestrian direction, and
prepared route boundaries govern eligibility for
snapping, exploration, and planning. Display filters cannot restore paths rejected
during import. The default snap radius is 50 m, configurable up to 200 m under
Endpoint snapping.

Open **Settings** from the map legend for **Map appearance**, which contains
Elevation contours and Hide building-access dead ends.
The latter hides conservatively identified building-access dead ends.
This affects colored geometry only: legal snapping and routing still use those
branches. The separate basemap may continue to show them faintly.

### Preference presets

In **Run settings**, selecting a saved preset applies it immediately. Choose
**New preset** to reveal the name field, then **Save preset** to keep the current
route preferences, allowed surfaces, stair policy, endpoint snap radius, loop
width, and orientation. Enter saves the new preset; Cancel or Escape in the name
field dismisses naming without changing settings. Duplicate names are rejected.

Editing a selected preset shows **Unsaved changes** and enables **Save changes**.
Saving updates that preset without asking for a name. Edits do not automatically
overwrite saved presets. **Delete** removes the selected preset while keeping
current settings. **Custom settings** means no saved preset is selected.

Both search modes use the same settings. Loop width and orientation apply only
to round trips and remain stored when using One way. Presets exclude endpoints,
search mode, target loop length, and map appearance. Loading a preset updates
shared path exploration and marks affected existing runs out of date; generate
again to apply route changes. Orientation can select an existing candidate.
Unavailable preferences fall back to Off with a status message; the saved preset
stays unchanged until explicitly updated.

Presets persist across visits in this browser's local storage for the current
site address. They require no account or backend storage and do not sync between
browsers or devices. Clearing site data removes them. Select a preset after reopening to apply it; reopening alone does not restore
a saved preset. Storage failures leave
manual settings usable and report an actionable status.

### Prepared coverage

The terrain region and default capital-area path dataset use the same
40 × 40 km square near Leppävaara, with a visible path coverage boundary.
This is a terrain-aligned footprint rather than complete municipal coverage.
The smaller Leppävaara/Kilo dataset remains available as an optional backend
configuration. Panning does not download more analysis data. Outside the
prepared network, basemap paths are context.
Missing path artifacts leave the terrain map available; corrupt artifacts report
a failed path service. Missing connections mean no connection in prepared data,
not proof that none exists on the ground.

Terrain background opacity does not change prepared path measurements. Other
background smoothing values are available through the terrain API.
Source-elevation contours occur every 5 m, with 25 m contours emphasized;
they show terrain shape but have no elevation labels to resolve uphill sign.
Path-gradient tiles appear from zoom 13 through 16 and overzoom thereafter;
coarse colors summarize intervals.

Distance exploration offers visible **Distance from start**, **Extra travel (distance)**, and **Extra travel (%)**
choices. Extra travel highlights detours around obstacles within the distance budget; see
[distance shells](distance-shells.md).

Grid distance contours use Light smoothing by default. Advanced options offers
Off, Light, or Strong contour smoothing; network distances stay unchanged.

### Environment layers in the routing map

Use the **Environment** switch under **Map layers** to show greenery. Expand its
row to choose water proximity, traffic exposure, wetlands, or coverage and adjust
each layer's opacity. The switch starts Off; greenery is the first layer shown
when you turn it on. The four scores share a 0–1 legend and start at 50% opacity.
They render below roads, paths, labels, and route overlays and
can be combined with terrain and distance layers. Enabling them does not alter
route costs. Traffic is an uncalibrated dominant-road proxy; wetland presence
does not establish path wetness.

An optional prepared segment join records these fields along physical paths.
Both routers can score its intervals with explicit programmatic weights,
and the public controls expose environment preferences when a validated join is configured.

Enable **Coverage and limited context** to distinguish prepared cells (gray)
from areas without data (transparent). Amber stripes mark limited computational
or road context. Zero-score cells are also transparent in score layers; no
mapped evidence does not establish real-world absence. Mapping completeness is
unverified throughout. A loading error is reported in the Environment panel.

The main map reads the prepared regional bundle over the existing
40 × 40 km Helsinki capital-area footprint. It does not require downloading the
pilot's entire source geometry or preview images. If no completed regional bundle
exists, the panel reports that layers are unavailable. See
[regional setup](development/environment.md#capital-area-environment-layers).

Environment routing controls: `environment_greenery`, `environment_water`,
`environment_traffic`, and `environment_wetland` accept Off/Low/High. Traffic uses
0/0.25/4.0 dimensionless weights (`environment-traffic-levels-v2`); other fields
use 0/0.25/1.0 (`environment-levels-v1`). At exposure 0.3, traffic High adds 120
equivalent metres per 100 graph metres, versus 30 at the previous weight.
The stronger setting remains provisional pending saved-route calibration. Controls are
capability gated on the configured native environment join and default to Off.
The run headline shows running distance. Details show routing penalties for enabled
preferences using the settings saved with the result. Missing mapped context is
reported only when present; penalties do not add to running distance.
Regional calibration and latency acceptance remain outstanding.

Environment routing penalties appear in the run details tooltip on separate rows in equivalent
kilometres (`eq km`), with the preference strength beside each field. These
values express routing costs and do not increase the displayed running distance.

Environment preferences use compact Off/Low/High sliders alongside Avoid hills.

The local runner accepted environment route planning and the preference UI on
2026-11-06 and reported improved routing with traffic High=4.0 on 2026-11-08.
Recorded calibration and performance benchmarks remain separate
follow-up validation in the [roadmap](roadmap.md).

## Developer inspection

The optional [environment inspector](reference/environment-inspection.md) displays
pilot source geometry and experimental rasters at `/environment.html`. It requires
separate pilot data; the main map uses regional tiles and routing preferences.

<a id="environment-source-inspection"></a>
<a id="environment-data-inspector-developer-tool"></a>
<a id="experimental-environment-rasters"></a>

See [inspector usage and model interpretation](reference/environment-inspection.md).
