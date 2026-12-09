"""ThaiWater (Hydro-Informatics Institute) adapter: SKELETON, not implemented.

National water data portal: canal and river water levels, rain gauges.

Provides: canal_level_m (observed); possibly rain_mm (observed).

Needed from the project owner before this can be written (CLAUDE.md iron rule 7):
- Base URL and the exact endpoint(s) for water level (and rain gauge) readings.
- Authentication: method, and which environment variables hold the key(s)
  (add them to .env.example, never commit values).
- Request parameters: how to ask for a location or station, time range, units.
- Response format: a real sample response (saved as a test fixture), field names, units,
  time zone of timestamps, and the code used for a missing value.
- Station IDs (or coordinates) for the pilot tambons; area.canal_station_id will hold them.
- Rate limit and the terms of use (attribution, caching).
"""

# TODO: implement fetch() once the details above are confirmed; map every value onto the
# observation contract in app/services/ingestion/base.py and add a fixture-based test.

from app.services.ingestion.base import PendingAdapter


class ThaiWaterAdapter(PendingAdapter):
    __doc__ = __doc__  # the module docstring above: what is still needed

    name = "thaiwater"
