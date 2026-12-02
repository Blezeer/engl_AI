CREATE TABLE IF NOT EXISTS users (
    chat_id BIGINT PRIMARY KEY,
    profile_key TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'name'
        CHECK (stage IN ('name', 'age', 'bio', 'test_ready', 'test', 'active')),
    name TEXT,
    age SMALLINT CHECK (age BETWEEN 1 AND 120),
    bio TEXT,
    last_profile_message_id BIGINT,
    level TEXT CHECK (level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    passed_a1 BOOLEAN,
    test_position SMALLINT NOT NULL DEFAULT 0,
    test_score SMALLINT NOT NULL DEFAULT 0,
    turn_count INTEGER NOT NULL DEFAULT 0,
    reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    contact_kind TEXT CHECK (contact_kind IN ('welcome', 'reminder')),
    contact_at TIMESTAMPTZ,
    CHECK ((contact_kind IS NULL) = (contact_at IS NULL))
);

CREATE INDEX IF NOT EXISTS users_contact_due ON users (contact_at)
    WHERE contact_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS messages (
    chat_id BIGINT NOT NULL REFERENCES users (chat_id) ON DELETE CASCADE,
    telegram_message_id BIGINT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    PRIMARY KEY (chat_id, telegram_message_id)
);

