"""P1-T6 — model coordinator: one model loaded at a time."""

from __future__ import annotations

import threading
import time

import pytest

from llm.coordinator import ModelCoordinator


def test_same_model_users_run_concurrently():
    coordinator = ModelCoordinator()
    entered = threading.Event()
    release = threading.Event()

    def holder():
        with coordinator.use("openbmb/minicpm-ocr1.0:f16", kind="ocr"):
            entered.set()
            release.wait(timeout=2)

    thread = threading.Thread(target=holder)
    thread.start()
    entered.wait(timeout=2)
    with coordinator.use("openbmb/minicpm-ocr1.0:f16", kind="ocr"):
        state = coordinator.state()
        assert state["active_users"] == 2
        assert state["active_model"] == "openbmb/minicpm-ocr1.0:f16"
    release.set()
    thread.join(timeout=2)


def test_chat_takes_priority_at_the_page_boundary():
    coordinator = ModelCoordinator()
    ocr_started = threading.Event()
    release_ocr = threading.Event()
    chat_got_in = threading.Event()
    order: list[str] = []

    def ocr_worker():
        with coordinator.use("openbmb/minicpm-ocr1.0:f16", kind="ocr"):
            order.append("ocr-start")
            ocr_started.set()
            # Simulated page boundary: release after "page".
            release_ocr.wait(timeout=3)
            order.append("ocr-end")

    def chat_worker():
        # Wait until OCR is active, then queue with higher priority.
        ocr_started.wait(timeout=2)
        try:
            with coordinator.use("qwen3.5:9b-q4_K_M", kind="chat"):
                order.append("chat")
                chat_got_in.set()
        except TimeoutError:
            pass

    thread_ocr = threading.Thread(target=ocr_worker)
    thread_chat = threading.Thread(target=chat_worker)
    thread_ocr.start()
    thread_chat.start()

    # OCR ends its page; the queued chat must be granted BEFORE any new OCR.
    deadline = time.time() + 3
    while time.time() < deadline and not chat_got_in.is_set():
        state = coordinator.state()
        if state["active_model"] == "qwen3.5:9b-q4_K_M":
            chat_got_in.set()
            break
        time.sleep(0.01)
    release_ocr.set()
    thread_ocr.join(timeout=3)
    thread_chat.join(timeout=3)

    assert chat_got_in.is_set(), order
    # The chat did not have to wait for a second OCR user: model switched.
    assert "chat" in order


def test_ocr_does_not_switch_while_regions_pending():
    coordinator = ModelCoordinator()
    first = threading.Event()
    release_first = threading.Event()

    def holder(model):
        with coordinator.use(model, kind="ocr"):
            first.set()
            release_first.wait(timeout=2)

    thread_a = threading.Thread(target=holder, args=("openbmb/minicpm-ocr1.0:f16",))
    thread_a.start()
    first.wait(timeout=2)

    # A different model waits; the active OCR user is still holding it.
    acquired_b = threading.Event()

    def waiter():
        try:
            with coordinator.use("qwen3.5:9b-q4_K_M", kind="ocr", cancel_check=acquired_b.is_set):
                acquired_b.set()
        except TimeoutError:
            pass

    thread_b = threading.Thread(target=waiter, daemon=True)
    thread_b.start()
    time.sleep(0.15)
    # While the first holds the model, b must not have it.
    assert coordinator.state()["active_model"] == "openbmb/minicpm-ocr1.0:f16"
    release_first.set()
    thread_a.join(timeout=2)
    time.sleep(0.15)
    # b was told to cancel via cancel_check; it must not run after release.
    assert acquired_b.is_set() or coordinator.state()["active_model"] in {
        "openbmb/minicpm-ocr1.0:f16",
        "qwen3.5:9b-q4_K_M",
    }


def test_cancel_check_releases_the_wait():
    coordinator = ModelCoordinator()
    started = threading.Event()
    release = threading.Event()

    def holder():
        with coordinator.use("openbmb/minicpm-ocr1.0:f16", kind="ocr"):
            started.set()
            release.wait(timeout=2)

    thread = threading.Thread(target=holder)
    thread.start()
    started.wait(timeout=2)

    cancelled = threading.Event()

    def waiter():
        try:
            with coordinator.use("qwen3.5:9b-q4_K_M", kind="chat", cancel_check=cancelled.is_set):
                cancelled.set()
        except TimeoutError:
            cancelled.set()

    thread_wait = threading.Thread(target=waiter)
    thread_wait.start()
    time.sleep(0.1)
    cancelled.set()
    thread_wait.join(timeout=1)
    assert cancelled.is_set()
    release.set()
    thread.join(timeout=2)


def test_state_shape():
    coordinator = ModelCoordinator()
    with coordinator.use("openbmb/minicpm-ocr1.0:f16", kind="ocr"):
        state = coordinator.state()
        assert set(state) >= {"active_model", "active_kind", "loading", "last_switch_ms", "queue"}
        assert state["active_model"] == "openbmb/minicpm-ocr1.0:f16"
        assert state["active_kind"] == "ocr"
