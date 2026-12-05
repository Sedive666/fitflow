INSERT INTO exercises (name, muscle_group, technique, equipment, difficulty)
SELECT data.*
FROM (VALUES
    ('Ягодичный мостик', 'Ягодицы', 'Поднимай таз, опираясь на пятки. Не прогибай поясницу.', NULL, 'easy'),
    ('Выпады назад', 'Ноги', 'Шагни назад и опусти колено под контролем. Меняй ногу после повторения.', NULL, 'easy'),
    ('Гиперэкстензия лёжа', 'Спина', 'Слегка приподними грудь, держи шею прямо и плавно опустись.', NULL, 'easy'),
    ('Румынская тяга', 'Задняя поверхность бедра', 'Отводи таз назад, веди гантели близко к ногам.', 'Гантели', 'medium'),
    ('Тяга блока к поясу', 'Спина', 'Направляй локти назад и возвращай ручку без рывка.', 'Тренажёр', 'medium'),
    ('Повороты корпуса лёжа', 'Грудной отдел', 'Ляг на бок, согни колени и плавно разворачивай грудную клетку.', NULL, 'easy'),
    ('Кошка-корова', 'Спина', 'На четвереньках мягко округляй и выпрямляй спину.', NULL, 'easy'),
    ('Баланс на одной ноге', 'Ноги и кор', 'Медленно подними колено, сохраняя устойчивость. Меняй ногу.', NULL, 'easy'),
    ('Птица-собака', 'Спина и кор', 'На четвереньках вытяни противоположные руку и ногу. Меняй сторону.', NULL, 'easy')
) AS data (name, muscle_group, technique, equipment, difficulty)
WHERE NOT EXISTS (SELECT 1 FROM exercises e WHERE e.name = data.name);

INSERT INTO workouts (course_id, title, day_number, position)
SELECT course_id, 'Подвижность и устойчивость', 1, 1
FROM courses WHERE course_code = 'MOVE-BETTER'
ON CONFLICT (course_id, position) DO NOTHING;

WITH additions (code, workout_position, exercise_name, sets, reps, rest_seconds, sort) AS (
    VALUES
        ('FREE-START', 1, 'Гиперэкстензия лёжа', 2, 10, 45, 1),
        ('FREE-START', 2, 'Ягодичный мостик', 3, 12, 45, 1),
        ('FREE-START', 2, 'Выпады назад', 2, 8, 45, 2),
        ('GYM-POWER', 1, 'Румынская тяга', 3, 10, 90, 1),
        ('GYM-POWER', 1, 'Тяга блока к поясу', 3, 12, 75, 2),
        ('MOVE-BETTER', 1, 'Кошка-корова', 2, 8, 30, 1),
        ('MOVE-BETTER', 1, 'Повороты корпуса лёжа', 2, 8, 30, 2),
        ('MOVE-BETTER', 1, 'Баланс на одной ноге', 2, 6, 30, 3),
        ('MOVE-BETTER', 1, 'Птица-собака', 2, 8, 30, 4)
)
INSERT INTO workout_exercises (workout_id, exercise_id, sets, reps, rest_seconds, position)
SELECT w.workout_id, exercise.exercise_id, a.sets, a.reps, a.rest_seconds,
       (SELECT COALESCE(max(we.position), 0) FROM workout_exercises we WHERE we.workout_id = w.workout_id)
       + row_number() OVER (PARTITION BY w.workout_id ORDER BY a.sort)
FROM additions a
JOIN courses c ON c.course_code = a.code
JOIN workouts w ON w.course_id = c.course_id AND w.position = a.workout_position
JOIN LATERAL (
    SELECT exercise_id FROM exercises WHERE name = a.exercise_name ORDER BY exercise_id LIMIT 1
) exercise ON TRUE
ON CONFLICT (workout_id, exercise_id) DO NOTHING;

INSERT INTO products (category, name, brand, sku, unit, price, stock_qty)
VALUES
    ('Креатин', 'Креатин моногидрат 300 г', 'FitFood', 'FF-CREATINE-300', 'шт', 1450, 24),
    ('Электролиты', 'Электролиты, 12 саше', 'FitFood', 'FF-ELECTRO-12', 'уп.', 690, 40)
ON CONFLICT (sku) DO NOTHING;
