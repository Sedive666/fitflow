ALTER TABLE blog_videos ADD COLUMN IF NOT EXISTS workout_id integer REFERENCES workouts(workout_id) ON DELETE RESTRICT;
ALTER TABLE blog_videos ADD COLUMN IF NOT EXISTS cover_image varchar(255);
ALTER TABLE blog_videos ALTER COLUMN video_url DROP NOT NULL;
ALTER TABLE blog_videos ALTER COLUMN duration_seconds DROP NOT NULL;
ALTER TABLE blog_videos DROP CONSTRAINT IF EXISTS ck_video_duration;
ALTER TABLE blog_videos ADD CONSTRAINT ck_video_duration CHECK (
  (workout_id IS NULL AND duration_seconds IS NOT NULL AND duration_seconds BETWEEN 1 AND 60 AND video_url IS NOT NULL)
  OR (workout_id IS NOT NULL AND ((video_url IS NULL AND duration_seconds IS NULL)
       OR (video_url IS NOT NULL AND duration_seconds IS NOT NULL AND duration_seconds > 0)))
);
ALTER TABLE blog_videos ADD CONSTRAINT ck_workout_media_content CHECK (
  workout_id IS NULL OR video_url IS NOT NULL OR cover_image IS NOT NULL
);
UPDATE roles SET name='blogger', description='Блогер'
 WHERE name='ai_blogger' AND NOT EXISTS (SELECT 1 FROM roles WHERE name='blogger');
