-- Учебные данные FitFlow. Только для новой пустой БД.
-- Пароли-заглушки не предназначены для входа в реальное приложение.
BEGIN;

INSERT INTO roles(name,description) VALUES
 ('admin','Администратор системы'),
 ('trainer','Тренер и автор курсов'),
 ('user','Клиент платформы'),
 ('ai_blogger','ИИ-блогер'),
 ('analyst','Аналитик-бухгалтер');

INSERT INTO users(role_id,email,password_hash,full_name,training_level,pd_consent) VALUES
 (1,'admin@fitflow.ru','DEMO_HASH_NOT_FOR_LOGIN','Анна Администратор',NULL,TRUE),
 (2,'trainer@fitflow.ru','DEMO_HASH_NOT_FOR_LOGIN','Максим Тренер','advanced',TRUE),
 (3,'ivan@fitflow.ru','DEMO_HASH_NOT_FOR_LOGIN','Иван Петров','beginner',TRUE),
 (3,'maria@fitflow.ru','DEMO_HASH_NOT_FOR_LOGIN','Мария Соколова','intermediate',TRUE),
 (4,'ai-blogger@fitflow.ru','DEMO_HASH_NOT_FOR_LOGIN','ИИ-блогер FitFlow',NULL,TRUE),
 (5,'accountant@fitflow.ru','DEMO_HASH_NOT_FOR_LOGIN','Ольга Бухгалтер',NULL,TRUE);

INSERT INTO user_settings(user_id,theme,language,page_size) VALUES
 (1,'light','ru',50),(2,'dark','ru',50),(3,'light','ru',20),(4,'dark','ru',20);

INSERT INTO api_tokens(user_id,token_hash,scopes,expires_at) VALUES
 (5,'DEMO_TOKEN_HASH_NO_REAL_SECRET','catalog:read blog:write',now()+INTERVAL '1 year');

INSERT INTO exercises(name,muscle_group,equipment,difficulty,technique) VALUES
 ('Отжимания','Грудь',NULL,'easy','Спина прямая, локти под контролем'),
 ('Приседания','Ноги',NULL,'easy','Колени направлены по линии стоп'),
 ('Планка','Кор',NULL,'easy','Не прогибать поясницу'),
 ('Тяга гантели','Спина','Гантели','medium','Движение без рывков'),
 ('Тяга верхнего блока','Спина','Тренажёр','medium','Лопатки свести'),
 ('Отжимания узким хватом','Грудь',NULL,'medium','Узкая постановка рук');
UPDATE exercises SET alternative_id=6 WHERE exercise_id=1;

INSERT INTO courses(author_id,course_code,title,goal,level,access_level,is_published)
VALUES
 (2,'FREE-START','Домашние тренировки','Общая физическая форма','beginner','free',TRUE),
 (2,'GYM-POWER','Силовые тренировки в зале','Развитие силы','intermediate','premium',TRUE);

INSERT INTO workouts(course_id,title,day_number,position) VALUES
 (1,'Верх тела',1,1),(1,'Ноги и кор',2,2),
 (2,'Силовая тренировка спины',1,1);

INSERT INTO workout_exercises(workout_id,exercise_id,sets,reps,rest_seconds,position) VALUES
 (1,1,3,12,60,1),(1,3,3,30,45,2),
 (2,2,3,15,60,1),(2,3,3,30,45,2),
 (3,4,3,10,90,1),(3,5,3,12,90,2);

INSERT INTO workout_progress(user_id,workout_id,completed_at) VALUES
 (3,1,now()-INTERVAL '2 days'),(3,2,now()-INTERVAL '1 day'),
 (4,1,now()-INTERVAL '1 day');

INSERT INTO test_attempts(user_id,course_id,attempt_no,score_pct,is_passed) VALUES
 (3,1,1,90,TRUE),(4,1,1,60,FALSE);
INSERT INTO certificates(user_id,course_id,number) VALUES
 (3,1,'FIT-CERT-0001');

INSERT INTO blog_videos(author_id,course_id,title,description,video_url,
                        duration_seconds,status,published_at) VALUES
 (5,1,'Разминка за минуту','Короткая разминка перед тренировкой',
  'https://example.org/videos/warmup',45,'published',now()-INTERVAL '1 day'),
 (5,NULL,'Как правильно держать планку','Учебный черновик',
  'https://example.org/videos/plank',60,'draft',NULL),
 (5,2,'Техника тяги гантели','Короткий разбор',
  'https://example.org/videos/row',35,'published',now());

INSERT INTO subscription_plans(name,duration_days,price,shop_discount_percent,free_workout_limit)
VALUES ('Бесплатный',30,0,0,3),('Стандарт',30,490,10,0),('Премиум',90,1290,15,0);

INSERT INTO subscriptions(user_id,plan_id,subscription_number,start_date,end_date,
                          status,amount_paid,payment_status) VALUES
 (3,2,'FIT-SUB-0001',CURRENT_DATE-5,CURRENT_DATE+25,'active',490,'paid'),
 (4,3,'FIT-SUB-0002',CURRENT_DATE+10,CURRENT_DATE+100,'pending',0,'unpaid');

INSERT INTO products(category,name,brand,sku,unit,price,stock_qty) VALUES
 ('Протеин','Сывороточный протеин 900 г','FitFood','FF-PROT-900','шт',2000,30),
 ('Аксессуары','Шейкер 700 мл','FitFlow','FF-SHAKER','шт',500,50),
 ('Питание','Протеиновый батончик','FitFood','FF-BAR','шт',150,120);

INSERT INTO orders(user_id,order_number,subtotal,discount,total,status)
VALUES(3,'FIT-ORD-0001',2500,250,2250,'new'),
      (4,'FIT-ORD-0002',150,0,150,'new');

INSERT INTO order_items(order_id,product_id,price_snapshot,discount_percent_snapshot,
                        quantity,line_total) VALUES
 (1,1,2000,10,1,1800),(1,2,500,10,1,450),(2,3,150,0,1,150);
UPDATE products SET stock_qty=stock_qty-1 WHERE product_id IN(1,2,3);
UPDATE orders SET status='paid' WHERE order_id=1;

INSERT INTO payments(subscription_id,amount,payment_method,status,external_code) VALUES
 (1,490,'card','succeeded','FIT-PAY-SUB-0001');
INSERT INTO payments(order_id,amount,payment_method,status,external_code,invoice_number) VALUES
 (1,2250,'sbp','succeeded','FIT-PAY-ORD-0001','FIT-INV-0001');

INSERT INTO bank_statement_lines(statement_date,amount,purpose,payment_id,match_status) VALUES
 (CURRENT_DATE,490,'FIT-PAY-SUB-0001',1,'matched'),
 (CURRENT_DATE,2250,'FIT-INV-0001',2,'matched'),
 (CURRENT_DATE,900,'Неопознанное поступление',NULL,'unmatched');

COMMIT;
