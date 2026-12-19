from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = {".git", ".runtime", ".work", ".agents", ".aws", ".codex", "__pycache__"}
DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")


def repo_files() -> list[Path]:
    files: list[Path] = []
    for directory, dirs, names in os.walk(ROOT):
        dirs[:] = [name for name in dirs if name not in EXCLUDED_DIRS]
        for name in names:
            path = Path(directory) / name
            if path.suffix == ".pyc" or name == ".DS_Store":
                continue
            files.append(path)
    return sorted(files)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


class VersionPinningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.versions = json.loads(read_text(ROOT / "versions.json"))
        self.images = self.versions["images"]
        self.refs = {entry["ref"] for entry in self.images.values()}

    def test_versions_digests_are_complete_and_match_refs(self) -> None:
        for name, entry in self.images.items():
            self.assertRegex(entry["ref"], DIGEST_RE, f"{name} ref is not digest-pinned")
            self.assertRegex(entry["digest"], r"^sha256:[0-9a-f]{64}$", f"{name} digest is malformed")
            self.assertTrue(entry["ref"].endswith(entry["digest"]), f"{name} ref/digest mismatch")
            self.assertTrue(entry["version"], f"{name} version is missing")

    def test_compose_images_are_pinned_and_known(self) -> None:
        compose = read_text(ROOT / "compose/docker-compose.yml")
        found = re.findall(r"^\s+image:\s+(\S+)\s*$", compose, flags=re.MULTILINE)
        self.assertGreaterEqual(len(found), 5)
        for image in found:
            self.assertRegex(image, DIGEST_RE, f"compose image is not digest-pinned: {image}")
            self.assertIn(image, self.refs, f"compose image is not listed in versions.json: {image}")
        self.assertEqual({image.split(":")[0] for image in found}, {image.split(":")[0] for image in self.refs})

    def test_kubernetes_manifests_pin_known_images(self) -> None:
        found: list[tuple[Path, str]] = []
        for path in sorted((ROOT / "infrastructure").rglob("*.yaml")):
            for line_number, line in enumerate(read_text(path).splitlines(), start=1):
                match = re.match(r"^\s+image:\s+(\S+)\s*$", line)
                if match:
                    found.append((path, match.group(1)))
        self.assertGreaterEqual(len(found), 6)
        for path, image in found:
            self.assertRegex(image, DIGEST_RE, f"{path} image is not digest-pinned: {image}")
            self.assertIn(image, self.refs, f"{path} image is not listed in versions.json: {image}")

    def test_no_latest_tags_in_deployments(self) -> None:
        for relative in ("compose/docker-compose.yml", "infrastructure/base/generator.yaml", "infrastructure/base/clickhouse.yaml", "infrastructure/base/grafana.yaml", "infrastructure/base/squirreldb.yaml"):
            self.assertNotIn(":latest", read_text(ROOT / relative))


class ConfigSyncTests(unittest.TestCase):
    PAIRS = [
        ("clickhouse/config.xml", "infrastructure/base/config/config.xml"),
        ("clickhouse/users.xml", "infrastructure/base/config/users.xml"),
        ("clickhouse/init.sql", "infrastructure/base/config/init.sql"),
        ("grafana/dashboards/backend-health.json", "infrastructure/base/config/dashboards/backend-health.json"),
        ("grafana/dashboards/clickhouse-exploration.json", "infrastructure/base/config/dashboards/clickhouse-exploration.json"),
        ("grafana/provisioning/datasources/datasources.yml", "infrastructure/base/config/datasources.yml"),
        ("grafana/provisioning/dashboards/dashboards.yml", "infrastructure/base/config/dashboards.yml"),
        ("compose/prometheus/backend.yml", "infrastructure/base/config/prometheus-backend.yml"),
        ("compose/prometheus/writer.yml", "infrastructure/base/config/prometheus-writer.yml"),
        ("prometheus/reference.yml", "infrastructure/base/config/prometheus-reference.yml"),
        ("bench/harness/generator.py", "infrastructure/base/config/generator.py"),
    ]

    def test_deployment_config_copies_match_sources(self) -> None:
        for source, copy in self.PAIRS:
            self.assertEqual(
                (ROOT / source).read_bytes(),
                (ROOT / copy).read_bytes(),
                f"{copy} is out of sync with {source}; copy the source file before committing",
            )

    def test_kustomization_references_existing_files(self) -> None:
        kustomization = read_text(ROOT / "infrastructure/base/kustomization.yaml")
        for line in kustomization.splitlines():
            match = re.match(r"^\s+-\s+((?:config/)?[A-Za-z0-9_./-]+\.(?:yaml|yml|json|sql|py|xml))$", line)
            if match:
                self.assertTrue((ROOT / "infrastructure/base" / match.group(1)).exists(), match.group(1))
        for resource in ("namespace.yaml", "clickhouse.yaml", "squirreldb.yaml", "generator.yaml", "prometheus-backend.yaml", "prometheus-writer.yaml", "prometheus-reference.yaml", "grafana.yaml"):
            self.assertIn(resource, kustomization)
            self.assertTrue((ROOT / "infrastructure/base" / resource).exists())


class GrafanaProvisioningTests(unittest.TestCase):
    def test_datasources_use_environment_variables(self) -> None:
        text = read_text(ROOT / "grafana/provisioning/datasources/datasources.yml")
        for expected in ("name: Prometheus", "uid: prometheus", "type: prometheus", "name: ClickHouse", "uid: clickhouse", "type: grafana-clickhouse-datasource", "url: $PROMETHEUS_URL", "host: $CLICKHOUSE_DS_HOST", "password: $CLICKHOUSE_PASSWORD"):
            self.assertIn(expected, text)
        self.assertNotRegex(text, r"password:\s*(?!\$)[A-Za-z0-9+/=]{12,}")

    def test_dashboards_have_expected_panels_and_datasources(self) -> None:
        expectations = {
            "backend-health.json": ("prometheus-clickhouse-health", "prometheus", "prometheus", 16),
            "clickhouse-exploration.json": ("prometheus-clickhouse-exploration", "clickhouse", "grafana-clickhouse-datasource", 9),
        }
        for filename, (uid, datasource_uid, datasource_type, panel_count) in expectations.items():
            dashboard = json.loads(read_text(ROOT / "grafana/dashboards" / filename))
            self.assertEqual(dashboard["uid"], uid)
            self.assertEqual(dashboard["title"], dashboard["title"].strip())
            self.assertEqual(len(dashboard["panels"]), panel_count)
            panel_ids = [panel["id"] for panel in dashboard["panels"]]
            self.assertEqual(len(panel_ids), len(set(panel_ids)))
            for panel in dashboard["panels"]:
                self.assertTrue(panel.get("title"))
                self.assertIn(panel.get("type"), {"stat", "timeseries", "table", "bargauge", "gauge"})
                self.assertEqual(panel.get("datasource", {}).get("uid"), datasource_uid)
                self.assertEqual(panel.get("datasource", {}).get("type"), datasource_type)
                self.assertTrue(panel.get("targets"), f"panel {panel['id']} has no targets")
                for target in panel["targets"]:
                    self.assertEqual(target.get("datasource", {}).get("uid"), datasource_uid)
                    if datasource_type == "prometheus":
                        self.assertTrue(target.get("expr"))
                        if panel["type"] == "stat":
                            self.assertTrue(target.get("instant"), f"stat panel {panel['id']} should use an instant query")
                    else:
                        self.assertTrue(target.get("rawSql"))
                        self.assertIn("prometheus", target["rawSql"].lower())


class SecretAndHygieneTests(unittest.TestCase):
    def test_gitignore_covers_local_state(self) -> None:
        lines = set(read_text(ROOT / ".gitignore").splitlines())
        for entry in (".runtime/", ".work/", ".env", "__pycache__/"):
            self.assertIn(entry, lines)

    def test_env_example_contains_placeholders_only(self) -> None:
        text = read_text(ROOT / ".env.example")
        self.assertIn("CLICKHOUSE_PASSWORD=replace-with-a-local-secret", text)
        self.assertIn("GRAFANA_ADMIN_PASSWORD=replace-with-a-local-secret", text)
        for line in text.splitlines():
            if line.startswith(("CLICKHOUSE_PASSWORD=", "GRAFANA_ADMIN_PASSWORD=")):
                value = line.split("=", 1)[1]
                self.assertIn("replace-with", value)

    def test_no_secret_patterns_or_local_secrets_in_repository(self) -> None:
        patterns = [
            re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
            re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
            re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"),
            re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
            re.compile(r"(?:CLICKHOUSE_PASSWORD|GRAFANA_ADMIN_PASSWORD)\s*=\s*[A-Za-z0-9+/=]{16,}"),
        ]
        secrets: list[str] = []
        env_path = ROOT / ".work/env"
        if env_path.exists():
            for line in read_text(env_path).splitlines():
                if line.startswith(("CLICKHOUSE_PASSWORD=", "GRAFANA_ADMIN_PASSWORD=")):
                    value = line.split("=", 1)[1].strip()
                    if len(value) >= 12:
                        secrets.append(value)
        for path in repo_files():
            text = read_text(path)
            for pattern in patterns:
                self.assertIsNone(pattern.search(text), f"secret-like pattern in {path.relative_to(ROOT)}: {pattern.pattern}")
            for secret in secrets:
                self.assertNotIn(secret, text, f"local generated credential appears in {path.relative_to(ROOT)}")

    def test_no_workspace_or_tmp_absolute_paths(self) -> None:
        forbidden = (
            "/" + "paperclip" + "/instances/default",
            "/" + "tmp" + "/ref/adapters",
            "/" + "tmp" + "/spike-build",
            "/" + "tmp" + "/ch-spike",
        )
        for path in repo_files():
            text = read_text(path)
            for needle in forbidden:
                self.assertNotIn(needle, text, f"non-portable path {needle} in {path.relative_to(ROOT)}")

    def test_shell_scripts_have_bash_shebangs(self) -> None:
        scripts = sorted((ROOT / "scripts").glob("*.sh"))
        self.assertGreaterEqual(len(scripts), 7)
        for script in scripts:
            self.assertTrue(
                script.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n"),
                f"{script.relative_to(ROOT)} does not start with a bash shebang",
            )


class DocumentationTests(unittest.TestCase):
    def test_relative_markdown_links_resolve(self) -> None:
        documents = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        missing: list[str] = []
        for document in documents:
            text = read_text(document)
            for target in link_re.findall(text):
                target = target.strip().split("#", 1)[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = (document.parent / target).resolve()
                if not resolved.exists():
                    missing.append(f"{document.relative_to(ROOT)} -> {target}")
        self.assertEqual(missing, [], f"broken documentation links: {missing}")


if __name__ == "__main__":
    unittest.main()
