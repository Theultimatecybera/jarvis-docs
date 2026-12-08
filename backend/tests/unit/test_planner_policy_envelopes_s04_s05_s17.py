"""Unit tests for RFC 8785 JCS, Ed25519 envelopes, ToolRegistry, Planner (S-04), Policy (S-05)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from jarvis.ai.providers.base import AICompletionResult, AIProvider, AIStreamChunk, ChatMessage
from jarvis.config import Settings
from jarvis.database.models import Device, ToolPermission
from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.planner import TaskPlanner
from jarvis.permissions.policy import evaluate_policy
from jarvis.security.envelopes import (
    ServerKeyset,
    validate_ed25519_public_key,
    verify_canonical_signature,
)
from jarvis.security.rfc8785 import canonicalize_json, compute_args_hash
from jarvis.tools.registry import ToolRegistry, ToolSpec


class _FixedAIProvider(AIProvider):
    provider_name = "fixed-test"
    model_name = "fixed-v1"

    def __init__(self, output: str) -> None:
        self._output = output

    async def stream_chat(self, messages: list[ChatMessage], *, preferred_language: str = "auto"):  # type: ignore[override]
        yield AIStreamChunk(delta=self._output, done=True)

    async def complete_chat(
        self, messages: list[ChatMessage], *, preferred_language: str = "auto"
    ) -> AICompletionResult:
        return AICompletionResult(
            provider=self.provider_name,
            model=self.model_name,
            content=self._output,
            input_units=1,
            output_units=1,
            estimated_cost=Decimal("0"),
        )


def test_rfc8785_and_ed25519_envelope_signing_and_tamper_detection() -> None:
    a = {"b": 2, "a": 1, "nested": {"z": True, "a": [1.0, -0.0, "hi"]}}
    b = {"nested": {"a": [1, 0, "hi"], "z": True}, "a": 1, "b": 2}
    assert canonicalize_json(a) == '{"a":1,"b":2,"nested":{"a":[1,0,"hi"],"z":true}}'
    assert compute_args_hash(a) == compute_args_hash(b)

    cfg = Settings(_env_file=None, APP_ENV="local")
    keyset = ServerKeyset.from_settings(cfg)
    env = keyset.sign_envelope(
        {
            "v": 1,
            "type": "tool.invoke",
            "tool": "app.launch",
            "args": {"app_id": "notepad"},
            "args_hash": compute_args_hash({"app_id": "notepad"}),
            "nonce": "nonce123456",
        }
    )
    assert verify_canonical_signature(env, env["sig"], keyset.public_key_b64) is True

    tampered = dict(env)
    tampered["args"] = {"app_id": "cmd.exe"}
    assert verify_canonical_signature(tampered, env["sig"], keyset.public_key_b64) is False

    # Validate device Ed25519 key helper
    dev_priv = Ed25519PrivateKey.generate()
    pub_raw = dev_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    norm_b64, fp = validate_ed25519_public_key(base64.urlsafe_b64encode(pub_raw).decode("ascii"))
    assert fp.startswith("sha256:")
    assert len(norm_b64) > 30


def test_bidirectional_cross_verification_between_backend_and_bridge(tmp_path: Path) -> None:
    """Cross-test: ServerKeyset <-> BridgeVerifier and Bridge sign <-> Backend verify."""
    import sys
    from datetime import timedelta

    bridge_root = Path(__file__).resolve().parents[3] / "bridge"
    if str(bridge_root) not in sys.path:
        sys.path.insert(0, str(bridge_root))

    from jarvis_bridge.crypto import generate_keypair, sign_canonical_frame
    from jarvis_bridge.nonce_store import SqliteNonceStore
    from jarvis_bridge.verifier import BridgeEnvelopeVerifier

    from jarvis.security.envelopes import verify_raw_signature

    cfg = Settings(_env_file=None, APP_ENV="local")
    keyset = ServerKeyset.from_settings(cfg)
    nonce_store = SqliteNonceStore(tmp_path / "cross_nonces.db")
    verifier = BridgeEnvelopeVerifier(
        device_id="dev-cross-1",
        server_public_key_b64=keyset.public_key_b64,
        nonce_store=nonce_store,
    )
    now = datetime.now(UTC)
    signed_by_backend = keyset.sign_envelope(
        {
            "v": 1,
            "type": "tool.invoke",
            "task_id": "t-cross",
            "step_id": "s-cross",
            "approval_id": "a-cross",
            "tool": "app.launch",
            "tool_version": "1.0.0",
            "args": {"app_id": "calc"},
            "args_hash": compute_args_hash({"app_id": "calc"}),
            "device_id": "dev-cross-1",
            "nonce": "cross-nonce-123456",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=120)).isoformat(),
        }
    )
    # 1. Envelope signed by Backend (cryptography) MUST verify inside Bridge (pure Python)
    verifier.verify(signed_by_backend)
    nonce_store.close()

    # 2. Result & handshake signed by Bridge (pure Python) MUST verify inside Backend (cryptography)
    dev_seed, dev_pub = generate_keypair()
    dev_pub_b64 = base64.b64encode(dev_pub).decode("ascii")
    result_signed_by_bridge = sign_canonical_frame(
        {
            "v": 1,
            "type": "tool.result",
            "task_id": "t-cross",
            "step_id": "s-cross",
            "nonce": "bridge-res-0001",
            "outcome": "SUCCEEDED",
            "output": {"launched": True, "app_id": "calc", "pid": 99, "executable": "calc.exe"},
            "error_code": None,
            "error_message": None,
            "timestamp": now.isoformat(),
        },
        dev_seed,
    )
    assert verify_canonical_signature(
        result_signed_by_bridge, result_signed_by_bridge["sig"], dev_pub_b64
    )

    from jarvis_bridge.crypto import ed25519_sign

    auth_msg = b"bridge-auth:u:d:1700000000:nonce"
    auth_sig_b64 = base64.b64encode(ed25519_sign(dev_seed, auth_msg)).decode("ascii")
    assert verify_raw_signature(auth_msg, auth_sig_b64, dev_pub_b64) is True


async def test_s04_planner_validates_schema_dag_and_rejects_unknown_tools() -> None:
    registry = ToolRegistry()

    # Unknown tool ID -> INVALID_PLAN
    bad_tool_ai = _FixedAIProvider(
        '{"kind":"plan","summary":"bad","steps":[{"step_id":"s1","agent":"desktop_agent",'
        '"tool_id":"shell.exec","args":{"cmd":"calc"},"depends_on":[],"rationale":"evil"}]}'
    )
    with pytest.raises(JarvisError) as exc_info:
        await TaskPlanner(ai_provider=bad_tool_ai, registry=registry).plan(goal="run calc")
    assert exc_info.value.code == ErrorCode.INVALID_PLAN

    # Cycle in DAG -> INVALID_PLAN
    cycle_ai = _FixedAIProvider(
        '{"kind":"plan","summary":"cycle","steps":['
        '{"step_id":"a","agent":"desktop_agent","tool_id":"app.list","args":{},'
        '"depends_on":["b"],"rationale":"a"},'
        '{"step_id":"b","agent":"desktop_agent","tool_id":"app.list","args":{},'
        '"depends_on":["a"],"rationale":"b"}]}'
    )
    with pytest.raises(JarvisError) as exc_info2:
        await TaskPlanner(ai_provider=cycle_ai, registry=registry).plan(goal="cycle")
    assert exc_info2.value.code == ErrorCode.INVALID_PLAN

    # Malformed JSON -> INVALID_PLAN
    with pytest.raises(JarvisError) as exc_info3:
        await TaskPlanner(ai_provider=_FixedAIProvider("not json at all"), registry=registry).plan(
            goal="broken"
        )
    assert exc_info3.value.code == ErrorCode.INVALID_PLAN

    # Valid multi-step DAG reordered topologically
    valid_ai = _FixedAIProvider(
        '{"kind":"plan","summary":"list then launch","steps":['
        '{"step_id":"s2","agent":"desktop_agent","tool_id":"app.launch",'
        '"args":{"app_id":"notepad"},"depends_on":["s1"],"rationale":"launch"},'
        '{"step_id":"s1","agent":"desktop_agent","tool_id":"app.list",'
        '"args":{},"depends_on":[],"rationale":"list"}]}'
    )
    plan = await TaskPlanner(ai_provider=valid_ai, registry=registry).plan(goal="open notepad")
    assert [s.step_id for s in plan.steps] == ["s1", "s2"]


def test_s05_policy_engine_ordered_rules_taint_constraints_and_l3() -> None:
    reg = ToolRegistry()
    app_list = reg.get("app.list")
    app_launch = reg.get("app.launch")
    uid = uuid4()
    dev_id = uuid4()
    active_device = Device(
        id=dev_id,
        user_id=uid,
        device_name="Win",
        platform="windows",
        public_key="pub",
        revoked_at=None,
    )

    # 1. Emergency stop overrides everything
    d1 = evaluate_policy(
        emergency_stop_at=datetime.now(UTC),
        tool=app_list,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=None,
        step_args={},
        task_tainted=False,
        budget_ok=True,
    )
    assert d1.action == "DENY" and d1.reason_code == ErrorCode.EMERGENCY_STOP_ACTIVE

    # 2. L0 app.list defaults to ALLOW
    d2 = evaluate_policy(
        emergency_stop_at=None,
        tool=app_list,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=None,
        step_args={},
        task_tainted=False,
        budget_ok=True,
    )
    assert d2.action == "ALLOW"

    # 3. L1 app.launch defaults to REQUIRE_APPROVAL
    d3 = evaluate_policy(
        emergency_stop_at=None,
        tool=app_launch,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=None,
        step_args={"app_id": "notepad"},
        task_tainted=False,
        budget_ok=True,
    )
    assert d3.action == "REQUIRE_APPROVAL" and d3.requires_step_up is False

    # 4. PRE_APPROVED allows untainted L1 if constraints match, but tainted forces approval
    pre_perm = ToolPermission(
        id=uuid4(),
        user_id=uid,
        device_id=dev_id,
        tool_id="app.launch",
        permission_level="PRE_APPROVED",
        constraints={"allowed_apps": ["notepad"]},
        enabled=True,
    )
    d4 = evaluate_policy(
        emergency_stop_at=None,
        tool=app_launch,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=pre_perm,
        step_args={"app_id": "notepad"},
        task_tainted=False,
        budget_ok=True,
    )
    assert d4.action == "ALLOW"

    d5 = evaluate_policy(
        emergency_stop_at=None,
        tool=app_launch,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=pre_perm,
        step_args={"app_id": "notepad"},
        task_tainted=True,
        budget_ok=True,
    )
    assert d5.action == "REQUIRE_APPROVAL"

    # Constraint violation -> PERMISSION_DENIED
    d6 = evaluate_policy(
        emergency_stop_at=None,
        tool=app_launch,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=pre_perm,
        step_args={"app_id": "calc"},
        task_tainted=False,
        budget_ok=True,
    )
    assert d6.action == "DENY" and d6.reason_code == ErrorCode.PERMISSION_DENIED

    # L3 synthetic tool always requires approval + step-up even with AUTO
    l3_spec = ToolSpec(
        tool_id="files.delete",
        version="1.0.0",
        agent="files_agent",
        target_surface="desktop",
        risk_level="L3",
        requires_egress=False,
        default_permission="ASK_EACH_TIME",
        description="delete",
        capabilities=(),
        input_schema={},
        output_schema={},
        input_validator=lambda x: x,
        output_validator=lambda x: x,
        summarizer=lambda _x: ("file", "delete"),
    )
    d7 = evaluate_policy(
        emergency_stop_at=None,
        tool=l3_spec,
        tool_enabled_in_db=True,
        target_device=active_device,
        permission=pre_perm,
        step_args={},
        task_tainted=False,
        budget_ok=True,
    )
    assert d7.action == "REQUIRE_APPROVAL" and d7.requires_step_up is True
