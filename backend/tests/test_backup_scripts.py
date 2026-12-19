"""Tests for backup and restore scripts.

These tests validate file existence, safety patterns, and metadata format.
They do NOT connect to any database or execute PowerShell commands.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

BACKUP_DIR = Path(__file__).resolve().parents[1] / "scripts" / "backup"


class TestBackupScriptExistence:
    """Verify all required backup scripts exist."""

    def test_backup_postgres_exists(self):
        assert (BACKUP_DIR / "backup-postgres.ps1").is_file()

    def test_verify_backup_exists(self):
        assert (BACKUP_DIR / "verify-backup.ps1").is_file()

    def test_inspect_backup_exists(self):
        assert (BACKUP_DIR / "inspect-backup.ps1").is_file()

    def test_restore_postgres_exists(self):
        assert (BACKUP_DIR / "restore-postgres.ps1").is_file()

    def test_verify_rls_exists(self):
        assert (BACKUP_DIR / "verify-rls.ps1").is_file()

    def test_verify_data_exists(self):
        assert (BACKUP_DIR / "verify-data.ps1").is_file()

    def test_setup_scheduled_task_exists(self):
        assert (BACKUP_DIR / "setup-scheduled-task.ps1").is_file()

    def test_backup_config_example_exists(self):
        assert (BACKUP_DIR / "backup-config.example.json").is_file()

    def test_readme_exists(self):
        assert (BACKUP_DIR / "README.md").is_file()

    def test_supabase_auth_compat_exists(self):
        assert (BACKUP_DIR / "supabase-auth-compat.sql").is_file()


class TestBackupScriptSafety:
    """Verify backup scripts contain required safety patterns."""

    def _read_script(self, name: str) -> str:
        return (BACKUP_DIR / name).read_text(encoding="utf-8")

    def test_backup_uses_custom_format(self):
        content = self._read_script("backup-postgres.ps1")
        assert "--format" in content
        assert "custom" in content

    def test_backup_captures_exit_code(self):
        content = self._read_script("backup-postgres.ps1")
        assert "ExitCode" in content
        assert "exit 1" in content or "throw" in content.lower()

    def test_backup_verifies_archive(self):
        content = self._read_script("backup-postgres.ps1")
        assert "pg_restore" in content
        assert "--list" in content

    def test_backup_calculates_sha256(self):
        content = self._read_script("backup-postgres.ps1")
        assert "SHA256" in content or "sha256" in content.lower()

    def test_backup_generates_metadata(self):
        content = self._read_script("backup-postgres.ps1")
        assert "ConvertTo-Json" in content
        assert "metadata" in content.lower()

    def test_backup_rejects_overwrite(self):
        content = self._read_script("backup-postgres.ps1")
        assert "already exists" in content
        assert "-Force" in content or "Force" in content

    def test_backup_uses_temp_files(self):
        content = self._read_script("backup-postgres.ps1")
        assert "TempDir" in content or "temp" in content.lower()

    def test_backup_never_deletes_previous(self):
        content = self._read_script("backup-postgres.ps1")
        assert "NOT been modified" in content or "not modified" in content.lower()

    def test_backup_no_visible_password_arg(self):
        content = self._read_script("backup-postgres.ps1")
        # Password should be passed via PGPASSWORD env var, not as --password arg
        assert "--password" not in content
        assert "PGPASSWORD" in content

    def test_backup_stops_on_failure(self):
        content = self._read_script("backup-postgres.ps1")
        assert "$ErrorActionPreference" in content
        assert '"Stop"' in content or "'Stop'" in content


class TestRestoreScriptSafety:
    """Verify restore script contains required safety patterns."""

    def _read_script(self, name: str) -> str:
        return (BACKUP_DIR / name).read_text(encoding="utf-8")

    def test_restore_requires_test_database(self):
        content = self._read_script("restore-postgres.ps1")
        assert "TestDatabase" in content
        assert "Mandatory" in content

    def test_restore_rejects_production_hosts(self):
        content = self._read_script("restore-postgres.ps1")
        assert "supabase.co" in content
        assert "supabase.com" in content
        assert "REJECTED" in content

    def test_restore_rejects_prod_in_name(self):
        content = self._read_script("restore-postgres.ps1")
        assert "prod" in content

    def test_restore_requires_test_in_name(self):
        content = self._read_script("restore-postgres.ps1")
        assert "test" in content
        assert "restore" in content

    def test_restore_confirms_before_drop(self):
        content = self._read_script("restore-postgres.ps1")
        assert "Read-Host" in content or "confirmation" in content.lower()

    def test_restore_checks_version(self):
        content = self._read_script("restore-postgres.ps1")
        assert "version" in content.lower()

    def test_restore_captures_output(self):
        content = self._read_script("restore-postgres.ps1")
        assert "RedirectStandard" in content or "restore.log" in content

    def test_restore_generates_report(self):
        content = self._read_script("restore-postgres.ps1")
        assert "ConvertTo-Json" in content
        assert "report" in content.lower()

    def test_restore_safe_test_mode(self):
        content = self._read_script("restore-postgres.ps1")
        assert "SafeTestMode" in content

    def test_restore_rejects_supabase_project_ref(self):
        content = self._read_script("restore-postgres.ps1")
        assert "rencjjddyidjotnrwole" in content


class TestVerifyBackupScript:
    """Verify backup verification script contains required checks."""

    def _read_script(self, name: str) -> str:
        return (BACKUP_DIR / name).read_text(encoding="utf-8")

    def test_verify_checks_file_exists(self):
        content = self._read_script("verify-backup.ps1")
        assert "Test-Path" in content
        assert "File exists" in content

    def test_verify_checks_file_size(self):
        content = self._read_script("verify-backup.ps1")
        assert "File size" in content or "file_size" in content

    def test_verify_checks_sha256(self):
        content = self._read_script("verify-backup.ps1")
        assert "SHA256" in content or "sha256" in content.lower()

    def test_verify_checks_pg_restore(self):
        content = self._read_script("verify-backup.ps1")
        assert "pg_restore" in content
        assert "--list" in content

    def test_verify_checks_tables(self):
        content = self._read_script("verify-backup.ps1")
        assert "tables" in content.lower() or "Tables" in content

    def test_verify_checks_data_entries(self):
        content = self._read_script("verify-backup.ps1")
        assert "data" in content.lower()

    def test_verify_checks_truncation(self):
        content = self._read_script("verify-backup.ps1")
        assert "truncat" in content.lower()

    def test_verify_returns_nonzero_on_failure(self):
        content = self._read_script("verify-backup.ps1")
        assert "exit" in content.lower()


class TestInspectBackupScript:
    """Verify inspection script contains required sections."""

    def _read_script(self, name: str) -> str:
        return (BACKUP_DIR / name).read_text(encoding="utf-8")

    def test_inspect_lists_tables(self):
        content = self._read_script("inspect-backup.ps1")
        assert "tables" in content.lower()

    def test_inspect_lists_functions(self):
        content = self._read_script("inspect-backup.ps1")
        assert "functions" in content.lower() or "FUNCTION" in content

    def test_inspect_lists_indexes(self):
        content = self._read_script("inspect-backup.ps1")
        assert "indexes" in content.lower() or "INDEX" in content

    def test_inspect_lists_constraints(self):
        content = self._read_script("inspect-backup.ps1")
        assert "constraints" in content.lower() or "CONSTRAINT" in content

    def test_inspect_lists_policies(self):
        content = self._read_script("inspect-backup.ps1")
        assert "policies" in content.lower() or "POLICY" in content

    def test_inspect_lists_sequences(self):
        content = self._read_script("inspect-backup.ps1")
        assert "sequences" in content.lower() or "SEQUENCE" in content

    def test_inspect_lists_extensions(self):
        content = self._read_script("inspect-backup.ps1")
        assert "extensions" in content.lower() or "EXTENSION" in content

    def test_inspect_lists_triggers(self):
        content = self._read_script("inspect-backup.ps1")
        assert "triggers" in content.lower() or "TRIGGER" in content


class TestBackupConfigExample:
    """Verify backup config example is valid JSON."""

    def test_config_is_valid_json(self):
        config_path = BACKUP_DIR / "backup-config.example.json"
        content = config_path.read_text(encoding="utf-8")
        config = json.loads(content)
        assert "backup" in config
        assert "connection" in config
        assert "verification" in config
        assert "restore" in config

    def test_config_has_expected_tables(self):
        config_path = BACKUP_DIR / "backup-config.example.json"
        content = config_path.read_text(encoding="utf-8")
        config = json.loads(content)
        tables = config["verification"]["expected_tables"]
        assert len(tables) == 13
        assert "profiles" in tables
        assert "conversations" in tables
        assert "messages" in tables

    def test_config_no_real_credentials(self):
        config_path = BACKUP_DIR / "backup-config.example.json"
        content = config_path.read_text(encoding="utf-8")
        # Should not contain real passwords or connection strings
        assert "password123" not in content
        assert "TestPass" not in content
        # Should use placeholders
        assert "<password>" in content or "<user>" in content


class TestSupabaseAuthCompat:
    """Verify Supabase Auth compatibility fixture."""

    def test_compat_file_exists(self):
        assert (BACKUP_DIR / "supabase-auth-compat.sql").is_file()

    def test_compat_is_test_only(self):
        content = (BACKUP_DIR / "supabase-auth-compat.sql").read_text(encoding="utf-8")
        assert "TEST ONLY" in content or "TEST-ONLY" in content
        assert "NOT" in content  # Should state limitations

    def test_compat_creates_auth_schema(self):
        content = (BACKUP_DIR / "supabase-auth-compat.sql").read_text(encoding="utf-8")
        assert "CREATE SCHEMA" in content
        assert "auth" in content

    def test_compat_creates_users_table(self):
        content = (BACKUP_DIR / "supabase-auth-compat.sql").read_text(encoding="utf-8")
        assert "auth.users" in content
        assert "CREATE TABLE" in content

    def test_compat_creates_uid_function(self):
        content = (BACKUP_DIR / "supabase-auth-compat.sql").read_text(encoding="utf-8")
        assert "auth.uid()" in content

    def test_compat_warns_not_production(self):
        content = (BACKUP_DIR / "supabase-auth-compat.sql").read_text(encoding="utf-8")
        assert "production" in content.lower()
        assert "NEVER" in content


class TestDocumentationExists:
    """Verify documentation files exist."""

    def test_backup_and_recovery_exists(self):
        docs_dir = Path(__file__).resolve().parents[2] / "docs" / "operations"
        assert (docs_dir / "BACKUP_AND_RECOVERY.md").is_file()

    def test_disaster_recovery_checklist_exists(self):
        docs_dir = Path(__file__).resolve().parents[2] / "docs" / "operations"
        assert (docs_dir / "DISASTER_RECOVERY_CHECKLIST.md").is_file()

    def test_backup_scope_exists(self):
        docs_dir = Path(__file__).resolve().parents[2] / "docs" / "operations"
        assert (docs_dir / "BACKUP_SCOPE.md").is_file()


class TestGitignoreBackupRules:
    """Verify .gitignore includes backup file patterns."""

    def test_gitignore_has_dump_pattern(self):
        gitignore = Path(__file__).resolve().parents[2] / ".gitignore"
        content = gitignore.read_text(encoding="utf-8")
        assert "*.dump" in content

    def test_gitignore_has_backup_dir(self):
        gitignore = Path(__file__).resolve().parents[2] / ".gitignore"
        content = gitignore.read_text(encoding="utf-8")
        assert "Emberline-Backups" in content or "backups/" in content

    def test_gitignore_has_restore_reports(self):
        gitignore = Path(__file__).resolve().parents[2] / ".gitignore"
        content = gitignore.read_text(encoding="utf-8")
        assert "restore-reports" in content
