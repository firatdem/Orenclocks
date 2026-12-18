-- Executed only by the Postgres image when it initializes an empty data directory.
CREATE EXTENSION IF NOT EXISTS btree_gist;
\getenv app_password APP_DB_PASSWORD
CREATE ROLE orenclocks LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE orenclocks TO orenclocks;
GRANT USAGE, CREATE ON SCHEMA public TO orenclocks;
