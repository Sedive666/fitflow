CREATE TABLE IF NOT EXISTS workout_ratings (
  rating_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  workout_id integer NOT NULL REFERENCES workouts(workout_id) ON DELETE CASCADE,
  user_id integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  score integer NOT NULL CHECK(score BETWEEN 1 AND 5),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(workout_id,user_id)
);
DROP TRIGGER IF EXISTS audit_workout_ratings ON workout_ratings;
CREATE TRIGGER audit_workout_ratings AFTER INSERT OR UPDATE OR DELETE ON workout_ratings FOR EACH ROW EXECUTE FUNCTION trg_audit_row('rating_id');
