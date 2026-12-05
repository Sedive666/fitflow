ALTER TABLE users ADD COLUMN IF NOT EXISTS birth_date date;
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone varchar(30);

WITH days(code, position, title) AS (VALUES
 ('FREE-START',3,'Тренировка всего тела'),
 ('MOVE-BETTER',2,'Мобильность и осанка'), ('MOVE-BETTER',3,'Баланс и контроль'),
 ('GYM-POWER',2,'Грудь и плечи'), ('GYM-POWER',3,'Ноги'),
 ('GYM-POWER',4,'Спина и кор'), ('GYM-POWER',5,'Всё тело'))
INSERT INTO workouts(course_id, title, day_number, position)
SELECT c.course_id, d.title, d.position, d.position FROM days d JOIN courses c ON c.course_code=d.code
ON CONFLICT (course_id, position) DO NOTHING;

WITH additions(code, day, exercise, sets, reps, rest, pos) AS (VALUES
 ('FREE-START',3,'Приседания',3,12,60,1),('FREE-START',3,'Отжимания',3,10,60,2),('FREE-START',3,'Ягодичный мостик',3,12,45,3),('FREE-START',3,'Птица-собака',2,8,30,4),
 ('MOVE-BETTER',2,'Кошка-корова',2,8,30,1),('MOVE-BETTER',2,'Повороты корпуса лёжа',2,8,30,2),('MOVE-BETTER',2,'Ягодичный мостик',2,10,30,3),
 ('MOVE-BETTER',3,'Баланс на одной ноге',2,8,30,1),('MOVE-BETTER',3,'Птица-собака',2,8,30,2),('MOVE-BETTER',3,'Выпады назад',2,8,30,3),
 ('GYM-POWER',2,'Отжимания',3,10,75,1),('GYM-POWER',2,'Отжимания узким хватом',3,8,75,2),('GYM-POWER',2,'Планка',3,30,45,3),
 ('GYM-POWER',3,'Приседания',4,12,90,1),('GYM-POWER',3,'Румынская тяга',3,10,90,2),('GYM-POWER',3,'Выпады назад',3,8,60,3),
 ('GYM-POWER',4,'Тяга гантели',3,10,90,1),('GYM-POWER',4,'Тяга блока к поясу',3,12,75,2),('GYM-POWER',4,'Птица-собака',3,8,45,3),
 ('GYM-POWER',5,'Приседания',3,12,60,1),('GYM-POWER',5,'Тяга верхнего блока',3,10,75,2),('GYM-POWER',5,'Отжимания',3,10,60,3),('GYM-POWER',5,'Ягодичный мостик',3,12,45,4))
INSERT INTO workout_exercises(workout_id,exercise_id,sets,reps,rest_seconds,position)
SELECT w.workout_id, e.exercise_id, a.sets,a.reps,a.rest,a.pos
FROM additions a JOIN courses c ON c.course_code=a.code JOIN workouts w ON w.course_id=c.course_id AND w.position=a.day
JOIN LATERAL (SELECT exercise_id FROM exercises WHERE name=a.exercise ORDER BY exercise_id LIMIT 1) e ON true
ON CONFLICT DO NOTHING;
