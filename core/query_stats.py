"""Fresh aggregate snapshots with one database round trip across several tables."""

from django.db.models import Count, Max, Value


def _aggregate_rows(querysets, *, timestamp_fields=None):
    queries = []
    for key, queryset in querysets.items():
        # Grouping by a constant produces one aggregate row, including empty
        # tables. Clear model ordering before building the UNION ALL.
        query = queryset.order_by().annotate(_snapshot_key=Value(key)).values("_snapshot_key")
        aggregates = {"_snapshot_count": Count("pk")}
        if timestamp_fields is not None:
            aggregates["_snapshot_latest"] = Max(timestamp_fields[key])
        queries.append(query.annotate(**aggregates).values_list("_snapshot_key", *aggregates))
    if not queries:
        return []
    return queries[0].union(*queries[1:], all=True) if len(queries) > 1 else queries[0]


def queryset_counts(querysets):
    """Count each filtered queryset without cross joins or caching live data."""
    counts = dict.fromkeys(querysets, 0)
    counts.update(_aggregate_rows(querysets))
    return counts


def queryset_summaries(sources):
    """Return count/latest for each named (queryset, timestamp_field) pair."""
    summaries = {key: {"count": 0, "latest": None} for key in sources}
    querysets = {key: source[0] for key, source in sources.items()}
    timestamps = {key: source[1] for key, source in sources.items()}
    for key, count, latest in _aggregate_rows(querysets, timestamp_fields=timestamps):
        summaries[key] = {"count": count, "latest": latest}
    return summaries
