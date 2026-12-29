-- Only for the freshly migrated, disposable Gunicorn verification database.
-- One deadline already passed. The second tests a timer wake-up without a punch.
INSERT INTO organizations(name, timezone) VALUES ('Example Studio', 'UTC');
INSERT INTO users(org_id, username, display_name, role, password_hash)
    SELECT id, u.username, u.username, 'worker', 'no-login'
    FROM organizations CROSS JOIN (VALUES ('early'), ('later')) AS u(username);
INSERT INTO jobs(org_id, name, auto_close_time)
    SELECT id, 'Workshop', time '18:00' FROM organizations;
INSERT INTO phases(org_id, name) SELECT id, 'Assembly' FROM organizations;
INSERT INTO job_phases(org_id, job_id, phase_id)
    SELECT j.org_id, j.id, p.id FROM jobs j JOIN phases p USING (org_id);
INSERT INTO time_entries(org_id, worker_id, job_id, phase_id, started_at, auto_close_at)
    SELECT u.org_id, u.id, jp.job_id, jp.phase_id, now() - interval '2 hours',
           now() + CASE WHEN u.username = 'early' THEN interval '-1 hour' ELSE interval '4 seconds' END
    FROM users u JOIN job_phases jp USING (org_id);
