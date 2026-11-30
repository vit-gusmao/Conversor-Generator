from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from sqlalchemy.orm import Session

from api.deps import resolve_user
from models.db import PublicUserRow, get_session_factory


def test_same_device_parallel_first_requests_resolve_to_one_user(monkeypatch):
    device_id = f"e2e-race-{uuid4().hex}"
    barrier = Barrier(2)
    original_add = Session.add

    def synchronized_add(session, instance, *_args, **_kwargs):
        if isinstance(instance, PublicUserRow) and instance.device_id == device_id:
            barrier.wait(timeout=10)
        return original_add(session, instance)

    monkeypatch.setattr(Session, "add", synchronized_add)
    factory = get_session_factory()

    def resolve_from_new_session():
        session = factory()
        try:
            return resolve_user(session, None, device_id)[0]
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        users = list(pool.map(lambda _index: resolve_from_new_session(), range(2)))

    assert users[0]["id"] == users[1]["id"]
    assert users[0]["is_anonymous"] is True

    other_session = factory()
    try:
        other_user, _ = resolve_user(other_session, None, f"other-{uuid4().hex}")
        other_session.commit()
    finally:
        other_session.close()
    assert other_user["id"] != users[0]["id"]
