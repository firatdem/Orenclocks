-- Existing jobs, phases and user accounts need no backfill.
ALTER TABLE jobs
    ADD COLUMN job_number text CHECK (length(job_number) BETWEEN 1 AND 40),
    ADD COLUMN site_address text CHECK (length(site_address) BETWEEN 1 AND 250);
ALTER TABLE phases ADD COLUMN code text CHECK (length(code) BETWEEN 1 AND 40);
ALTER TABLE users ADD COLUMN email text CHECK (length(email) BETWEEN 3 AND 254);

-- Archived items retain their identifiers so an old record never changes meaning.
CREATE UNIQUE INDEX jobs_number_per_org ON jobs (org_id, lower(job_number))
    WHERE job_number IS NOT NULL;
CREATE UNIQUE INDEX phases_code_per_org ON phases (org_id, lower(code))
    WHERE code IS NOT NULL;
