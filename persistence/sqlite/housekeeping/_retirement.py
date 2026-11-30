"""The reclaim of aged-out deletion tombstones and the compaction of day-old automated turn results the prune runs
inside its deleting transaction, module functions on the open connection. The deletion fence itself is the conversation store's (``conversation._store.retirement``)."""

from __future__ import annotations

import json
import time

from ..conversation._store.retirement import RETIRED_PREFIX, _compact_result
from ..conversation._store.terminal import ADMISSION_PREFIX, RESULT_PREFIX, WORKER_PREFIX, identity_key
from ..gateway._routes import _EXPIRED, RETRY_HORIZON_S, ROUTE_FENCE_PREFIX, _reclaim_expired

__all__ = ["SETTLED_RESULT_HORIZON_S", "compact_settled_results", "prune_retired_tombstones"]


SETTLED_RESULT_HORIZON_S = 86400


# Automated sources only: interactive and API sessions keep their result copies until deleted.
_COMPACTED_SOURCES = ('oneshot', 'cron', 'subagent')


def prune_retired_tombstones(conn, older_than=RETRY_HORIZON_S):
    """Reclaim deletion tombstones retired more than *older_than* seconds ago: the terminal admission
    with its identity pointer and compacted result, terminal workers and a sweep's (``expires``)
    retired-session marker or shared routing fence. A user delete's marker is the deletion fence itself and is never
    reclaimed: it holds only ``retired_at``, and without it a deleted id could be recreated,
    re-admitted or reissued as a Bot Chat generation.
    Tombstones written before ``retired_at`` existed are stamped now and age from this pass."""
    prefixes = (ADMISSION_PREFIX, WORKER_PREFIX)
    now = time.time()
    for prefix in prefixes:
        conn.execute("UPDATE state_meta SET value=json_set(value, '$.retired_at', ?) WHERE key GLOB ? "
                     "AND json_valid(value) AND json_extract(value, '$.retired_at') IS NULL", (now, prefix + '*'))
    cutoff = now - older_than
    for key, raw in conn.execute(f'SELECT key,value FROM state_meta WHERE key GLOB ? AND {_EXPIRED}',
                                 (ADMISSION_PREFIX + '*', cutoff)).fetchall():
        row = json.loads(raw)
        conn.execute('DELETE FROM state_meta WHERE key IN (?,?,?)', (key, RESULT_PREFIX + row['admission_id'],
                     identity_key(row['principal_id'], row['target_session_id'], row['request_id'])))
    conn.execute(f'DELETE FROM state_meta WHERE key GLOB ? AND {_EXPIRED}', (WORKER_PREFIX + '*', cutoff))
    for prefix in (RETIRED_PREFIX, ROUTE_FENCE_PREFIX):
        _reclaim_expired(conn, prefix, cutoff)


def compact_settled_results(conn, older_than=SETTLED_RESULT_HORIZON_S, *, now=None):
    """Drop the transcript copies from the stored results of settled turns on automated sessions that
    ended more than *older_than* seconds ago, and keep each exact-retry outcome (final response, flags,
    usage). This is the compaction a deleted session's receipts get, applied before the delete: without
    it a one-shot campaign keeps every turn's tool transcript in state_meta until its sessions age out.
    The messages table still holds the transcript. Compression snapshots stay whole. Returns the count."""
    cutoff = (time.time() if now is None else now) - older_than
    sources = ','.join('?' for _ in _COMPACTED_SOURCES)
    ids = [row[0] for row in conn.execute(
        "SELECT a.admission_id FROM session_admissions a JOIN sessions s ON s.id = a.target_session_id "
        "JOIN state_meta m ON m.key = ? || a.admission_id "
        f"WHERE a.status = 'terminal' AND s.ended_at IS NOT NULL AND s.ended_at < ? AND s.source IN ({sources}) "
        "AND json_valid(m.value) AND json_type(m.value, '$.result.messages') = 'array' "
        "AND json_array_length(m.value, '$.result.messages') > 0 "
        "AND COALESCE(json_extract(m.value, '$.result._compressed'), 0) = 0",
        (RESULT_PREFIX, cutoff, *_COMPACTED_SOURCES)).fetchall()]
    for admission_id in ids:
        _compact_result(conn, admission_id)
    return len(ids)
