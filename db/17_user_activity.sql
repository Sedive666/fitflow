CREATE TABLE IF NOT EXISTS user_activity_sessions (
  session_id uuid PRIMARY KEY,
  user_id integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  last_activity timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_activity_user_time ON user_activity_sessions(user_id,last_activity DESC);
