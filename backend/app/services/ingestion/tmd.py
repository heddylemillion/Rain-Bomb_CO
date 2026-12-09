"""TMD (Thai Meteorological Department) adapter: SKELETON, not implemented.

Official Thai weather service: rain gauge observations and rain forecasts.

Provides: rain_mm (observed hourly and hourly forecast).

Needed from the project owner before this can be written (CLAUDE.md iron rule 7):
- Base URL and the exact endpoint(s) for rain observations and rain forecasts.
- Authentication: method, and which environment variables hold the key(s)
  (add them to .env.example, never commit values).
- Request parameters: how to ask for a location or station, time range, units.
- Response format: a real sample response (saved as a test fixture), field names, units,
  time zone of timestamps, and the code used for a missing value.
- Station IDs (or coordinates) for the pilot tambons: confirm whether to query by the
  tambon centroid (from area.geom) or by the nearest TMD station, and which station that is.
- Rate limit and the terms of use (attribution, caching).
"""

# TODO: implement fetch() once the details above are confirmed; map every value onto the
# observation contract in app/services/ingestion/base.py and add a fixture-based test.

from app.services.ingestion.base import PendingAdapter


class TmdAdapter(PendingAdapter):
    __doc__ = __doc__  # the module docstring above: what is still needed

    name = "tmd"
