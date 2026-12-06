CREATE TABLE shade_trial_grades (
    code text PRIMARY KEY,
    label text NOT NULL,
    duration_seconds int NOT NULL CHECK (duration_seconds BETWEEN 1 AND 240),
    ordinal int NOT NULL UNIQUE
);

CREATE TABLE shade_retained_samples (
    lot_code text NOT NULL REFERENCES shade_lots(code),
    grade_code text NOT NULL REFERENCES shade_trial_grades(code),
    min_lux float NOT NULL CHECK (min_lux >= 0),
    max_lux float NOT NULL CHECK (max_lux >= 0 AND max_lux >= min_lux),
    sample_count int NOT NULL CHECK (sample_count > 0),
    PRIMARY KEY (lot_code, grade_code)
);

CREATE TABLE shade_lot_frequencies (
    lot_code text PRIMARY KEY REFERENCES shade_lots(code),
    occurrences int NOT NULL CHECK (occurrences >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE shade_trial_sessions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    piece_ref text NOT NULL UNIQUE,
    fixture_code text NOT NULL REFERENCES wall_fixtures(code),
    budget_seconds int NOT NULL DEFAULT 360 CHECK (budget_seconds BETWEEN 1 AND 360),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'identified', 'manual')),
    status_reason text,
    identified_lot text REFERENCES shade_lots(code),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    CHECK (status = 'identified' OR identified_lot IS NULL),
    CHECK (status <> 'identified' OR identified_lot IS NOT NULL),
    CHECK (status = 'manual' OR status_reason IS NULL),
    CHECK (status <> 'manual' OR status_reason IS NOT NULL)
);
CREATE INDEX shade_trial_sessions_open ON shade_trial_sessions(status) WHERE status = 'open';

CREATE TABLE shade_trial_readings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id bigint NOT NULL REFERENCES shade_trial_sessions(id) ON DELETE CASCADE,
    client_ref text NOT NULL,
    grade_code text NOT NULL REFERENCES shade_trial_grades(code),
    lux float NOT NULL CHECK (lux >= 0),
    observed_at timestamptz NOT NULL,
    synced_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, client_ref)
);

CREATE TABLE shade_piece_labels (
    piece_ref text PRIMARY KEY,
    session_id bigint NOT NULL UNIQUE REFERENCES shade_trial_sessions(id),
    lot_code text NOT NULL REFERENCES shade_lots(code),
    fixture_code text NOT NULL REFERENCES wall_fixtures(code),
    label_ref text NOT NULL UNIQUE,
    filled_at timestamptz NOT NULL DEFAULT now()
);
