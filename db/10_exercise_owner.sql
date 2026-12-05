-- Ранее созданные упражнения остаются общими; новые могут принадлежать тренеру.
ALTER TABLE exercises ADD COLUMN IF NOT EXISTS author_id integer REFERENCES users(user_id) ON DELETE RESTRICT;
