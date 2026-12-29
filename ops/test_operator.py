"""Filesystem and command safety checks. No Docker daemon or server needed."""

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ops import clock


class OperatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / ".env"
        for name, path in (("ROOT", self.root), ("CONFIG", self.config)):
            change = patch.object(clock, name, path)
            change.start()
            self.addCleanup(change.stop)

    def initialize(self, source=None):
        output = io.StringIO()
        with redirect_stdout(output):
            clock.init(SimpleNamespace(production=True, port=8000, recover_config=source))
        settings = clock.settings_from(self.config)
        for key in ("ORENCLOCKS_DB_ADMIN_PASSWORD", "ORENCLOCKS_DB_PASSWORD",
                    "ORENCLOCKS_SECRET_KEY"):
            self.assertNotIn(settings[key], output.getvalue())
        return settings

    def test_init_keeps_existing_configuration(self):
        settings = self.initialize()
        with self.assertRaises(SystemExit):
            self.initialize()
        self.assertEqual(clock.settings_from(self.config), settings)
        self.assertEqual(settings["ORENCLOCKS_COOKIE_SECURE"], "1")
        self.assertNotEqual(settings["ORENCLOCKS_DB_ADMIN_PASSWORD"],
                            settings["ORENCLOCKS_DB_PASSWORD"])

    def test_recovery_copies_only_signing_key(self):
        original = self.initialize()
        source = self.config.rename(self.root / "original.env")
        recovered = self.initialize(source)
        self.assertEqual(original["ORENCLOCKS_SECRET_KEY"], recovered["ORENCLOCKS_SECRET_KEY"])
        for key in ("ORENCLOCKS_PROJECT", "ORENCLOCKS_DB_PASSWORD", "ORENCLOCKS_DB_ADMIN_PASSWORD"):
            self.assertNotEqual(original[key], recovered[key])

    def test_config_check_accepts_generated_config_and_validates_compose_quietly(self):
        original = self.initialize()
        self.config.write_text("# Local checkout\n\n" + self.config.read_text(encoding="ascii"), encoding="ascii")
        output = io.StringIO()
        with (patch.object(clock.sys, "argv", ["clock.py", "config-check"]),
              patch.object(clock.subprocess, "run") as run, redirect_stdout(output)):
            clock.main()
        self.assertEqual(run.call_args.args[0][-2:], ["config", "--quiet"])
        self.assertIn(original["ORENCLOCKS_PROJECT"], run.call_args.args[0])
        for field in clock.SECRET_FIELDS:
            self.assertNotIn(original[field], output.getvalue())
            self.assertNotIn(original[field], run.call_args.args[0])

    def test_invalid_config_fails_before_docker_and_never_echoes_values(self):
        settings = self.initialize()
        valid = self.config.read_text(encoding="ascii")
        sentinel = "sensitive-test-value"
        malformed = [
            valid + "ORENCLOCKS_PORT=8100\n",
            valid + "ORENCLOCKS_SECRET_KEY=" + sentinel + "\n",
            valid + "export ORENCLOCKS_PROJECT=" + sentinel + "\n",
            valid + "COMPOSE_PROJECT_NAME=" + sentinel + "\n",
            valid + sentinel + "\n",
            valid.replace("ORENCLOCKS_PORT=8000", "ORENCLOCKS_PORT=65536"),
            valid.replace(settings["ORENCLOCKS_DB_PASSWORD"], settings["ORENCLOCKS_SECRET_KEY"]),
        ]
        for field in clock.SECRET_FIELDS:
            malformed.append(valid.replace(f"{field}={settings[field]}\n", ""))
            for invalid in ("", "x", sentinel, "a" * 63, "a" * 65, "z" * 64):
                malformed.append(valid.replace(settings[field], invalid))
        output = io.StringIO()
        with (patch.object(clock.sys, "argv", ["clock.py", "config-check"]),
              patch.object(clock.subprocess, "run") as run, redirect_stdout(output)):
            for index, contents in enumerate(malformed):
                self.config.write_text(contents, encoding="ascii")
                with self.assertRaises(SystemExit, msg=f"Invalid configuration case {index}") as error:
                    clock.main()
                self.assertNotIn(sentinel, str(error.exception))
        run.assert_not_called()
        self.assertEqual(output.getvalue(), "")

    def test_ambiguous_recovery_key_does_not_create_configuration(self):
        self.initialize()
        source = self.config.rename(self.root / "original.env")
        with source.open("a", encoding="ascii") as handle:
            handle.write("ORENCLOCKS_SECRET_KEY=" + "0" * 64 + "\n")
        with self.assertRaisesRegex(SystemExit, "Duplicate"):
            self.initialize(source)
        self.assertFalse(self.config.exists())

    @staticmethod
    def app_stack(running="app-id\n", address="127.0.0.1:8100\n", admin="t"):
        stack = Mock()
        stack.side_effect = [SimpleNamespace(stdout=running), SimpleNamespace(stdout=address)]
        stack.sql.return_value = admin
        return stack

    def test_verify_checks_this_project_admin_and_expected_health_bodies(self):
        stack = self.app_stack()
        with patch.object(clock, "HTTPConnection") as http, redirect_stdout(io.StringIO()):
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "application/json; charset=utf-8"
            response.read.side_effect = [b'{"status":"live"}\n', b'{"status":"ready"}\n']
            clock.verify(stack, 8100)
        self.assertEqual(stack.call_args_list[0].args, ("ps", "--quiet", "--status", "running", "app"))
        self.assertEqual(stack.call_args_list[1].args, ("port", "app", "8000"))
        stack.app.assert_called_once_with("check")
        query = stack.sql.call_args.args[0]
        self.assertIn("u.active", query)
        self.assertIn("u.role = 'admin'", query)
        self.assertEqual([c.args for c in http.call_args_list], [("127.0.0.1", 8100)] * 2)
        self.assertEqual([c.args for c in http.return_value.request.call_args_list],
                         [("GET", "/health/live"), ("GET", "/health/ready")])
        self.assertEqual(http.return_value.close.call_count, 2)

    def test_verify_rejects_missing_app_wrong_binding_and_skipped_bootstrap(self):
        with patch.object(clock, "HTTPConnection") as http:
            for stack in (self.app_stack(running=""), self.app_stack(running="one\ntwo\n"),
                          self.app_stack(address="0.0.0.0:8100"), self.app_stack(address="127.0.0.1:8000"),
                          self.app_stack(admin="f")):
                with self.assertRaises(SystemExit):
                    clock.verify(stack, 8100)
            http.assert_not_called()

    def test_health_does_not_accept_unrelated_http_success_or_log_response_body(self):
        valid = b'{"status":"ready"}'
        for status, mime, body in (
            (503, "application/json", valid),
            (200, "text/html", valid),
            (200, "application/json", b"sensitive-test-value"),
            (200, "application/json", b'{"status":"live"}'),
            (200, "application/json", b'{"status":"ready","more":"sensitive-test-value"}'),
            (200, "application/json", valid + b" " * 1024),
            (200, "application/json", b"\xff"),
        ):
            with patch.object(clock, "HTTPConnection") as http:
                response = http.return_value.getresponse.return_value
                response.status = status
                response.getheader.return_value = mime
                response.read.return_value = body
                with self.assertRaises(SystemExit) as error:
                    clock.check_health(8100, "ready")
                self.assertNotIn("sensitive-test-value", str(error.exception))
                http.return_value.close.assert_called_once_with()

    def test_partial_dump_is_never_reported_as_a_backup(self):
        def fail(*args, stdout):
            stdout.write(b"incomplete")
            raise subprocess.CalledProcessError(1, "pg_dump")

        with self.assertRaises(subprocess.CalledProcessError):
            clock.backup(fail)
        self.assertEqual(list((self.root / "backups").iterdir()), [])

    def test_restore_refuses_a_nonempty_destination(self):
        stack = Mock()
        stack.sql.return_value = "1"
        with self.assertRaises(SystemExit):
            clock.restore(stack, self.root / "example.dump")
        stack.assert_not_called()

    def test_backup_excludes_live_sessions_and_recovery_generation(self):
        def dump(*args, stdout):
            self.assertIn("--exclude-table-data=public.sessions", args)
            self.assertIn("--exclude-table-data=public.recovery_state", args)
            stdout.write(b"fictional archive")

        with redirect_stdout(io.StringIO()):
            clock.backup(dump)

    def test_restore_counts_approvals_only_for_archives_with_job_rules(self):
        archive = self.root / "check.dump"
        archive.write_bytes(b"fictional archive")
        for has_rules in (True, False):
            stack = Mock()
            stack.sql.side_effect = lambda sql, rules=has_rules: "t" if rules and clock.RULES_MIGRATION in sql else "0"
            with redirect_stdout(io.StringIO()) as output:
                clock.restore(stack, archive)
            self.assertEqual("overtime_approvals rows = 0" in output.getvalue(), has_rules)

    def test_restore_detects_pending_migrations_even_after_generation_setup(self):
        migrations = self.root / "migrations"
        migrations.mkdir()
        files = ["001_initial.sql", "002_operator_audit.sql", "003_active_worker.sql",
                 clock.GENERATION_MIGRATION, "005_audit_history.sql", "006_passwords.sql",
                 "007_admin_directory.sql", "008_job_time_rules.sql"]
        for name in files:
            (migrations / name).touch()
        stack = Mock()
        for earlier in (3, 4, 5, 6, 7):
            stack.sql.return_value = "\n".join(files[:earlier])
            self.assertTrue(clock.has_pending_migrations(stack))
        stack.sql.return_value = "\n".join(files)
        self.assertFalse(clock.has_pending_migrations(stack))
        for history in ("", files[-1], "\n".join(files + ["009_unknown.sql"])):
            stack.sql.return_value = history
            with self.assertRaises(SystemExit):
                clock.has_pending_migrations(stack)

    def test_restore_rotates_generation_only_for_migrated_archives(self):
        archive = self.root / "sample.dump"
        archive.write_bytes(b"fictional archive")
        for migrated in (False, True):
            stack = Mock()
            stack.sql.side_effect = lambda query, include=migrated: (
                "t" if include and clock.GENERATION_MIGRATION in query else "0"
            )
            output = io.StringIO()
            with self.subTest(migrated=migrated), redirect_stdout(output):
                self.assertEqual(clock.restore(stack, archive), migrated)
                calls = [call.args[0] for call in stack.sql.call_args_list]
                self.assertIn("DELETE FROM public.sessions", calls)
                self.assertEqual(sum("gen_random_uuid()" in query for query in calls), int(migrated))
                self.assertIn("login_attempts rows", output.getvalue())
                self.assertEqual("recovery_state rows" in output.getvalue(), migrated)

    def test_sandbox_cleanup_cannot_select_the_installation(self):
        inherited = {"COMPOSE_PROJECT_NAME": "live", "ORENCLOCKS_PROJECT": "live"}
        with (
            patch.dict(os.environ, inherited),
            patch.object(clock.subprocess, "run") as run,
            redirect_stdout(io.StringIO()),
            self.assertRaises(RuntimeError),
            clock.sandbox(),
        ):
            raise RuntimeError("test interrupted")
        command = run.call_args.args[0]
        project = command[command.index("--project-name") + 1]
        self.assertRegex(project, "^orenclocks_check_[a-f0-9]{20}$")
        self.assertIn("down", command)
        self.assertNotIn("live", command)
        for key in inherited:
            self.assertNotIn(key, run.call_args.kwargs["env"])
