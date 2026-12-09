"""JSON-RPC dispatch and opaque caller identity for Worker workflow calls."""

from __future__ import annotations

import hashlib
import hmac
import json

from workflow_runtime import handle_agent_workflow


def _result(rpc_id, payload):
    return {"jsonrpc": "2.0", "id": rpc_id, "result": payload}


async def handle_async(message, graph, base_handler, ledger=None, owner="",
                       state_root=None, protocol_version="2025-11-25"):
    """Dispatch workflow calls asynchronously; delegate other RPC to the host."""
    if isinstance(message, list):
        responses = []
        for item in message:
            response = await handle_async(
                item, graph, base_handler, ledger, owner, state_root,
                protocol_version,
            )
            if response is not None:
                responses.append(response)
        return responses or None
    if (message.get("method") == "tools/call"
            and (message.get("params") or {}).get("name") == "agent_workflow"):
        params = message.get("params") or {}
        try:
            payload = await handle_agent_workflow(
                graph, ledger, params.get("arguments") or {}, owner, state_root
            )
            result = {
                "content": [{"type": "text", "text": json.dumps(
                    payload, ensure_ascii=False, indent=2
                )}],
            }
            if protocol_version != "2025-03-26":
                result["structuredContent"] = payload if isinstance(payload, dict) else {"result": payload}
            return _result(message.get("id"), result)
        except Exception as exc:
            return _result(message.get("id"), {
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True,
            })
    return base_handler(message, protocol_version)


def workflow_owner(request, dev_open=False, configured_token=None,
                   identity_secret=None):
    """Return a stable opaque caller key; never put an email or token in D1."""
    if dev_open:
        # DEV_OPEN bypasses the trust boundary; headers are caller-controlled.
        return hashlib.sha256(b"development:shared").hexdigest()
    email = request.headers.get("cf-access-authenticated-user-email")
    if email:
        if not identity_secret:
            raise ValueError(
                "WORKFLOW_ID_SECRET is required for Access-authenticated workflow runs"
            )
        key = identity_secret.encode("utf-8")
        identity = "access:" + email.strip().casefold()
    else:
        authorization = request.headers.get("authorization") or ""
        token = authorization.removeprefix("Bearer ").strip()
        if not token and configured_token and f"/{configured_token}" in request.url:
            token = configured_token
        if not token:
            raise ValueError("workflow identity is unavailable")
        key = token.encode("utf-8")
        identity = "shared-bearer-token"
    return hmac.new(key, identity.encode("utf-8"), hashlib.sha256).hexdigest()
