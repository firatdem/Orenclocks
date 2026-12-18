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

    def test_restore_detects_pending_migrations_even_after_generation_setup(self):
        migrations = self.root / "migrations"
        migrations.mkdir()
        files = ["001_initial.sql", clock.GENERATION_MIGRATION, "005_audit_history.sql"]
        for name in files:
            (migrations / name).touch()
        stack = Mock()
        stack.sql.return_value = "\n".join(files[:-1])
        self.assertTrue(clock.has_pending_migrations(stack))
        stack.sql.return_value = "\n".join(files)
        self.assertFalse(clock.has_pending_migrations(stack))
        for history in ("", files[-1], "\n".join(files + ["006_unknown.sql"])):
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
