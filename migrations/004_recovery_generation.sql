-- A restored snapshot can reuse IDs for work performed after the backup.
-- The operator rotates this value on restore, never on a normal restart.
CREATE TABLE recovery_state (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    generation uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO recovery_state DEFAULT VALUES;
