from pathlib import Path
import re

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "compose.local.yaml").read_text(encoding="utf-8"))


def test_only_nginx_publishes_one_loopback_port():
    publications = [(name, value) for name, service in COMPOSE["services"].items() for value in service.get("ports", [])]
    assert len(publications) == 1
    assert publications[0][0] == "nginx"
    assert publications[0][1].startswith("127.0.0.1:")
    for name in ("api", "db", "tests"):
        assert "ports" not in COMPOSE["services"][name]


@pytest.mark.parametrize("name", ["nginx", "api", "db", "tests"])
def test_every_runtime_is_unprivileged_and_hardened(name):
    service = COMPOSE["services"][name]
    assert int(service["user"].split(":")[0]) > 0
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert not service.get("privileged", False)
    assert service.get("network_mode") != "host"
    assert service["pids_limit"] > 0
    assert service["mem_limit"]
    assert all("docker.sock" not in str(mount) for mount in service.get("volumes", []))


def test_database_is_isolated_and_secret_not_given_to_api():
    assert COMPOSE["networks"]["database"]["internal"] is True
    assert COMPOSE["services"]["db"]["networks"] == ["database"]
    assert "database" not in COMPOSE["services"]["nginx"]["networks"]
    assert not COMPOSE["services"]["api"].get("secrets")
    assert COMPOSE["services"]["db"]["environment"]["POSTGRES_PASSWORD_FILE"].startswith("/run/secrets/")
    assert "POSTGRES_PASSWORD" not in COMPOSE["services"]["db"]["environment"]
    assert "trust" not in COMPOSE["services"]["db"]["environment"]["POSTGRES_HOST_AUTH_METHOD"]


def test_test_service_has_no_network_and_does_not_start_database():
    service = COMPOSE["services"]["tests"]
    assert service["network_mode"] == "none"
    assert not service.get("depends_on")
    assert service["profiles"] == ["test"]


def test_image_inputs_are_digest_pinned():
    db_image = COMPOSE["services"]["db"]["image"]
    assert re.search(r"@sha256:[a-f0-9]{64}$", db_image)
    for path in (ROOT / "backend/Dockerfile", ROOT / "infra/nginx/Dockerfile"):
        external_images = [line.split()[1] for line in path.read_text().splitlines() if line.startswith("FROM ") and ":" in line.split()[1]]
        assert external_images
        assert all(re.search(r"@sha256:[a-f0-9]{64}$", image) for image in external_images)


def test_proxy_does_not_log_personal_fields_or_trust_client_ip_chain():
    config = (ROOT / "infra/nginx/nginx.conf").read_text()
    log_definition = next(line for line in config.splitlines() if "log_format safe_json" in line)
    assert all(value not in log_definition for value in ["$request_uri", "$args", "$remote_addr", "$http_cookie", "$request_body"])
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in config
    assert "$proxy_add_x_forwarded_for" not in config
    assert "location = /health/ready { return 404; }" in config


def test_build_context_does_not_include_runtime_and_secrets():
    patterns = (ROOT / ".dockerignore").read_text().splitlines()
    assert "**" in patterns
    assert "**/.env" in patterns
    assert "**/.local" in patterns
    assert "**/.venv" in patterns
