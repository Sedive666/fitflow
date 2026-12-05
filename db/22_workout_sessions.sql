CREATE TABLE IF NOT EXISTS workout_sessions (
  session_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  workout_id integer NOT NULL REFERENCES workouts(workout_id) ON DELETE CASCADE,
  started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
  wellbeing integer CHECK(wellbeing IS NULL OR wellbeing BETWEEN 1 AND 5),
  comment varchar(1000), CHECK(finished_at IS NULL OR finished_at>=started_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_workout_session_active ON workout_sessions(user_id,workout_id) WHERE finished_at IS NULL;
CREATE TABLE IF NOT EXISTS exercise_sessions (
  exercise_session_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id integer NOT NULL REFERENCES workout_sessions(session_id) ON DELETE CASCADE,
  exercise_id integer NOT NULL REFERENCES exercises(exercise_id) ON DELETE RESTRICT,
  started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
  actual_sets integer CHECK(actual_sets BETWEEN 1 AND 10000),
  actual_reps integer CHECK(actual_reps BETWEEN 1 AND 10000),
  weight_kg numeric(8,2) CHECK(weight_kg IS NULL OR weight_kg BETWEEN 0 AND 10000),
  CHECK(finished_at IS NULL OR (finished_at>=started_at AND actual_sets IS NOT NULL AND actual_reps IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_exercise_session_active ON exercise_sessions(session_id,exercise_id) WHERE finished_at IS NULL;
CREATE OR REPLACE FUNCTION audit_session_event() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE rid integer; actor integer;
BEGIN
  rid=COALESCE((to_jsonb(NEW)->>TG_ARGV[0])::integer,(to_jsonb(OLD)->>TG_ARGV[0])::integer);
  actor=NULLIF(current_setting('app.user_id',true),'')::integer;
  PERFORM write_audit(TG_TABLE_NAME,rid,TG_OP,NULL,NULL,NULL,actor);
  IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS audit_workout_session ON workout_sessions;
CREATE TRIGGER audit_workout_session AFTER INSERT OR UPDATE OR DELETE ON workout_sessions FOR EACH ROW EXECUTE FUNCTION audit_session_event('session_id');
DROP TRIGGER IF EXISTS audit_exercise_session ON exercise_sessions;
CREATE TRIGGER audit_exercise_session AFTER INSERT OR UPDATE OR DELETE ON exercise_sessions FOR EACH ROW EXECUTE FUNCTION audit_session_event('exercise_session_id');
