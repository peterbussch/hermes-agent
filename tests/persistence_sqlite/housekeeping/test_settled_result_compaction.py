"""A prune pass drops the transcript copies from day-old automated turn results and keeps the exact-retry outcome."""
import time

import pytest

from persistence.sqlite.authority._admission_owner import admission_result
from persistence.sqlite.authority._admission_store import admit_session_input, claim_session_input, settle_session_input
from persistence.sqlite.authority._runtime_ends import begin_runtime_epoch
from persistence.sqlite.conversation._store.sessions import create_session
from persistence.sqlite.housekeeping._retirement import compact_settled_results
from tests.contracts._scopes import MEDIA_ROOT

TURN = [{'role': 'user', 'content': 'go'}, {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 't'}]},
        {'role': 'tool', 'content': 'x' * 4096}, {'role': 'assistant', 'content': 'done'}]


@pytest.fixture
def db(backend, scope_a):
    return backend.open(scope_a).holder()


def _settled(db, epoch, sid, *, source='oneshot', ended_ago=2 * 86400, compressed=False):
    create_session(db, sid, source=source)
    accepted, _ = admit_session_input(db, epoch=epoch, principal_id='human', session_id=sid,
                                      request_id='r-' + sid, payload={'text': 'go'})
    claim = claim_session_input(db, epoch=epoch, session_id=sid)
    value = {'final_response': 'done', 'messages': list(TURN), 'current_turn_user_idx': 0}
    if compressed:
        value['_compressed'] = True
    settle_session_input(db, epoch=epoch, admission_id=accepted['admission_id'], generation=claim['generation'],
                         outcome='completed', result={'result': value, 'usage': {'input_tokens': 3}})
    if ended_ago is not None:
        stamp = time.time() - ended_ago
        db._execute_write(lambda c: c.execute('UPDATE sessions SET ended_at=? WHERE id=?', (stamp, sid)))
    return accepted['admission_id']


def _messages(db, admission_id):
    return admission_result(db, admission_id)[1]['result']['messages']


def test_prune_compacts_day_old_automated_results_only(db):
    epoch = begin_runtime_epoch(db, instance_id='owner')
    old = _settled(db, epoch, 'old')
    cron = _settled(db, epoch, 'cron', source='cron')
    keep = {
        'recent': _settled(db, epoch, 'recent', ended_ago=3600),
        'open': _settled(db, epoch, 'open', ended_ago=None),
        'interactive': _settled(db, epoch, 'interactive', source='cli'),
        'compressed': _settled(db, epoch, 'compressed', compressed=True),
    }
    before = {name: _messages(db, aid) for name, aid in keep.items()}
    assert all(before.values()) and _messages(db, old)

    assert db._execute_write(lambda conn: compact_settled_results(conn)) == 2

    for aid in (old, cron):
        row, saved = admission_result(db, aid)
        assert row['status'] == 'terminal' and saved['result']['messages'] == []
        assert saved['result']['final_response'] == 'done' and saved['usage'] == {'input_tokens': 3}
        assert '_stored' not in saved
    assert {name: _messages(db, aid) for name, aid in keep.items()} == before
    assert db._execute_write(lambda conn: compact_settled_results(conn)) == 0


def test_prune_sessions_runs_the_compaction(backend, scope_a):
    store = backend.open(scope_a)
    db = store.holder()
    epoch = begin_runtime_epoch(db, instance_id='owner')
    aid = _settled(db, epoch, 'old')
    assert store.maintenance.prune_sessions(older_than_days=90, media_root=MEDIA_ROOT).count == 0
    assert _messages(db, aid) == []
