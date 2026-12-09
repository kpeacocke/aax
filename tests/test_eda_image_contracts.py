"""Verify the immutable runtime inputs and launcher commands for EDA."""

from pathlib import Path
from itertools import count
import json
import os
import re
import runpy
import subprocess
from types import SimpleNamespace

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_awx_telemetry_upgrades_are_atomic_and_runtime_checked() -> None:
    pins = dict(line.split("==") for line in (
        ROOT / "images/runtime-security/requirements-awx.txt"
    ).read_text().splitlines())
    assert pins["protobuf"] == "7.36.2"
    assert pins["googleapis-common-protos"] == "1.76.0"
    for name, version in pins.items():
        if name.startswith("opentelemetry-"):
            expected = "0.66b3" if name in {
                "opentelemetry-instrumentation", "opentelemetry-instrumentation-logging",
                "opentelemetry-semantic-conventions",
            } else "1.45.3"
            assert version == expected
    dockerfile = (ROOT / "images/runtime-security/Dockerfile").read_text()
    assert "--force-reinstall /tmp/aax-pip-wheels/*.whl" in dockerfile
    assert 'assert msgpack.__version__ == "1.2.4"' in dockerfile
    assert '"${PYTHON}" /tmp/aax-test-awx-telemetry.py grpc' in dockerfile
    assert '"${PYTHON}" /tmp/aax-test-awx-telemetry.py http' in dockerfile
    dependabot = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
    pip = next(update for update in dependabot["updates"] if update["package-ecosystem"] == "pip")
    assert set(pip["groups"]["awx-telemetry"]["patterns"]) == {
        "protobuf", "googleapis-common-protos", "opentelemetry-*",
    }
    assert {entry["dependency-name"] for entry in pip["ignore"]} == {
        "django", "django-oauth-toolkit", "ansible-core", "cryptography",
        "opentelemetry-*", "protobuf", "googleapis-common-protos",
    }
    assert pip["directories"] == ["/images/runtime-security"]
    ansible = next(entry for entry in pip["ignore"] if entry["dependency-name"] == "ansible-core")
    assert ansible["versions"] == [">=2.22.0"]
    dab = next(update for update in dependabot["updates"]
               if update["package-ecosystem"] == "pip"
               and "/images/dab-security" in update.get("directories", []))
    assert dab["directories"] == ["/images/dab-security"]
    for entry in (pip, dab):
        ignores = {item["dependency-name"]: item for item in entry["ignore"]}
        assert ignores["cryptography"]["versions"] == [">=51.0.0"]
        assert ignores["django"]["versions"] == [">=5.3.0"]
    other = next(update for update in dependabot["updates"]
                 if update["package-ecosystem"] == "pip" and update not in (pip, dab))
    assert "cryptography" not in {entry["dependency-name"] for entry in other["ignore"]}
    assert "ansible-core" not in {entry["dependency-name"] for entry in other["ignore"]}
    assert {"opentelemetry-*", "protobuf", "googleapis-common-protos"} <= {
        entry["dependency-name"] for entry in other["ignore"]
    }
    assert pins["django-oauth-toolkit"] == "2.3.0"
    oauth = next(entry for entry in pip["ignore"] if entry["dependency-name"] == "django-oauth-toolkit")
    assert oauth["versions"] == [">=2.4.0"]


def test_openapi_upgrade_preserves_guarded_referencing_adapter() -> None:
    requirements = (ROOT / "images/dab-security/requirements-test.txt").read_text()
    assert "openapi-spec-validator==0.9.0" in requirements
    adapter = (ROOT / "images/dab-security/patch-openapi-referencing.py").read_text()
    assert "compatible with openapi-spec-validator 0.9.0" in adapter
    dockerfile = (ROOT / "images/dab-security/Dockerfile").read_text()
    assert "test_app/tests/oauth2_provider test_app/tests/api_documentation" in dockerfile


def test_decision_environment_pins_rulebook_and_collection() -> None:
    dockerfile = (ROOT / "images/eda-decision-environment/Dockerfile").read_text()

    assert re.search(r"^ARG BASE_IMAGE=.*@sha256:[0-9a-f]{64}$", dockerfile, re.MULTILINE)
    assert "ansible.eda" in dockerfile
    assert r"2\.13\.0" in dockerfile


def test_podman_backend_uses_persistent_vfs_storage() -> None:
    dockerfile = (ROOT / "images/eda-podman/Dockerfile").read_text()

    assert re.search(r"^ARG BASE_IMAGE=.*@sha256:[0-9a-f]{64}$", dockerfile, re.MULTILINE)
    assert 'driver = "vfs"' in dockerfile
    assert 'graphroot = "/var/lib/containers/storage"' in dockerfile
    assert 'VOLUME ["/var/lib/containers/storage"]' in dockerfile
    assert 'tcp://0.0.0.0:8888' in dockerfile


def test_podman_bundle_build_uses_dockerfile_base_pin() -> None:
    build = (ROOT / "scripts/build-bundle-image.sh").read_text()
    podman = build.split("  eda-podman)", 1)[1].split("    ;;", 1)[0]
    assert "images/eda-podman" in podman
    assert "--build-arg BASE_IMAGE=" not in podman


def test_controller_runtimes_use_same_oauthlib_security_release() -> None:
    awx = (ROOT / "images/runtime-security/requirements-awx.txt").read_text()
    awx_pin = re.search(r"^oauthlib==([^\s]+)$", awx, re.MULTILINE)
    assert awx_pin is not None
    for path in ("images/runtime-security/EDA.Dockerfile", "images/hub-security/Dockerfile"):
        pin = re.search(r"\boauthlib==([^\s\\]+)", (ROOT / path).read_text())
        assert pin is not None
        assert pin.group(1) == awx_pin.group(1)


def test_hub_telemetry_family_matches_awx() -> None:
    awx = dict(line.split("==") for line in (
        ROOT / "images/runtime-security/requirements-awx.txt"
    ).read_text().splitlines() if line.startswith("opentelemetry-"))
    hub = dict(re.findall(
        r"\b(opentelemetry-[a-z-]+)==([^\s\\]+)",
        (ROOT / "images/hub-security/Dockerfile").read_text(),
    ))
    assert hub
    assert all(awx.get(name) == version for name, version in hub.items())


def test_decision_environment_receives_runtime_security_patches() -> None:
    dockerfile = (ROOT / "images/eda-decision-environment/Security.Dockerfile").read_text()
    workflow = (ROOT / ".github/workflows/publish-devel.yml").read_text()
    patch_script = (ROOT / "scripts/patch-bundle-image.sh").read_text()

    assert "ARG PIP_IMAGE=aax/pip-security:devel" in dockerfile
    assert "ARG DROOLS_IMAGE=ansible-rulebook:patched" in dockerfile
    assert "--setopt=clean_requirements_on_remove=False" in dockerfile
    assert "tracker-miners webkit2gtk3-jsc 'libX11*' 'libXtst*'" in dockerfile
    assert "java -version" in dockerfile
    assert "JAVA_HOME=" + "/opt/java/openjdk" in dockerfile
    assert "LD_LIBRARY_PATH=" + "/opt/java/openjdk/lib/server" in dockerfile
    assert "'java-17-openjdk*'" in dockerfile
    assert "COPY --from=drools /opt/java/openjdk /opt/java/openjdk" in dockerfile
    assert "from drools.ruleset import _make_jpy_instance; assert _make_jpy_instance()" in dockerfile
    assert "--user --force-reinstall /tmp/aax-pip-wheels/*.whl" in dockerfile
    assert "python3.12 -m pip install --no-cache-dir --user --upgrade" in dockerfile
    assert "requirements-decision-environment.txt" in dockerfile
    assert "python3.12 -m pip check" in dockerfile
    assert "python3.12 -m pip cache purge" in dockerfile
    patch = workflow.index("- name: Apply maintained runtime security patches")
    execution = workflow.index("- name: Verify nested Podman execution and outbound HTTPS")
    assert patch < execution
    assert "docker build -f images/eda-decision-environment/Security.Dockerfile" in patch_script
    assert 'docker tag "$name:patched" "$name:devel"' in patch_script
    assert 'cat > "$rulebook"; exec ansible-rulebook --rulebook "$rulebook"' in workflow
    assert "< tests/fixtures/eda-smoke.yml" in workflow
    assert "grep -Fq AAX_DECISION_SECURITY_SMOKE_PASSED bundle-reports/eda-rulebook-smoke.log" in workflow


def test_rulebook_jvm_uses_verified_patched_upstream_runtime() -> None:
    dockerfile = (ROOT / "images/drools-runtime/Dockerfile").read_text()
    assert "temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/" in dockerfile
    checksums = re.findall(r"checksum=([0-9a-f]{64})", dockerfile)
    assert len(checksums) == len(set(checksums)) == 2
    assert "amd64) arch=x64;" in dockerfile
    assert "arm64) arch=aarch64;" in dockerfile
    assert "sha256sum --check -" in dockerfile
    assert "Unsupported Java runtime architecture" in dockerfile
    assert "'java-17-openjdk*'" in dockerfile
    assert "elif command -v microdnf" in dockerfile
    assert "microdnf -y remove java-17-openjdk-headless && microdnf clean all" in dockerfile
    assert "No supported package manager to remove the vulnerable Java runtime" in dockerfile
    assert "COPY --from=builder /jre /opt/java/openjdk" in dockerfile
    assert "from drools.ruleset import _make_jpy_instance; assert _make_jpy_instance()" in dockerfile


def test_eda_user_site_receives_fixed_msgpack() -> None:
    dockerfile = (ROOT / "images/runtime-security/EDA.Dockerfile").read_text()
    user_site = dockerfile.split("RUN PYTHONUSERBASE=/app/.local", 1)[1]
    assert "--user --upgrade" in user_site
    assert "msgpack==1.2.4" in user_site
    assert "certifi==2026.10.23" in user_site
    assert 'msgpack.__version__ == "1.2.4"' in user_site
    assert "msgpack.unpackb(msgpack.packb" in user_site
    assert "PYTHONUSERBASE=/app/.local /usr/bin/python3.12 -m pip check" in user_site


def test_eda_controller_receives_the_scanned_patched_jre() -> None:
    dockerfile = (ROOT / "images/runtime-security/EDA.Dockerfile").read_text()
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish-devel.yml").read_text())
    assert "ARG DROOLS_IMAGE=ansible-rulebook:patched" in dockerfile
    assert "FROM ${DROOLS_IMAGE} AS drools" in dockerfile
    assert "dnf -y --setopt=clean_requirements_on_remove=False remove 'java-17-openjdk*'" in dockerfile
    assert "COPY --from=drools /opt/java/openjdk /opt/java/openjdk" in dockerfile
    assert "JAVA_HOME=/opt/java/openjdk" in dockerfile
    assert "LD_LIBRARY_PATH=" + "/opt/java/openjdk/lib/server" in dockerfile
    assert 'PATH="/opt/java/openjdk/bin:${PATH}"' in dockerfile
    assert dockerfile.index("USER 1001") < dockerfile.index("RUN java -version")
    for job in ("gate-foundations", "gate-images"):
        steps = workflow["jobs"][job]["steps"]
        download = next(step for step in steps if step["name"] == "Download exact scanned rulebook dependency")
        assert download["if"] == "matrix.image == 'eda-decision-environment' || matrix.image == 'eda-controller'"
        restore = next(step for step in steps if step["name"] == "Restore shared artifacts and this image only")
        assert 'elif [[ "$BUNDLE_IMAGE" == eda-decision-environment || "$BUNDLE_IMAGE" == eda-controller ]]' in restore["run"]
        assert "pull ansible-rulebook gated" in restore["run"]
        assert "docker tag ansible-rulebook:devel ansible-rulebook:patched" in restore["run"]
        for dependency in ("ansible-rulebook", "receptor"):
            for scanner in ("trivy", "grype"):
                assert f"bundle-sarif/{scanner}-{dependency}.sarif" in restore["run"]
        assert restore["run"].index("rm -f bundle-sarif/") < restore["run"].index("tar -xzf")
        upload = next(step for step in steps if step["name"] == "Upload bundle security findings")
        assert "hashFiles(format('bundle-sarif/*-{0}.sarif', matrix.image))" in upload["if"]


@pytest.mark.parametrize("runtime", ["eda", "galaxy", "awx"])
def test_each_controller_runtime_pins_fixed_pyasn1(runtime: str) -> None:
    pins = (ROOT / f"images/runtime-security/requirements-{runtime}.txt").read_text()
    assert "pyasn1==0.6.5" in pins


def test_eda_entrypoint_dispatches_both_workers_and_asgi() -> None:
    entrypoint = (ROOT / "images/eda-server/entrypoint.sh").read_text()

    assert "dispatcherd --worker-class DefaultWorker" in entrypoint
    assert "dispatcherd --worker-class ActivationWorker" in entrypoint
    assert "daphne -b 0.0.0.0 -p 8000 --websocket_connect_timeout 60 aap_eda.asgi:application" in entrypoint


def test_eda_websocket_launcher_bounds_the_handshake_timeout(tmp_path: Path) -> None:
    entrypoint = (ROOT / "images/eda-server/entrypoint.sh").read_text()
    daphne = tmp_path / "daphne"
    daphne.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    daphne.chmod(0o700)
    script = tmp_path / "entrypoint.sh"
    script.write_text(entrypoint.replace("/app/venv/bin/daphne", str(daphne)))
    result = subprocess.run(
        ["bash", str(script), "ws"], check=True, capture_output=True, text=True, timeout=10,
    )
    assert result.stdout.splitlines() == [
        "-b", "0.0.0.0", "-p", "8000", "--websocket_connect_timeout", "60",
        "aap_eda.asgi:application",
    ]


def test_fresh_eda_volumes_are_writable_without_runtime_privileges() -> None:
    dockerfile = (ROOT / "images/eda-server/Dockerfile").read_text()
    assert "chown 1001:0 /home/eda/projects /var/log/eda" in dockerfile
    assert dockerfile.index("USER 0") < dockerfile.index("chown 1001:0") < dockerfile.index("USER 1001")


@pytest.mark.parametrize("occurrences", [0, 1, 2])
def test_pip_index_fixture_preserves_provenance_assertions(tmp_path: Path, occurrences: int) -> None:
    module = runpy.run_path(str(ROOT / "images/ee-base/pip-security/update-index-fixture.py"))
    path = tmp_path / "test_req.py"
    path.write_text(module["ORIGINAL"] * occurrences)
    if occurrences == 1:
        module["patch"](path)
        assert '"packaging==26.3"' in path.read_text()
        assert "resolver.ignore_installed = True" in path.read_text()
        assert "assert req.download_info.archive_info" in path.read_text()
        with pytest.raises(ValueError, match="Unexpected pip"):
            module["patch"](path)
    else:
        with pytest.raises(ValueError, match="Unexpected pip"):
            module["patch"](path)


def test_image_contracts_run_in_every_policy_command() -> None:
    for path in (".github/workflows/ci.yml", ".github/workflows/release.yml", "Makefile"):
        assert "tests/test_eda_image_contracts.py" in (ROOT / path).read_text()


def test_acceptance_rulebooks_keep_debug_alive_and_isolate_awx_action() -> None:
    directory = ROOT / "extensions/eda/rulebooks"
    debug = yaml.safe_load((directory / "aax-debug.yml").read_text())[0]
    action = yaml.safe_load((directory / "aax-awx-readiness.yml").read_text())[0]
    assert debug["sources"] == [{"ansible.eda.tick": {"delay": 5}}]
    assert "debug" in debug["rules"][0]["action"]
    assert "run_job_template" not in debug["rules"][0]["action"]
    assert {"ansible.eda.range": {"limit": 1}} in action["sources"]
    assert action["rules"][0]["condition"] == "event.i == 0"
    job = action["rules"][0]["action"]["run_job_template"]
    assert job["name"] == "RustberryPi - Readiness check"
    assert "aax_eda_acceptance_marker" in job["job_args"]["extra_vars"]


def test_acceptance_runner_rejects_external_credential_targets() -> None:
    module = runpy.run_path(str(ROOT / "scripts/test-eda-activation.py"))
    api = module["API"]("https://eda.example/api/eda/v1/", authorization="Basic test")
    with pytest.raises(ValueError, match="outside"):
        api.request("GET", "https://other.example/projects/")
    handler = module["APIRedirectHandler"](api.base_url)
    with pytest.raises(ValueError, match="outside"):
        handler.redirect_request(None, None, 302, "", {}, "https://other.example/")
    with pytest.raises(ValueError, match="loopback"):
        with module["authentication"]("admin", "https://other.example/api/eda/v1/"):
            pytest.fail("A privileged controller session must never leave loopback")


@pytest.mark.parametrize("state", [{"status": "failed"}, {"import_state": "failed"}])
def test_acceptance_poll_fails_explicitly(state: dict) -> None:
    module = runpy.run_path(str(ROOT / "scripts/test-eda-activation.py"))
    with pytest.raises(RuntimeError, match="failed"):
        module["poll"](lambda: state, lambda _: False, 1, "test")


@pytest.mark.parametrize("extra_args", [None, '@json {"network_mode":"host"}'])
def test_activation_podman_arguments_render_without_literal_quotes(extra_args: str | None) -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    value = compose["services"]["eda-activation-worker"]["environment"]["EDA_PODMAN_EXTRA_ARGS"]
    environment = dict(os.environ)
    environment.pop("EDA_PODMAN_EXTRA_ARGS", None)
    if extra_args is not None:
        environment["EDA_PODMAN_EXTRA_ARGS"] = extra_args
    result = subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "-f", "-", "config", "--format", "json"],
        input=yaml.safe_dump({"services": {"activation": {
            "image": "test:local", "environment": {"EDA_PODMAN_EXTRA_ARGS": value},
        }}}),
        env=environment, capture_output=True, text=True, check=True, timeout=30,
    )
    rendered = json.loads(result.stdout)["services"]["activation"]["environment"]["EDA_PODMAN_EXTRA_ARGS"]
    assert rendered == (extra_args if extra_args is not None else "@json {}")


def test_acceptance_check_requires_fresh_marker_and_git_identity() -> None:
    module = runpy.run_path(str(ROOT / "scripts/test-eda-activation.py"))
    activation = {
        "status": "running", "is_enabled": True, "git_hash": "abc",
        "instances": [{"id": 8, "status": "running", "git_hash": "abc"}],
    }

    class Client:
        log_reads = 0

        def request(self, method, path):
            assert method == "GET" and path == "activations/3/"
            return activation

        def results(self, path):
            assert path == "activation-instances/8/logs/"
            self.log_reads += 1
            if self.log_reads == 1:
                return [{"id": 10, "log": "test-event"}]
            return [{"id": 10, "log": "test-event"}, {"id": 11, "log": "test-event"}]

    state = {"activation_id": 3, "git_hash": "abc", "marker": "test-event", "last_log_id": 10}
    result = module["check"](Client(), state, 1)
    assert result["last_log_id"] == 11
    assert result["instance_id"] == 8
    activation["git_hash"] = "changed"
    with pytest.raises(RuntimeError, match="Git revision"):
        module["check"](Client(), state, 1)


@pytest.mark.parametrize("replacement,race", [(False, False), (True, False), (True, True)])
def test_acceptance_check_rejects_stale_logs_and_follows_replacement(
    monkeypatch, replacement: bool, race: bool,
) -> None:
    module = runpy.run_path(str(ROOT / "scripts/test-eda-activation.py"))
    monkeypatch.setitem(
        module["check"].__globals__, "time",
        SimpleNamespace(monotonic=count().__next__, sleep=lambda _: None),
    )
    state = {"activation_id": 3, "git_hash": "abc", "marker": "test-event", "last_log_id": 10}

    class Client:
        reads = 0
        log_reads = 0

        def request(self, method, path):
            self.reads += 1
            instance_id = 9 if replacement and self.reads >= 3 else 8
            return {
                "status": "running", "is_enabled": True, "git_hash": "abc",
                "instances": [{"id": instance_id, "status": "running", "git_hash": "abc"}],
            }

        def results(self, path):
            # ID 11 persisted before this check, but after the previous successful check.
            self.log_reads += 1
            log_id = 13 if path == "activation-instances/9/logs/" else 11
            if race and self.log_reads > 1 and path == "activation-instances/8/logs/":
                log_id = 12
            return [{"id": log_id, "log": "test-event"}]

    if replacement:
        result = module["check"](Client(), state, 5)
        assert result["instance_id"] == 9
        assert result["last_log_id"] == 13
        assert result["log_watermark"] == 11
    else:
        with pytest.raises(TimeoutError, match="fresh"):
            module["check"](Client(), state, 5)


@pytest.mark.parametrize("instance_field,value", [("status", "starting"), ("git_hash", "changed")])
def test_acceptance_check_revalidates_instance_metadata(monkeypatch, instance_field: str, value: str) -> None:
    module = runpy.run_path(str(ROOT / "scripts/test-eda-activation.py"))
    monkeypatch.setitem(
        module["check"].__globals__, "time",
        SimpleNamespace(monotonic=count().__next__, sleep=lambda _: None),
    )
    instance = {"id": 8, "status": "running", "git_hash": "abc", instance_field: value}

    class Client:
        log_reads = 0

        def request(self, method, path):
            return {"status": "running", "is_enabled": True, "git_hash": "abc", "instances": [instance]}

        def results(self, path):
            self.log_reads += 1
            return [{"id": 10 + self.log_reads, "log": "test-event"}]

    state = {"activation_id": 3, "git_hash": "abc", "marker": "test-event", "last_log_id": 10}
    error = RuntimeError if instance_field == "git_hash" else TimeoutError
    with pytest.raises(error):
        module["check"](Client(), state, 5)


def test_acceptance_check_waits_for_starting_instance_identity() -> None:
    module = runpy.run_path(str(ROOT / "scripts/test-eda-activation.py"))

    class Client:
        reads = 0

        def request(self, method, path):
            self.reads += 1
            running = self.reads > 1
            return {
                "status": "running" if running else "starting", "is_enabled": True,
                "git_hash": "abc" if running else None,
                "instances": [{"id": 8, "status": "running", "git_hash": "abc"}] if running else [],
            }

        def results(self, path):
            return [{"id": 11, "log": "test-event"}]

    state = {"activation_id": 3, "git_hash": "abc", "marker": "test-event", "last_log_id": 10}
    assert module["check"](Client(), state, 1)["last_log_id"] == 11


@pytest.mark.parametrize("occurrences", [0, 1, 2])
def test_dab_openapi_upgrade_requires_exact_constraint(tmp_path: Path, occurrences: int) -> None:
    patch = runpy.run_path(str(ROOT / "images/dab-security/patch-openapi-referencing.py"))["patch"]
    source = tmp_path / "requirements.in"
    old = "referencing<0.37.0  # consistent with pin from jsonschema-path, via openapi-spec-validator"
    original = "drf-spectacular<1.0\n" + (old + "\n") * occurrences
    source.write_text(original)
    if occurrences == 1:
        patch(source)
        assert "referencing>=0.37.0,<0.38.0" in source.read_text()
        with pytest.raises(ValueError, match="Unexpected DAB"):
            patch(source)
    else:
        with pytest.raises(ValueError, match="Unexpected DAB"):
            patch(source)
        assert source.read_text() == original
