-- Runs atomically within database.initialize(). No TRUNCATE, DROP, or resets.
ALTER TABLE courses ADD COLUMN IF NOT EXISTS description text;
ALTER TABLE courses ADD COLUMN IF NOT EXISTS cover_image varchar(255);

WITH catalog(code,title,goal,description,level,access_level,cover) AS (
  VALUES
  ('FREE-ENERGY','Энергия за 20 минут','Короткие домашние тренировки',
   'Три тренировки без инвентаря: мягкий старт, укрепление всего тела и развитие привычки двигаться каждый день. Подходит для начинающих.',
   'beginner','free','free-energy.webp'),
  ('FREE-CORE','Сильный кор дома','Стабилизация и выносливость',
   'Упражнения на мышцы корпуса и устойчивость. Учимся сохранять нейтральное положение спины и контролировать дыхание без оборудования.',
   'intermediate','free','free-core.webp'),
  ('FREE-LEGS','Ноги без инвентаря','Ноги и равновесие',
   'Постепенное укрепление ног с помощью приседаний и выпадов назад. Каждая тренировка содержит работу над балансом и качеством техники.',
   'beginner','free','free-legs.webp'),
  ('GYM-BACK','Сильная спина PRO','Тяговые упражнения в зале',
   'Три тренировочных дня для спины и задней цепи: вертикальная и горизонтальная тяга, гантели, румынская тяга. Нужны тренажёры и гантели.',
   'intermediate','premium','premium-back.webp'),
  ('GYM-PROGRESS','Прогресс в зале','Силовой комплекс PRO',
   'Три насыщенных дня для уверенных посетителей зала: контроль техники, прогрессия нагрузки и работа с тягами и гантелями. Используется инвентарь.',
   'advanced','premium','premium-progress.webp')
)
INSERT INTO courses (author_id,course_code,title,goal,description,level,access_level,is_published,cover_image)
SELECT u.user_id,c.code,c.title,c.goal,c.description,c.level,c.access_level,TRUE,c.cover
FROM catalog c CROSS JOIN LATERAL (
 SELECT user_id FROM users WHERE email='trainer@fitflow.ru' LIMIT 1
) u
ON CONFLICT(course_code) DO NOTHING;

WITH details(name,technique) AS (VALUES
 ('Приседания','Поставь стопы немного шире таза, носки слегка в стороны. Уведи таз назад и присядь, направляя колени по линии стоп. Поднимись через всю стопу, не округляя спину.'),
 ('Отжимания','Ладони под плечами, корпус от головы до пяток — прямая линия. Согни локти под контролем и опусти грудь, затем оттолкнись от пола. Не провисай в пояснице.'),
 ('Планка','Упрись в предплечья и носки, локти строго под плечами. Напряги живот и ягодицы, не задерживай дыхание. Удерживай корпус без прогиба указанное количество секунд.'),
 ('Выпады назад','Из стойки шагни одной ногой назад, мягко согни оба колена и опустись. Переднее колено сохраняй над стопой. Поднимись и верни ногу вперёд. Повтори для другой стороны.'),
 ('Птица-собака','Встань на четвереньки: ладони под плечами, колени под тазом. Одновременно вытягивай противоположные руку и ногу, не разворачивая таз. Вернись и поменяй стороны.'),
 ('Тяга верхнего блока','Сядь в тренажёр и зафиксируй ноги. Опусти лопатки, затем веди локти вниз, подтягивая рукоять к верхней части груди. Не отклоняй корпус рывком; плавно верни руки.'),
 ('Тяга блока к поясу','Сядь ровно перед горизонтальным блоком. Направляй локти назад, веди рукоять к поясу и своди лопатки. Не раскачивай корпус и плавно возвращай вес.'),
 ('Тяга гантели','Наклонись с прямой спиной, слегка согни колени. Подтяни гантель к тазу, веди локоть вдоль туловища. Опускай с контролем, не вращая корпус.'),
 ('Румынская тяга','Возьми гантели и слегка согни колени. Отводи таз назад, опуская гантели вдоль ног с ровной спиной. Почувствовав натяжение задней поверхности бедра, вернись в стойку.')
)
UPDATE exercises e SET technique=d.technique
FROM details d WHERE e.name=d.name;

WITH days(code,position,title) AS (VALUES
 ('FREE-ENERGY',1,'День 1 — пробуждение'),('FREE-ENERGY',2,'День 2 — устойчивость'),('FREE-ENERGY',3,'День 3 — круговая тренировка'),
 ('FREE-CORE',1,'День 1 — стабильный корпус'),('FREE-CORE',2,'День 2 — контроль баланса'),('FREE-CORE',3,'День 3 — выносливость'),
 ('FREE-LEGS',1,'День 1 — база'),('FREE-LEGS',2,'День 2 — контроль движения'),('FREE-LEGS',3,'День 3 — закрепление'),
 ('GYM-BACK',1,'День 1 — вертикальная тяга'),('GYM-BACK',2,'День 2 — горизонтальная тяга'),('GYM-BACK',3,'День 3 — задняя цепь'),
 ('GYM-PROGRESS',1,'День 1 — база силы'),('GYM-PROGRESS',2,'День 2 — объём'),('GYM-PROGRESS',3,'День 3 — техника и стабилизация')
)
INSERT INTO workouts(course_id,title,day_number,position)
SELECT c.course_id,d.title,d.position,d.position
FROM days d JOIN courses c ON c.course_code=d.code
ON CONFLICT(course_id,position) DO NOTHING;

-- code, day, exercise, sets, reps (for plank: hold seconds), rest_seconds, order
WITH plan(code,day,exercise,sets,reps,rest_seconds,position) AS (VALUES
 ('FREE-ENERGY',1,'Приседания',3,12,60,1),('FREE-ENERGY',1,'Отжимания',2,8,60,2),('FREE-ENERGY',1,'Планка',2,25,40,3),
 ('FREE-ENERGY',2,'Выпады назад',3,8,50,1),('FREE-ENERGY',2,'Птица-собака',2,8,30,2),('FREE-ENERGY',2,'Планка',2,30,45,3),
 ('FREE-ENERGY',3,'Приседания',3,15,50,1),('FREE-ENERGY',3,'Отжимания',3,8,60,2),('FREE-ENERGY',3,'Выпады назад',3,8,50,3),('FREE-ENERGY',3,'Планка',3,25,45,4),
 ('FREE-CORE',1,'Планка',3,25,45,1),('FREE-CORE',1,'Птица-собака',3,10,35,2),('FREE-CORE',1,'Отжимания',2,8,60,3),
 ('FREE-CORE',2,'Птица-собака',3,12,40,1),('FREE-CORE',2,'Выпады назад',2,8,45,2),('FREE-CORE',2,'Планка',3,30,50,3),
 ('FREE-CORE',3,'Отжимания',3,10,60,1),('FREE-CORE',3,'Приседания',3,12,50,2),('FREE-CORE',3,'Планка',3,35,50,3),('FREE-CORE',3,'Птица-собака',2,10,35,4),
 ('FREE-LEGS',1,'Приседания',3,12,60,1),('FREE-LEGS',1,'Выпады назад',2,8,60,2),('FREE-LEGS',1,'Планка',2,25,40,3),
 ('FREE-LEGS',2,'Выпады назад',3,10,60,1),('FREE-LEGS',2,'Приседания',3,15,60,2),('FREE-LEGS',2,'Птица-собака',2,8,40,3),
 ('FREE-LEGS',3,'Приседания',4,12,60,1),('FREE-LEGS',3,'Выпады назад',3,10,60,2),('FREE-LEGS',3,'Планка',3,30,45,3),
 ('GYM-BACK',1,'Тяга верхнего блока',4,10,90,1),('GYM-BACK',1,'Тяга гантели',3,10,90,2),('GYM-BACK',1,'Планка',3,30,45,3),
 ('GYM-BACK',2,'Тяга блока к поясу',4,12,90,1),('GYM-BACK',2,'Румынская тяга',3,10,90,2),('GYM-BACK',2,'Птица-собака',2,8,45,3),
 ('GYM-BACK',3,'Тяга верхнего блока',3,12,75,1),('GYM-BACK',3,'Тяга блока к поясу',3,12,75,2),('GYM-BACK',3,'Тяга гантели',3,10,75,3),('GYM-BACK',3,'Румынская тяга',3,8,90,4),
 ('GYM-PROGRESS',1,'Румынская тяга',4,8,100,1),('GYM-PROGRESS',1,'Тяга верхнего блока',4,10,90,2),('GYM-PROGRESS',1,'Планка',3,35,45,3),
 ('GYM-PROGRESS',2,'Тяга блока к поясу',4,10,90,1),('GYM-PROGRESS',2,'Тяга гантели',4,10,90,2),('GYM-PROGRESS',2,'Птица-собака',3,10,40,3),
 ('GYM-PROGRESS',3,'Тяга верхнего блока',3,12,80,1),('GYM-PROGRESS',3,'Румынская тяга',3,10,100,2),('GYM-PROGRESS',3,'Тяга блока к поясу',3,12,80,3),('GYM-PROGRESS',3,'Планка',3,40,45,4)
)
INSERT INTO workout_exercises(workout_id,exercise_id,sets,reps,rest_seconds,position)
SELECT w.workout_id,e.exercise_id,p.sets,p.reps,p.rest_seconds,p.position
FROM plan p JOIN courses c ON c.course_code=p.code
JOIN workouts w ON w.course_id=c.course_id AND w.position=p.day
JOIN LATERAL (SELECT exercise_id FROM exercises WHERE name=p.exercise ORDER BY exercise_id LIMIT 1) e ON TRUE
ON CONFLICT DO NOTHING;
