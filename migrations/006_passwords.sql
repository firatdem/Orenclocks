-- Existing users keep their passwords. Setup-created accounts and resets
-- explicitly set this flag. The bootstrap owner chooses their own password.
ALTER TABLE users ADD COLUMN must_change_password boolean NOT NULL DEFAULT false;

-- Pre-upgrade sessions have no reliable activity timestamp. Expire these
-- without altering any accounts or time records. Prune removes them later.
ALTER TABLE sessions ADD COLUMN last_seen_at timestamptz NOT NULL DEFAULT '-infinity';
ALTER TABLE sessions ALTER COLUMN last_seen_at SET DEFAULT clock_timestamp();
