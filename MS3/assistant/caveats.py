"""Data caveats that must appear in the answer itself, not only in the trace.

They are added by code after the model's answer (and after the fallback reading),
so a model can never leave them out or reword them wrongly.
"""

PIT_LANE = ('Note: these times are the total time in the pit lane, from entry to exit. They are not the stationary '
            'tyre-change time (usually only 2-3 seconds), which is not in the knowledge graph.')
SPRINT = ('Note: these points are Grand Prix points only. Sprint race points (awarded from 2021) are not in the '
          'knowledge graph, so totals from 2021 on can be lower than the official standings.')
QUALIFYING = ('Note: qualifying data is missing or incomplete before 2003, and Q3 only exists from 2006, '
              'so counts for earlier seasons can be too low.')
EARLY_SEASONS = ('Note: seasons up to 1960 come straight from the original records, which include shared drives '
                 'and the Indianapolis 500, so early counts can differ from other sources.')

POINTS_TEMPLATES = {'driver_season_stats', 'constructor_season_stats'}
PIT_TEMPLATES = {'race_fastest_pit_stops', 'race_pit_stop_summary'}


def caveats_for(template, params, rows=None):
    """The notes that apply to this template with these parameters.

    When the rows say which seasons they really cover (first_season / last_season),
    those are used: Michael Schumacher's "career" is 1991-2012, so it needs neither
    the sprint note nor the early-seasons note, even though the query asked 1950-2024.
    """
    notes = []
    year_from = params.get('year_from', params.get('year'))
    year_to = params.get('year_to', params.get('year'))
    if rows and rows[0].get('first_season') is not None:
        year_from = min(r['first_season'] for r in rows)
        year_to = max(r['last_season'] for r in rows)

    if template in PIT_TEMPLATES:
        notes.append(PIT_LANE)
    if template in POINTS_TEMPLATES and year_to is not None and year_to >= 2021:
        notes.append(SPRINT)
    if template == 'driver_qualifying' and year_from is not None and year_from < 2006:
        notes.append(QUALIFYING)
    if year_from is not None and year_from <= 1960 and template not in PIT_TEMPLATES:
        notes.append(EARLY_SEASONS)
    return notes
