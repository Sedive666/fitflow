CREATE TABLE IF NOT EXISTS user_activity_days (
  user_id integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  activity_date date NOT NULL DEFAULT CURRENT_DATE,
  PRIMARY KEY(user_id,activity_date)
);
INSERT INTO user_activity_days(user_id,activity_date)
SELECT DISTINCT user_id,last_activity::date FROM user_activity_sessions
ON CONFLICT DO NOTHING;