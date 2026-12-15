"""Routing and the privacy guard (architecture section 8.2)."""

import logging

import pytest

from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.modes import AIMode
from findback_backend.ai.privacy_guard import PrivacyViolation
from findback_backend.ai.providers.base import (
    AIBusyError,
    AIUnavailableError,
    CloudProvider,
    ProviderReply,
)
from findback_backend.ai.router import AIRouter
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Part, Sensitivity, TextPart
from findback_contracts.enums import InferenceSource
from tests.fakes.ai import CLOUD_MODEL, DOWN, LOCAL_MODEL, FakeCloud, FakeLocal, routers
from tests.fakes.clock import FakeClock

PUBLIC, PRIVATE = Sensitivity.PUBLIC, Sensitivity.PRIVATE
MARKER = "private-marker-text"
LOCAL, CLOUD = InferenceSource.LOCAL_SERVER, InferenceSource.CLOUD_GEMINI


def request(*sensitivities: Sensitivity) -> AIRequest:
    parts: tuple[Part, ...] = tuple(TextPart(MARKER, s) for s in sensitivities)
    return AIRequest("probe", "fixed instructions", parts, {})


@pytest.mark.parametrize("sensitivity", list(Sensitivity))
@pytest.mark.parametrize("answer", ["{}", DOWN, RuntimeError("x")])
def test_local_only_never_touches_the_cloud(sensitivity: Sensitivity, answer: object) -> None:
    cloud = FakeCloud()
    router = routers(FakeLocal(answer), cloud).for_mode(AIMode.LOCAL_ONLY)  # type: ignore[arg-type]
    if answer == "{}":
        assert router.generate(request(sensitivity)).source is LOCAL
    else:
        with pytest.raises(AIUnavailableError):
            router.generate(request(sensitivity))
    assert cloud.requests == []


def test_local_only_without_a_local_provider_is_unavailable() -> None:
    cloud = FakeCloud()
    with pytest.raises(AIUnavailableError, match="not_configured"):
        routers(None, cloud).for_mode(AIMode.LOCAL_ONLY).generate(request(PUBLIC))
    assert cloud.requests == []


def test_local_only_router_cannot_be_built_with_a_cloud_provider() -> None:
    cap = DailyCap(1, FakeClock())
    with pytest.raises(ValueError, match="must not have a cloud provider"):
        AIRouter(AIMode.LOCAL_ONLY, AICallPool(), cap, cloud=FakeCloud())


def test_cloud_provider_cannot_pose_as_the_local_one() -> None:
    cap = DailyCap(1, FakeClock())
    with pytest.raises(ValueError, match="must not take the local place"):
        AIRouter(AIMode.LOCAL_ONLY, AICallPool(), cap, local=FakeCloud())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("mode", "local_up", "cloud_up", "expected"),
    [
        (AIMode.PREFER_LOCAL, True, True, (LOCAL, LOCAL_MODEL)),
        (AIMode.PREFER_LOCAL, False, True, (CLOUD, CLOUD_MODEL)),
        (AIMode.PREFER_LOCAL, False, False, None),
        (AIMode.PREFER_CLOUD, True, True, (CLOUD, CLOUD_MODEL)),
        (AIMode.PREFER_CLOUD, True, False, (LOCAL, LOCAL_MODEL)),
        (AIMode.PREFER_CLOUD, False, False, None),
        (AIMode.CLOUD_ONLY, True, True, (CLOUD, CLOUD_MODEL)),
        (AIMode.CLOUD_ONLY, True, False, None),
    ],
)
def test_public_requests_follow_the_mode(
    mode: AIMode, local_up: bool, cloud_up: bool, expected: tuple[InferenceSource, str] | None
) -> None:
    router = routers(
        FakeLocal("{}" if local_up else DOWN), FakeCloud("{}" if cloud_up else DOWN)
    ).for_mode(mode)
    if expected is None:
        with pytest.raises(AIUnavailableError, match="down"):
            router.generate(request(PUBLIC, PUBLIC))
        return
    reply = router.generate(request(PUBLIC, PUBLIC))
    assert (reply.source, reply.model, reply.text) == (*expected, "{}")
    assert reply.latency_ms >= 0


def test_one_private_part_keeps_prefer_local_away_from_the_cloud() -> None:
    cloud = FakeCloud()
    with pytest.raises(AIUnavailableError, match="down"):
        routers(FakeLocal(DOWN), cloud).for_mode(AIMode.PREFER_LOCAL).generate(
            request(PUBLIC, PRIVATE)
        )
    assert cloud.requests == []


@pytest.mark.parametrize("mode", [AIMode.PREFER_CLOUD, AIMode.CLOUD_ONLY])
def test_cloud_modes_refuse_a_private_part_before_any_call(mode: AIMode) -> None:
    local, cloud = FakeLocal(), FakeCloud()
    with pytest.raises(PrivacyViolation) as caught:
        routers(local, cloud).for_mode(mode).generate(request(PUBLIC, PRIVATE))
    assert local.requests == cloud.requests == []
    assert MARKER not in str(caught.value)


@pytest.mark.parametrize(
    "part", [TextPart(MARKER, PRIVATE), ImagePart(b"jpeg", PRIVATE)], ids=["text", "image"]
)
def test_the_cloud_provider_guards_itself(part: Part) -> None:
    """Even a direct call, with no router in between."""
    cloud = FakeCloud()
    with pytest.raises(PrivacyViolation):
        cloud.generate(AIRequest("probe", "x", (TextPart("ok", PUBLIC), part), {}))
    assert cloud.requests == []


def test_a_privacy_violation_is_never_turned_into_a_fallback() -> None:
    """If routing were ever wrong, the guard's error must surface, not look like an outage."""
    with pytest.raises(PrivacyViolation):
        AICallPool().run(lambda: FakeCloud().generate(request(PRIVATE)))


def test_the_guarded_generate_cannot_be_replaced() -> None:
    with pytest.raises(TypeError, match="guarded generate"):

        class Unguarded(CloudProvider):
            def generate(self, request: AIRequest) -> ProviderReply:  # type: ignore[misc]
                return self._send(request)

            def _send(self, request: AIRequest) -> ProviderReply:
                return ProviderReply("", request.task)


def test_busy_slots_stop_the_request_at_once() -> None:
    cloud = FakeCloud()
    with pytest.raises(AIBusyError):
        routers(FakeLocal(AIBusyError()), cloud).for_mode(AIMode.PREFER_LOCAL).generate(
            request(PUBLIC)
        )
    assert cloud.requests == []


def test_the_daily_cap_stops_cloud_calls_but_not_local_ones() -> None:
    local, cloud = FakeLocal(), FakeCloud()
    ai = routers(local, cloud, cap=1)
    router = ai.for_mode(AIMode.PREFER_CLOUD)
    assert [router.generate(request(PUBLIC)).source for _ in range(3)] == [CLOUD, LOCAL, LOCAL]
    assert len(cloud.requests) == 1
    with pytest.raises(AIUnavailableError, match="daily_cap"):  # one cap for every router
        ai.for_mode(AIMode.CLOUD_ONLY).generate(request(PUBLIC))


def test_nothing_private_is_logged_or_shown(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    failing = FakeLocal(RuntimeError(f"boom {MARKER} key=secret-key"))
    asked = AIRequest(
        "probe", "fixed", (TextPart(MARKER, PRIVATE), ImagePart(MARKER.encode(), PRIVATE)), {}
    )
    with pytest.raises(AIUnavailableError) as caught:
        routers(failing).for_mode(AIMode.LOCAL_ONLY).generate(asked)
    shown = caplog.text + repr(asked) + repr(ProviderReply(MARKER, "m")) + str(caught.value)
    assert "ai task probe: LOCAL_SERVER failed (RuntimeError)" in caplog.text
    assert MARKER not in shown
    assert "secret-key" not in shown
    assert caught.value.__cause__ is None
