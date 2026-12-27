"""No provider, pip, Git network access or live installation."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import machine_profile
import runtime_probe
import setup_machine as setup
import verify_installation as verify


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class ResearchIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.site = self.home / "research-runtime" / ("Lib" if os.name == "nt" else "lib/python3.12") / "site-packages"
        self.info = self.site / "research_hub_pipeline-1.16.0.dist-info"
        self.package = self.site / "research_hub"
        self.source = {"repo": "WenyuChiou/research-hub", "commit": "a" * 40}
        self.spec = dict(research_distribution="research-hub-pipeline", research_version="1.16.0",
                         research_source_max_path=115, sources=[self.source], notebooklm_mode="sdk",
                         notebooklm_upstream_sha256=digest(b"upstream"),
                         research_module_sha256={name: digest(name.encode()) for name in
                            setup.research_identity.MODULES})

    def fixture(self):
        self.info.mkdir(parents=True)
        (self.info / "METADATA").write_text("Name: research-hub-pipeline\nVersion: 1.16.0\n")
        (self.info / "entry_points.txt").write_text("[console_scripts]\nresearch-hub = research_hub.cli_entry:main\n")
        self.origin = {"url": "https://github.com/WenyuChiou/research-hub.git",
                       "vcs_info": {"vcs": "git", "commit_id": self.source["commit"],
                                    "requested_revision": self.source["commit"]}}
        (self.info / "direct_url.json").write_text(json.dumps(self.origin))
        (self.package / "notebooklm").mkdir(parents=True)
        self.auth = self.package / "notebooklm/auth.py"
        self.auth.write_bytes(b"upstream")
        for name in self.spec["research_module_sha256"]:
            (self.package / name).parent.mkdir(parents=True, exist_ok=True)
            (self.package / name).write_bytes(name.encode())
        for name, version in (("notebooklm_py", "0.8.7"), ("patchright", "1.64.2"),
                              ("filelock", "4.7.0")):
            dist = self.site / f"{name}-{version}.dist-info"
            dist.mkdir()
            (dist / "METADATA").write_text(f"Name: {name.replace('_', '-')}\nVersion: {version}\n")

        self.runtime = self.home / "research-runtime"
        self.cfg = self.runtime / "pyvenv.cfg"
        self.cfg.write_text("version = 3.12.10\ninclude-system-site-packages = false\n")
        self.python = setup.python_at(self.runtime)
        self.python.parent.mkdir()
        self.python.write_bytes(b"test executable")
        self.cli = self.python.with_name("research-hub.exe" if os.name == "nt" else "research-hub")
        self.cli.write_bytes(b"#!" + str(self.python).encode() + b"\nPKfixture")
        self.required = [self.python, self.cfg, self.cli]
        self.record(self.info, [self.cli])
        for name, version, paths in (
            ("notebooklm_py", "0.8.7", ["notebooklm/__init__.py", "notebooklm/notebooklm_cli.py"]),
            ("patchright", "1.64.2", ["patchright/__init__.py"]),
            ("filelock", "4.7.0", ["filelock/__init__.py"]),
        ):
            payloads = [self.site / path for path in paths]
            for path in payloads:
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"test module")
            self.record(self.site / f"{name}-{version}.dist-info", payloads)
            self.required.extend(payloads)

    def record(self, info, paths):
        rows = []
        for path in paths:
            name = Path(os.path.relpath(path, self.site)).as_posix()
            value = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest()).rstrip(b"=")
            rows.append(f"{name},sha256={value.decode()},{path.stat().st_size}\n")
        (info / "RECORD").write_text("".join(rows))

    def preview(self):
        with patch.object(setup, "active_codex_home", return_value=self.home), \
             patch.object(setup, "profile", return_value=self.spec), \
             patch.object(sys, "argv", ["setup_machine.py"]), \
             patch.object(setup, "run", side_effect=AssertionError("unexpected child")), \
             patch.object(setup, "desired_research_files", side_effect=AssertionError("unexpected fetch")), \
             patch("builtins.print") as output:
            status = setup.main()
            return status, json.loads(output.call_args.args[0])

    def test_preview_reports_fresh_without_writes(self):
        code, data = self.preview()
        self.assertEqual(code, 0)
        self.assertEqual(data.get("research_plan", {}).get("state"), "fresh")
        self.assertFalse(list(self.home.iterdir()))

    def test_modified_auth_is_refused_before_pip(self):
        self.fixture()
        self.auth.write_bytes(b"custom")
        self.assertEqual(self.preview()[0], 1)
        self.assertEqual(self.auth.read_bytes(), b"custom")

    def test_existing_exact_sdk_is_unchanged(self):
        self.fixture()
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        code, data = self.preview()
        self.assertEqual(code, 0)
        self.assertEqual(data.get("research_plan", {}).get("state"), "matched")
        self.assertEqual(verify.check_compatibility(self.home, self.site, self.spec)["status"], "PASS")
        self.assertEqual(before, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()})

    def test_wrong_commit_even_at_same_version_is_refused(self):
        self.fixture()
        self.origin["vcs_info"]["commit_id"] = "b" * 40
        (self.info / "direct_url.json").write_text(json.dumps(self.origin))
        self.assertEqual(self.preview()[0], 1)

    def test_wrong_version_console_workflow_sdk_or_origin_is_refused(self):
        self.fixture()
        for path in (self.info / "METADATA", self.info / "entry_points.txt",
                     self.info / "direct_url.json", self.package / "workflow_runtime.py",
                     self.site / "notebooklm_py-0.8.7.dist-info/METADATA"):
            with self.subTest(path=path):
                before = path.read_bytes()
                path.write_bytes(b"{}")
                self.assertEqual(self.preview()[0], 1)
                path.write_bytes(before)

    def test_legacy_rollback_material_survives_and_blocks_sdk_replacement(self):
        self.fixture()
        backup = self.home / "machine-setup/compatibility/notebooklm-auth.upstream.py"
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b"previous")
        self.assertEqual(self.preview()[0], 1)
        self.assertEqual(backup.read_bytes(), b"previous")

    def test_missing_hub_metadata_is_not_a_clean_home(self):
        self.fixture()
        (self.info / "direct_url.json").unlink()
        self.assertEqual(self.preview()[0], 1)

    def test_unknown_mode_does_not_select_the_old_patch(self):
        self.spec["notebooklm_mode"] = "unknown"
        self.assertEqual(self.preview()[0], 1)

    def test_shadow_package_fails_before_import(self):
        with patch.object(runtime_probe.sys, "prefix", str(self.home)), \
             patch.object(runtime_probe.sys, "executable",
                          str(self.home / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))), \
             patch.object(runtime_probe.sysconfig, "get_path", return_value=str(self.site)), \
             patch.object(runtime_probe.importlib.util, "find_spec") as lookup, \
             patch.object(runtime_probe.importlib, "import_module", side_effect=AssertionError("imported first")):
            lookup.return_value.origin = str(self.home / "shadow/research_hub/__init__.py")
            with self.assertRaisesRegex(RuntimeError, "origin"):
                runtime_probe.probe(self.home, True)

    def test_stale_path_budget_is_refused(self):
        self.spec["research_source_max_path"] = 111
        self.assertEqual(self.preview()[0], 1)

    def test_exact_windows_path_boundary(self):
        from research_identity import windows_path_fits
        self.assertTrue(windows_path_fits(Path("x" * 48), 115))
        self.assertFalse(windows_path_fits(Path("x" * 49), 115))
        self.assertFalse(windows_path_fits(Path("x" * 47 + "\U0001f40d"), 115))

    def test_existing_legacy_edit_is_refused_before_reinstall(self):
        self.fixture()
        self.spec = dict(research_version="1.2.0", research_source_max_path=111,
                         notebooklm_upstream_sha256=digest(b"upstream"))
        self.auth.write_bytes(b"unrecognized local auth module")
        self.assertEqual(self.preview()[0], 1)

    def test_incomplete_identity_does_not_admit_fresh_install(self):
        self.spec["research_module_sha256"].pop("cli_entry.py")
        self.assertEqual(self.preview()[0], 1)

    def test_ambiguous_distribution_is_rejected(self):
        self.fixture()
        (self.site / "research_hub_pipeline-1.2.0.dist-info").mkdir()
        self.assertEqual(self.preview()[0], 1)

    def test_missing_browser_dependency_does_not_admit_sdk(self):
        self.fixture()
        (self.site / "filelock-4.7.0.dist-info/METADATA").unlink()
        self.assertEqual(self.preview()[0], 1)

    def test_install_rejects_modified_sdk_before_any_command(self):
        self.fixture()
        self.auth.write_bytes(b"local edit")
        with patch.object(setup.shutil, "which", return_value="npm"), \
             patch.object(setup, "run", side_effect=AssertionError("unexpected child")), \
             self.assertRaisesRegex(ValueError, "unknown NotebookLM"):
            setup.install(self.home, self.spec, "unused")
        self.assertEqual(self.auth.read_bytes(), b"local edit")

    @unittest.skipUnless(os.name == "nt", "Windows build path")
    def test_installation_preflight_rejects_deep_home_before_writes(self):
        deep = self.home / ("long-root-" * 8)
        with patch.object(setup, "active_codex_home", return_value=deep), \
             patch.object(setup, "profile", return_value=self.spec), \
             patch.object(sys, "argv", ["setup_machine.py", "--require-build-path"]), \
             patch("builtins.print") as out:
            self.assertEqual(setup.main(), 1)
        self.assertIn("too deep", out.call_args.args[0])
        self.assertFalse(deep.exists())

    def test_packaged_workflow_drift_is_refused(self):
        self.fixture()
        target = self.package / "skills_data/research-workflow-orchestrator/SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"older workflow")
        self.assertEqual(self.preview()[0], 1)

    def test_shipped_sdk_profile_matches_constraints(self):
        spec = setup.profile()
        self.assertEqual(spec.get("notebooklm_mode"), "sdk")
        self.assertEqual(spec["research_version"], "1.16.0")
        self.assertEqual(setup.research_identity.check(self.home, spec)["state"], "fresh")
        self.assertIn("skills/research-workflow-orchestrator", spec["sources"][0]["skills"])
        lock = (setup.REPO_ROOT / "profiles/research-constraints.txt").read_text().splitlines()
        for pin in ("notebooklm-py==0.8.7", "patchright==1.64.2", "filelock==4.7.0"):
            self.assertIn(pin, lock)

    def test_single_missing_payload_stops_before_commands_or_writes(self):
        self.fixture()
        self.assertEqual(self.preview()[0], 0)
        for path in self.required:
            with self.subTest(file=path.name):
                raw = path.read_bytes()
                path.unlink()
                try:
                    before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
                    self.assertEqual(self.preview()[0], 1)
                    with patch.object(setup.shutil, "which", return_value="npm"), \
                         patch.object(setup, "run", side_effect=AssertionError("unexpected command")), \
                         self.assertRaises(ValueError):
                        setup.install(self.home, self.spec, "unused")
                    with self.assertRaises(ValueError):
                        setup.research_identity.check(self.home, self.spec, installed=True)
                    self.assertEqual(before, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()})
                finally:
                    path.write_bytes(raw)

    def test_environment_never_repairs_an_existing_partial_venv(self):
        self.fixture()
        self.python.unlink()
        with patch.object(setup, "run", side_effect=AssertionError("unexpected venv")), \
             self.assertRaises(ValueError):
            setup.environment(self.home, self.runtime, "unused")

    def test_redirected_console_even_with_consistent_record_is_refused(self):
        self.fixture()
        self.cli.write_bytes(b"#!/another/python\nfixture")
        self.record(self.info, [self.cli])
        self.assertEqual(self.preview()[0], 1)

    def test_invalid_marker_and_altered_sdk_bytes_are_refused(self):
        self.fixture()
        for path in [self.cfg, self.site / "notebooklm/__init__.py", self.cli]:
            with self.subTest(path=path.name):
                raw = path.read_bytes()
                path.write_bytes(b"altered")
                self.assertEqual(self.preview()[0], 1)
                path.write_bytes(raw)

    def test_old_owned_workflow_may_upgrade_but_cannot_pass_verification(self):
        self.fixture()
        current = {k.replace("skills_data/", "skills/"): (self.package / k).read_bytes()
                   for k in self.spec["research_module_sha256"] if k.startswith("skills_data/")}
        self.assertEqual(len(current), 3)
        manifest = self.home / "machine-setup/research-ownership.json"

        def status():
            with patch.object(verify, "profile", return_value=self.spec), \
                 patch.object(verify, "check_skill_deployment", return_value=[]), \
                 patch.object(verify, "command_check", return_value={"status": "PASS"}), \
                 patch.object(verify.shutil, "which", return_value=None):
                return verify.verify(self.home, sandbox=False)["findings"][0]["status"]

        machine_profile.deploy(self.home, {k: b"older" for k in current}, apply=True)
        self.assertEqual(self.preview()[0], 0)
        self.assertEqual(status(), "FAIL")
        self.assertTrue(all(a.startswith("update ") for a in machine_profile.deploy(self.home, current, apply=False)))
        machine_profile.deploy(self.home, current, apply=True)
        self.assertEqual(status(), "PASS")
        original = manifest.read_bytes()
        for key in current:
            with self.subTest(name=key):
                journal = json.loads(original)
                del journal["files"][key]
                manifest.write_text(json.dumps(journal))
                self.assertEqual(status(), "FAIL")
                manifest.write_bytes(original)
                path = self.home / key
                path.write_bytes(b"edited locally")
                self.assertEqual(status(), "FAIL")
                with self.assertRaisesRegex(ValueError, "collision"):
                    machine_profile.deploy(self.home, current, apply=False)
                self.assertEqual(path.read_bytes(), b"edited locally")
                path.write_bytes(current[key])

    def test_existing_runtime_must_pass_the_offline_probe_before_setup(self):
        self.fixture()
        with patch.object(setup.shutil, "which", return_value="npm"), \
             patch.object(setup, "run", side_effect=RuntimeError("probe failed")) as child, \
             patch.object(setup, "desired_research_files", side_effect=AssertionError("fetch")), \
             self.assertRaisesRegex(RuntimeError, "probe failed"):
            setup.install(self.home, self.spec, "unused")
        self.assertIn("--research", child.call_args.args[0])
        self.assertFalse((self.home / "tmp").exists())

    def test_sdk_shadow_is_refused_before_import(self):
        self.fixture()
        with patch.object(runtime_probe.sys, "prefix", str(self.runtime)), \
             patch.object(runtime_probe.sys, "executable", str(self.python)), \
             patch.object(runtime_probe.sysconfig, "get_path", return_value=str(self.site)), \
             patch.object(runtime_probe.importlib.util, "find_spec") as lookup, \
             patch.object(runtime_probe.importlib, "import_module", side_effect=AssertionError("import")):
            lookup.side_effect = [type("Hub", (), {"origin": str(self.package / "__init__.py")}),
                                  type("Shadow", (), {"origin": str(self.home / "notebooklm.py")})]
            with self.assertRaisesRegex(RuntimeError, "notebooklm import origin"):
                runtime_probe.probe(self.runtime, True)


class PosixLauncherTests(unittest.TestCase):
    @staticmethod
    def trampoline(argument):
        return (b"#!/bin/sh\n'''exec' " + argument + b' "$0" "$@"\n'
                b"' '''\nimport sys\n")

    def test_pip_direct_space_long_and_quoted_apostrophe(self):
        bound = setup.research_identity._posix_launcher_bound
        direct = b"/tmp/venv/bin/python"
        self.assertTrue(bound(b"#!" + direct + b"\nimport sys\n", direct))
        long = b"/tmp/" + b"x" * 140 + b"/bin/python"
        self.assertTrue(bound(self.trampoline(long), long))
        for path in (b"/tmp/two words/bin/python", b"/tmp/Pat's files/bin/python"):
            self.assertTrue(bound(self.trampoline(b'"' + path + b'"'), path))
            self.assertFalse(bound(self.trampoline(path), path))
            self.assertFalse(bound(b"#!" + path + b"\n", path))

    def test_wrong_interpreter_arguments_or_shell_commands_are_refused(self):
        bound = setup.research_identity._posix_launcher_bound
        path = b"/tmp/my home/bin/python"
        good = self.trampoline(b'"' + path + b'"')
        for bad in (
            b"#!/other/python\n", self.trampoline(b'"/other/python"'),
            good.replace(b"exec'", b"exec' env"),
            good.replace(b' "$0"', b' -I "$0"'),
            good.replace(b' "$@"', b' "$@"; false'),
            good.replace(b' "$@"', b""),
            good.replace(b"/bin/sh\n", b"/bin/sh\nfalse\n"),
            good.replace(b"' '''\n", b"' '''; false\n"),
        ):
            with self.subTest(launcher=bad):
                self.assertFalse(bound(bad, path))

    def test_matching_but_shell_active_path_is_not_literal(self):
        bound = setup.research_identity._posix_launcher_bound
        for special in (b"$HOME", b"$(false)", b"`false`", b'"', b"\\", b"\n", b"'''"):
            path = b"/tmp/my home/" + special + b"/bin/python"
            self.assertFalse(bound(self.trampoline(b'"' + path + b'"'), path))
        for special in (b";", b"|", b"&", b"*", b"'", b"\t", b"\n"):
            path = b"/tmp/" + b"x" * 140 + special + b"/bin/python"
            self.assertFalse(bound(self.trampoline(path), path))
