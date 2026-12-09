"""X-Weather (Vaisala Xweather) adapter: SKELETON, not implemented.

Commercial weather API: observed and forecast rain for a point.

Provides: rain_mm (observed hourly and hourly forecast).

Needed from the project owner before this can be written (CLAUDE.md iron rule 7):
- Base URL and the exact endpoint(s) for current/past rain and the hourly rain forecast.
- Authentication: method, and which environment variables hold the key(s)
  (add them to .env.example, never commit values).
- Request parameters: how to ask for a location or station, time range, units.
- Response format: a real sample response (saved as a test fixture), field names, units,
  time zone of timestamps, and the code used for a missing value.
- Station IDs (or coordinates) for the pilot tambons: this source is queried by location,
  so confirm whether the tambon centroid (from area.geom) is the right point.
- Rate limit and the terms of use (attribution, caching).
"""

# TODO: implement fetch() once the details above are confirmed; map every value onto the
# observation contract in app/services/ingestion/base.py and add a fixture-based test.

from app.services.ingestion.base import PendingAdapter


class XWeatherAdapter(PendingAdapter):
    __doc__ = __doc__  # the module docstring above: what is still needed

    name = "xweather"
