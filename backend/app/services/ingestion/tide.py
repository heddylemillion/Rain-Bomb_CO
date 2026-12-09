"""Tide (Hydrographic Department, Royal Thai Navy) adapter: SKELETON, not implemented.

Official tide predictions for Thai coastal stations.

Provides: tide_m (hourly forecast) and tide_pctile (hourly forecast; needs a year of
predictions per station to compute the percentile).

Needed from the project owner before this can be written (CLAUDE.md iron rule 7):
- Base URL and the exact endpoint(s) for hourly tide predictions (and a full year of them
  for the percentile).
- Authentication: method, and which environment variables hold the key(s)
  (add them to .env.example, never commit values).
- Request parameters: how to ask for a location or station, time range, units.
- Response format: a real sample response (saved as a test fixture), field names, units,
  time zone of timestamps, and the code used for a missing value.
- Station IDs (or coordinates) for the pilot tambons; area.tide_station_id will hold them.
- Rate limit and the terms of use (attribution, caching).
"""

# TODO: implement fetch() once the details above are confirmed; map every value onto the
# observation contract in app/services/ingestion/base.py and add a fixture-based test.

from app.services.ingestion.base import PendingAdapter


class TideAdapter(PendingAdapter):
    __doc__ = __doc__  # the module docstring above: what is still needed

    name = "tide"
