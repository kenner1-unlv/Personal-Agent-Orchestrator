"""Private permission provisioning. Never enables a grant or sends credentials to an agent."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from pao.agent_contracts import OPERATIONS, ServiceGrant
from pao.chat_config import in_source_tree, private_text
from pao.export_store import private_root


def load_grants(path):
    raw = json.loads(private_text(path))
    if not isinstance(raw, list) or len(raw) > 32:
        raise ValueError("permission_grants_invalid")
    return tuple(ServiceGrant.model_validate_json(json.dumps(item)) for item in raw)


def initialize(root):
    if not root.is_absolute() or in_source_tree(root) or root.resolve() != root:
        raise ValueError("permission_private_root_required")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_root(root)
    requests = {
        service: {
            "enabled": False,
            "operations_available": sorted(operations),
            "needed": [
                "exact origin",
                "allowed resource/report IDs",
                "allowed operations",
                "expiry",
                "private credential handle",
            ],
        }
        for service, operations in OPERATIONS.items()
    }
    requests["agent_host"] = {
        "approved": False,
        "needed": [
            "Filebot workspace",
            "existing ledger/checkpoint/outbox bindings",
            "verified provider/sandbox/tool configuration",
            "enrolled local host identity",
        ],
    }
    for name, data in [("permissions-request.json", requests), ("grants.json", [])]:
        p = root / name
        if not p.exists():
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=2)
    return requests


def provision(root, service):
    private_root(root)
    if service not in OPERATIONS:
        raise ValueError("credential_service_invalid")
    if not sys.stdin.isatty():
        raise ValueError("credential_interactive_terminal_required")
    handle = service + "-" + uuid4().hex
    secrets = root / "secrets"
    secrets.mkdir(mode=0o700, exist_ok=True)
    private_root(secrets)
    if service in {"park_street", "distill_x5"}:
        profiles = root / "browser-profiles"
        profiles.mkdir(mode=0o700, exist_ok=True)
        private_root(profiles)
        profile = profiles / handle
        profile.mkdir(mode=0o700)
        username = getpass.getpass(service + " username (hidden): ")
        password = getpass.getpass(service + " password (hidden): ")
        if not username or not password or len(username.encode()) + len(password.encode()) > 12000:
            raise ValueError("credential_invalid")
        data = {
            "kind": "persistent_browser_credentials",
            "path": str(profile),
            "values": {"username": username, "password": password},
            "automatic_signin_allowed": True,
        }
    else:
        fields = ("api_key", "token") if service == "trello" else ("bearer_token",)
        values = {field: getpass.getpass(service + " " + field + " (hidden): ") for field in fields}
        if (
            any(not value for value in values.values())
            or sum(len(value.encode()) for value in values.values()) > 12000
        ):
            raise ValueError("credential_invalid")
        data = {"kind": "api_credentials", "values": values}
    path = secrets / (handle + ".json")
    encoded = json.dumps(data, ensure_ascii=False)
    if len(encoded.encode("utf-8")) > 16000:
        raise ValueError("credential_invalid")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as f:
        f.write(encoded)
        f.flush()
        os.fsync(f.fileno())
    return handle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("status")
    provisioner = commands.add_parser("provision")
    provisioner.add_argument("--service", required=True, choices=sorted(OPERATIONS))
    args = parser.parse_args()
    try:
        if args.command == "init":
            initialize(args.runtime_root)
            result = {"code": "permission_templates_ready", "grants_enabled": False}
        elif args.command == "provision":
            handle = provision(args.runtime_root, args.service)
            result = {
                "code": "private_credential_stored",
                "credential_handle": handle,
                "grants_enabled": False,
            }
        else:
            private_root(args.runtime_root)
            grants = load_grants(args.runtime_root / "grants.json")
            result = {
                "code": "permission_status",
                "configured_services": sorted({g.service for g in grants}),
                "unconfigured_services": sorted(set(OPERATIONS) - {g.service for g in grants}),
                "agent_host_requires_separate_verified_bootstrap": True,
            }
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- secret/input/parser details never leave this boundary
        print('{"code":"permission_provisioning_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
