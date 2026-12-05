CREATE TABLE IF NOT EXISTS equipment_items (
  equipment_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  author_id integer NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
  name varchar(100) NOT NULL,
  purpose text NOT NULL,
  muscle_groups varchar(200) NOT NULL,
  max_load numeric(10,2) CHECK(max_load IS NULL OR max_load>0),
  load_unit varchar(5) NOT NULL DEFAULT 'kg' CHECK(load_unit IN ('kg','lb')),
  instructions text NOT NULL,
  photo varchar(100),
  archived boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE exercises ADD COLUMN IF NOT EXISTS equipment_id integer REFERENCES equipment_items(equipment_id) ON DELETE RESTRICT;
CREATE INDEX IF NOT EXISTS ix_exercise_equipment ON exercises(equipment_id);

DROP TRIGGER IF EXISTS audit_equipment_items ON equipment_items;
CREATE TRIGGER audit_equipment_items AFTER INSERT OR UPDATE OR DELETE ON equipment_items FOR EACH ROW EXECUTE FUNCTION trg_audit_row('equipment_id');
