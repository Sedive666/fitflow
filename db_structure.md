# Структурная схема БД FitFlow

СУБД: PostgreSQL 16. Словарь сверён с `db/01_schema.sql` и миграциями 04–15 из последней версии после Codex (версия схемы 14). Сущностей: **20**. Служебная таблица `fitflow_demo_ready` хранит версию миграций и не входит в предметную модель.

Разделы 1–5 описывают SQL последней версии; раздел 7 — проектная матрица прав (не подтверждение всех операций). `blog_videos` сохраняется для хранения материалов тренировок. Поля `workout_id`, `cover_image` и `exercises.author_id` уже добавлены миграциями. Проверочный выпуск не изменяет SQL. Старые графические схемы требуют итоговой сверки.

## 1. Файлы и запуск

| Файл | Назначение |
|---|---|
| `db/01_schema.sql` | 20 таблиц, ключи и ограничения, индексы, VIEW `active_subscriptions` |
| `db/02_logic.sql` | Функции и триггеры бизнес-логики и аудита |
| `db/03_seed.sql` | Начальные учебные данные |
| `db/04_courses_and_shop.sql` | Дополнение каталога курсов и товаров |
| `db/05_profiles_workouts.sql` | Дата рождения, телефон, дополнение тренировок |
| `db/06_add_five_courses.sql` | Пять новых курсов, описание и обложка |
| `db/07_paid_access.sql` | Оплаченная подписка и атомарное выполнение тренировок |
| `db/08_order_discount.sql` | Скидка и оформление заказа |
| `db/09_workout_media.sql` | Фото и видео тренировок, роль Блогер |
| `db/10_exercise_owner.sql` | Автор упражнения |
| `db/11_token_audit.sql` | Аудит API-токенов |
| `db/12_match_statements.sql` | Сопоставление банковских выписок |
| `db/13_admin_audit.sql` | Аудит ролей, тарифов и настроек |
| `db/14_subscription_pause.sql` | Период паузы и действующая подписка |
| `db/15_order_receipt.sql` | Оплата заказа и ссылка на PDF-чек |
| `database.py` | Подключение и применение миграций по версии схемы |
| `tests/` | Автоматизированные проверки |

Локальный запуск из папки `FitFlow_Web`:

```bash
python app.py
```

Рабочая учебная БД — `fitflow_demo`, тестовая — `fitflow_test`. Настройка подключения: `FITFLOW_DATABASE_URL` / `FITFLOW_TEST_DATABASE_URL`. Не удалять существующие данные, не выполнять сброс схемы рабочей базы. `db/00_reset.sql`, `db/run_all.sql` и `db/99_checks.sql` отсутствуют в проверенном архиве.

## 2. ER-диаграмма

Подробная диаграмма с атрибутами и типами: `ER-диаграмма FitFlow итог.drawio` (инфологическая и даталогическая модели). Ниже связи, построенные по реальным внешним ключам. Подпись связи — столбец внешнего ключа в дочерней таблице.

```mermaid
erDiagram
    users ||--o{ api_tokens : "user_id"
    users |o--o{ audit_log : "user_id"
    payments |o--o{ bank_statement_lines : "payment_id"
    courses |o--o{ blog_videos : "course_id"
    users ||--o{ blog_videos : "author_id"
    workouts |o--o{ blog_videos : "workout_id"
    users |o--o{ exercises : "author_id"
    courses ||--o{ certificates : "course_id"
    users ||--o{ certificates : "user_id"
    users ||--o{ courses : "author_id"
    exercises |o--o{ exercises : "alternative_id"
    orders ||--o{ order_items : "order_id"
    products ||--o{ order_items : "product_id"
    users ||--o{ orders : "user_id"
    orders |o--o{ payments : "order_id"
    payments |o--o{ payments : "parent_payment_id"
    subscriptions |o--o{ payments : "subscription_id"
    subscription_plans ||--o{ subscriptions : "plan_id"
    users ||--o{ subscriptions : "user_id"
    courses ||--o{ test_attempts : "course_id"
    users ||--o{ test_attempts : "user_id"
    users ||--|| user_settings : "user_id"
    roles ||--o{ users : "role_id"
    exercises ||--o{ workout_exercises : "exercise_id"
    workouts ||--o{ workout_exercises : "workout_id"
    users ||--o{ workout_progress : "user_id"
    workouts ||--o{ workout_progress : "workout_id"
    courses ||--o{ workouts : "course_id"
```

Типы связей: **1:1** — `users` → `user_settings`; **1:M** — остальные внешние ключи; **M:M** — `workouts` ↔ `exercises` через `workout_exercises`. Самосвязи: `exercises.alternative_id` (альтернатива упражнения) и `payments.parent_payment_id` (возврат ссылается на исходный платёж).

## 3. Словарь данных

### 3.1 `roles`

Роли пользователей (RBAC)

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `role_id` | INT | да | PK | identity |
| `name` | VARCHAR(30) | да | UNIQUE |  |
| `description` | VARCHAR(200) | нет |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| Первичный ключ | `roles_pkey` | `PRIMARY KEY (role_id)` |
| UNIQUE | `roles_name_key` | `UNIQUE (name)` |

### 3.2 `users`

Пользователи платформы: клиенты, тренеры, администраторы, блогеры, аналитики-бухгалтеры

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `user_id` | INT | да | PK | identity |
| `role_id` | INT | да | FK |  |
| `email` | VARCHAR(100) | да | UNIQUE |  |
| `password_hash` | VARCHAR(255) | да |  |  |
| `full_name` | VARCHAR(100) | да |  |  |
| `training_level` | VARCHAR(20) | нет |  |  |
| `pd_consent` | BOOLEAN | да |  | false |
| `is_active` | BOOLEAN | да |  | true |
| `created_at` | TIMESTAMP | да |  | now() |
| `birth_date` | DATE | нет |  |  |
| `phone` | VARCHAR(30) | нет |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_users_email` | `CHECK (((email)::text ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'::text))` |
| CHECK | `ck_users_level` | `CHECK (((training_level IS NULL) OR ((training_level)::text = ANY ((ARRAY['beginner'::character varying, 'intermediate'::character varying, 'advanced'::character varying])::text[]))))` |
| Внешний ключ | `users_role_id_fkey` | `FOREIGN KEY (role_id) REFERENCES roles(role_id) ON DELETE RESTRICT` |
| Первичный ключ | `users_pkey` | `PRIMARY KEY (user_id)` |
| UNIQUE | `users_email_key` | `UNIQUE (email)` |

### 3.3 `user_settings`

Настройки интерфейса пользователя (связь 1:1 с users), хранятся на сервере

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `user_id` | INT | да | FK, PK |  |
| `theme` | VARCHAR(10) | да |  | 'light'::character varying |
| `language` | VARCHAR(5) | да |  | 'ru'::character varying |
| `date_format` | VARCHAR(20) | да |  | 'DD.MM.YYYY'::character varying |
| `currency` | VARCHAR(3) | да |  | 'RUB'::character varying |
| `decimal_sep` | VARCHAR(1) | да |  | ','::character varying |
| `units` | VARCHAR(10) | да |  | 'kg'::character varying |
| `page_size` | INT | да |  | 50 |
| `saved_filters` | JSONB | да |  | '{}'::jsonb |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_settings_currency` | `CHECK (((currency)::text ~ '^[A-Z]{3}$'::text))` |
| CHECK | `ck_settings_decimal` | `CHECK (((decimal_sep)::text = ANY ((ARRAY[','::character varying, '.'::character varying])::text[])))` |
| CHECK | `ck_settings_language` | `CHECK (((language)::text = ANY ((ARRAY['ru'::character varying, 'en'::character varying])::text[])))` |
| CHECK | `ck_settings_page` | `CHECK (((page_size >= 10) AND (page_size <= 200)))` |
| CHECK | `ck_settings_theme` | `CHECK (((theme)::text = ANY ((ARRAY['light'::character varying, 'dark'::character varying])::text[])))` |
| CHECK | `ck_settings_units` | `CHECK (((units)::text = ANY ((ARRAY['kg'::character varying, 'lb'::character varying])::text[])))` |
| Внешний ключ | `user_settings_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE` |
| Первичный ключ | `user_settings_pkey` | `PRIMARY KEY (user_id)` |

### 3.4 `api_tokens`

Токены интеграций: хеш, права, срок действия, отзыв

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `token_id` | INT | да | PK | identity |
| `user_id` | INT | да | FK |  |
| `token_hash` | VARCHAR(255) | да | UNIQUE |  |
| `scopes` | VARCHAR(255) | да |  |  |
| `expires_at` | TIMESTAMP | да |  |  |
| `is_revoked` | BOOLEAN | да |  | false |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| Внешний ключ | `api_tokens_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE` |
| Первичный ключ | `api_tokens_pkey` | `PRIMARY KEY (token_id)` |
| UNIQUE | `api_tokens_token_hash_key` | `UNIQUE (token_hash)` |

Индексы: `ix_api_tokens_user`

### 3.5 `exercises`

Библиотека упражнений; alternative_id — допустимая замена, author_id — автор-тренер (NULL для общих упражнений).

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `exercise_id` | INT | да | PK | identity |
| `author_id` | INT | нет | FK |  |
| `alternative_id` | INT | нет | FK |  |
| `name` | VARCHAR(100) | да |  |  |
| `muscle_group` | VARCHAR(50) | да |  |  |
| `technique` | TEXT | нет |  |  |
| `equipment` | VARCHAR(100) | нет |  |  |
| `difficulty` | VARCHAR(20) | да |  |  |
| `video_url` | VARCHAR(255) | нет |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_exercises_alt_self` | `CHECK (((alternative_id IS NULL) OR (alternative_id <> exercise_id)))` |
| CHECK | `ck_exercises_difficulty` | `CHECK (((difficulty)::text = ANY ((ARRAY['easy'::character varying, 'medium'::character varying, 'hard'::character varying])::text[])))` |
| Внешний ключ | `exercises_alternative_id_fkey` | `FOREIGN KEY (alternative_id) REFERENCES exercises(exercise_id) ON DELETE SET NULL` |
| Внешний ключ | `exercises_author_id_fkey` | `FOREIGN KEY (author_id) REFERENCES users(user_id) ON DELETE RESTRICT` |
| Первичный ключ | `exercises_pkey` | `PRIMARY KEY (exercise_id)` |

Индексы: `ix_exercises_group`

### 3.6 `courses`

Курсы тренеров: уровень доступа free/premium, признак публикации, параметры итогового теста

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `course_id` | INT | да | PK | identity |
| `author_id` | INT | да | FK |  |
| `course_code` | VARCHAR(20) | да | UNIQUE |  |
| `title` | VARCHAR(150) | да |  |  |
| `goal` | VARCHAR(100) | нет |  |  |
| `level` | VARCHAR(20) | да |  |  |
| `access_level` | VARCHAR(10) | да |  |  |
| `is_published` | BOOLEAN | да |  | false |
| `passing_threshold_pct` | INT | да |  | 70 |
| `max_attempts` | INT | да |  | 3 |
| `created_at` | TIMESTAMP | да |  | now() |
| `description` | TEXT | нет |  |  |
| `cover_image` | VARCHAR(255) | нет |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_courses_access` | `CHECK (((access_level)::text = ANY ((ARRAY['free'::character varying, 'premium'::character varying])::text[])))` |
| CHECK | `ck_courses_attempts` | `CHECK ((max_attempts > 0))` |
| CHECK | `ck_courses_level` | `CHECK (((level)::text = ANY ((ARRAY['beginner'::character varying, 'intermediate'::character varying, 'advanced'::character varying])::text[])))` |
| CHECK | `ck_courses_threshold` | `CHECK (((passing_threshold_pct >= 0) AND (passing_threshold_pct <= 100)))` |
| Внешний ключ | `courses_author_id_fkey` | `FOREIGN KEY (author_id) REFERENCES users(user_id) ON DELETE RESTRICT` |
| Первичный ключ | `courses_pkey` | `PRIMARY KEY (course_id)` |
| UNIQUE | `courses_course_code_key` | `UNIQUE (course_code)` |

Индексы: `ix_courses_author`, `ix_courses_catalog`

### 3.7 `workouts`

Тренировки внутри курса (день, порядок)

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `workout_id` | INT | да | PK | identity |
| `course_id` | INT | да | FK, UNIQUE |  |
| `title` | VARCHAR(150) | да |  |  |
| `day_number` | INT | нет |  |  |
| `position` | INT | да |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_workouts_day` | `CHECK (((day_number IS NULL) OR (day_number > 0)))` |
| CHECK | `ck_workouts_position` | `CHECK (("position" > 0))` |
| Внешний ключ | `workouts_course_id_fkey` | `FOREIGN KEY (course_id) REFERENCES courses(course_id) ON DELETE CASCADE` |
| Первичный ключ | `workouts_pkey` | `PRIMARY KEY (workout_id)` |
| UNIQUE | `uq_workouts_position` | `UNIQUE (course_id, "position")` |

### 3.8 `workout_exercises`

Состав тренировки: связь М:М тренировок и упражнений с подходами, повторениями, весом, темпом, отдыхом

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `workout_id` | INT | да | FK, PK, UNIQUE |  |
| `exercise_id` | INT | да | FK, PK |  |
| `sets` | INT | да |  |  |
| `reps` | INT | да |  |  |
| `weight_kg` | NUMERIC(6,2) | нет |  |  |
| `tempo` | VARCHAR(20) | нет |  |  |
| `rest_seconds` | INT | нет |  |  |
| `position` | INT | да |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_we_position` | `CHECK (("position" > 0))` |
| CHECK | `ck_we_reps` | `CHECK ((reps > 0))` |
| CHECK | `ck_we_rest` | `CHECK (((rest_seconds IS NULL) OR (rest_seconds >= 0)))` |
| CHECK | `ck_we_sets` | `CHECK ((sets > 0))` |
| CHECK | `ck_we_weight` | `CHECK (((weight_kg IS NULL) OR (weight_kg >= (0)::numeric)))` |
| Внешний ключ | `workout_exercises_exercise_id_fkey` | `FOREIGN KEY (exercise_id) REFERENCES exercises(exercise_id) ON DELETE RESTRICT` |
| Внешний ключ | `workout_exercises_workout_id_fkey` | `FOREIGN KEY (workout_id) REFERENCES workouts(workout_id) ON DELETE CASCADE` |
| Первичный ключ | `workout_exercises_pkey` | `PRIMARY KEY (workout_id, exercise_id)` |
| UNIQUE | `uq_we_position` | `UNIQUE (workout_id, "position")` |

### 3.9 `workout_progress`

Выполненные тренировки; уникальная пара (пользователь, тренировка) — основа счётчика лимита

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `progress_id` | INT | да | PK | identity |
| `user_id` | INT | да | FK, UNIQUE |  |
| `workout_id` | INT | да | FK, UNIQUE |  |
| `completed_at` | TIMESTAMP | да |  | now() |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| Внешний ключ | `workout_progress_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE` |
| Внешний ключ | `workout_progress_workout_id_fkey` | `FOREIGN KEY (workout_id) REFERENCES workouts(workout_id) ON DELETE CASCADE` |
| Первичный ключ | `workout_progress_pkey` | `PRIMARY KEY (progress_id)` |
| UNIQUE | `uq_progress_user_workout` | `UNIQUE (user_id, workout_id)` |

Индексы: `ix_progress_workout`

### 3.10 `test_attempts`

Попытки итогового теста курса

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `attempt_id` | INT | да | PK | identity |
| `user_id` | INT | да | FK, UNIQUE |  |
| `course_id` | INT | да | FK, UNIQUE |  |
| `attempt_no` | INT | да | UNIQUE |  |
| `score_pct` | INT | да |  |  |
| `is_passed` | BOOLEAN | да |  |  |
| `taken_at` | TIMESTAMP | да |  | now() |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_attempt_no` | `CHECK ((attempt_no > 0))` |
| CHECK | `ck_attempt_score` | `CHECK (((score_pct >= 0) AND (score_pct <= 100)))` |
| Внешний ключ | `test_attempts_course_id_fkey` | `FOREIGN KEY (course_id) REFERENCES courses(course_id) ON DELETE CASCADE` |
| Внешний ключ | `test_attempts_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE` |
| Первичный ключ | `test_attempts_pkey` | `PRIMARY KEY (attempt_id)` |
| UNIQUE | `uq_attempt` | `UNIQUE (user_id, course_id, attempt_no)` |

Индексы: `ix_attempts_course`

### 3.11 `certificates`

Сертификаты с уникальным номером; после выдачи не редактируются, только аннулируются

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `certificate_id` | INT | да | PK | identity |
| `user_id` | INT | да | FK, UNIQUE |  |
| `course_id` | INT | да | FK, UNIQUE |  |
| `number` | VARCHAR(30) | да | UNIQUE |  |
| `issued_at` | TIMESTAMP | да |  | now() |
| `status` | VARCHAR(12) | да |  | 'issued'::character varying |
| `revoke_reason` | VARCHAR(200) | нет |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_cert_reason` | `CHECK ((((status)::text = 'issued'::text) OR (revoke_reason IS NOT NULL)))` |
| CHECK | `ck_cert_status` | `CHECK (((status)::text = ANY ((ARRAY['issued'::character varying, 'revoked'::character varying])::text[])))` |
| Внешний ключ | `certificates_course_id_fkey` | `FOREIGN KEY (course_id) REFERENCES courses(course_id) ON DELETE RESTRICT` |
| Внешний ключ | `certificates_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE RESTRICT` |
| Первичный ключ | `certificates_pkey` | `PRIMARY KEY (certificate_id)` |
| UNIQUE | `certificates_number_key` | `UNIQUE (number)` |
| UNIQUE | `uq_cert_user_course` | `UNIQUE (user_id, course_id)` |

Индексы: `ix_certificates_course`

### 3.12 `blog_videos`

Материалы тренировок: блогер прикрепляет фото и/или видео к существующей тренировке. Историческое имя таблицы и прежние записи сохранены; отдельного публичного блога нет. Для новых материалов приложение устанавливает статус published и дату.

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `video_id` | INT | да | PK | identity |
| `author_id` | INT | да | FK |  |
| `course_id` | INT | нет | FK |  |
| `workout_id` | INT | нет | FK |  |
| `title` | VARCHAR(150) | да |  |  |
| `description` | TEXT | нет |  |  |
| `video_url` | VARCHAR(255) | нет |  |  |
| `cover_image` | VARCHAR(255) | нет |  |  |
| `duration_seconds` | INT | нет |  |  |
| `status` | VARCHAR(12) | да |  | 'draft'::character varying |
| `created_at` | TIMESTAMP | да |  | now() |
| `published_at` | TIMESTAMP | нет |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_video_duration` | Старые записи без тренировки: видео 1–60 с; материалы тренировки: фото без видео или видео с положительной длительностью (точное условие в миграции 09). |
| CHECK | `ck_workout_media_content` | `CHECK (workout_id IS NULL OR video_url IS NOT NULL OR cover_image IS NOT NULL)` |
| CHECK | `ck_video_published` | `CHECK ((((status)::text = 'draft'::text) OR (published_at IS NOT NULL)))` |
| CHECK | `ck_video_status` | `CHECK (((status)::text = ANY ((ARRAY['draft'::character varying, 'published'::character varying])::text[])))` |
| Внешний ключ | `blog_videos_author_id_fkey` | `FOREIGN KEY (author_id) REFERENCES users(user_id) ON DELETE RESTRICT` |
| Внешний ключ | `blog_videos_course_id_fkey` | `FOREIGN KEY (course_id) REFERENCES courses(course_id) ON DELETE SET NULL` |
| Внешний ключ | `blog_videos_workout_id_fkey` | `FOREIGN KEY (workout_id) REFERENCES workouts(workout_id) ON DELETE RESTRICT` |
| Первичный ключ | `blog_videos_pkey` | `PRIMARY KEY (video_id)` |

Индексы: `ix_videos_author`, `ix_videos_course`, `ix_videos_feed`

### 3.13 `subscription_plans`

Тарифы: длительность, цена, скидка в магазине, лимит бесплатных тренировок

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `plan_id` | INT | да | PK | identity |
| `name` | VARCHAR(50) | да | UNIQUE |  |
| `duration_days` | INT | да |  |  |
| `price` | NUMERIC(10,2) | да |  |  |
| `shop_discount_percent` | INT | да |  | 0 |
| `free_workout_limit` | INT | да |  | 0 |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_plans_discount` | `CHECK (((shop_discount_percent >= 0) AND (shop_discount_percent <= 100)))` |
| CHECK | `ck_plans_duration` | `CHECK ((duration_days > 0))` |
| CHECK | `ck_plans_limit` | `CHECK ((free_workout_limit >= 0))` |
| CHECK | `ck_plans_price` | `CHECK ((price >= (0)::numeric))` |
| Первичный ключ | `subscription_plans_pkey` | `PRIMARY KEY (plan_id)` |
| UNIQUE | `subscription_plans_name_key` | `UNIQUE (name)` |

### 3.14 `subscriptions`

Подписки пользователей: период, пауза, статус, оплата

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `subscription_id` | INT | да | PK | identity |
| `user_id` | INT | да | FK |  |
| `plan_id` | INT | да | FK |  |
| `subscription_number` | VARCHAR(20) | да | UNIQUE |  |
| `start_date` | DATE | да |  |  |
| `end_date` | DATE | да |  |  |
| `pause_start` | DATE | нет |  |  |
| `pause_end` | DATE | нет |  |  |
| `status` | VARCHAR(20) | да |  | 'pending'::character varying |
| `amount_paid` | NUMERIC(10,2) | да |  | 0 |
| `payment_status` | VARCHAR(20) | да |  | 'unpaid'::character varying |
| `created_at` | TIMESTAMP | да |  | now() |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_subs_amount` | `CHECK ((amount_paid >= (0)::numeric))` |
| CHECK | `ck_subs_dates` | `CHECK ((end_date > start_date))` |
| CHECK | `ck_subs_paid` | `CHECK (((payment_status)::text = ANY ((ARRAY['unpaid'::character varying, 'paid'::character varying, 'refunded'::character varying])::text[])))` |
| CHECK | `ck_subs_pause` | `CHECK ((((pause_start IS NULL) AND (pause_end IS NULL)) OR ((pause_start IS NOT NULL) AND (pause_end IS NOT NULL) AND (pause_end > pause_start))))` |
| CHECK | `ck_subs_status` | `CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'active'::character varying, 'paused'::character varying, 'expired'::character varying, 'cancelled'::character varying])::text[])))` |
| Внешний ключ | `subscriptions_plan_id_fkey` | `FOREIGN KEY (plan_id) REFERENCES subscription_plans(plan_id) ON DELETE RESTRICT` |
| Внешний ключ | `subscriptions_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE RESTRICT` |
| Первичный ключ | `subscriptions_pkey` | `PRIMARY KEY (subscription_id)` |
| UNIQUE | `subscriptions_subscription_number_key` | `UNIQUE (subscription_number)` |
| EXCLUDE | `ex_subs_overlap` | `EXCLUDE USING gist (user_id WITH =, daterange(start_date, end_date, '[]'::text) WITH &&) WHERE (((status)::text = ANY ((ARRAY['active'::character varying, 'paused'::character varying])::text[])))` |

Индексы: `ix_subs_plan`, `ix_subs_user_end`

### 3.15 `payments`

Платежи и возвраты по подпискам и заказам, данные счёта/чека

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `payment_id` | INT | да | PK | identity |
| `subscription_id` | INT | нет | FK |  |
| `order_id` | INT | нет | FK |  |
| `parent_payment_id` | INT | нет | FK |  |
| `type` | VARCHAR(10) | да |  | 'payment'::character varying |
| `amount` | NUMERIC(10,2) | да |  |  |
| `payment_method` | VARCHAR(20) | да |  |  |
| `status` | VARCHAR(20) | да |  | 'pending'::character varying |
| `external_code` | VARCHAR(64) | нет | UNIQUE |  |
| `invoice_number` | VARCHAR(20) | нет |  |  |
| `invoice_pdf_url` | VARCHAR(255) | нет |  |  |
| `refund_reason` | VARCHAR(200) | нет |  |  |
| `created_at` | TIMESTAMP | да |  | now() |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_pay_amount` | `CHECK ((amount > (0)::numeric))` |
| CHECK | `ck_pay_method` | `CHECK (((payment_method)::text = ANY ((ARRAY['card'::character varying, 'invoice'::character varying, 'sbp'::character varying])::text[])))` |
| CHECK | `ck_pay_refund` | `CHECK (((((type)::text = 'payment'::text) AND (parent_payment_id IS NULL) AND (refund_reason IS NULL)) OR (((type)::text = 'refund'::text) AND (parent_payment_id IS NOT NULL) AND (refund_reason IS NOT NULL))))` |
| CHECK | `ck_pay_status` | `CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'succeeded'::character varying, 'failed'::character varying])::text[])))` |
| CHECK | `ck_pay_target` | `CHECK (((((subscription_id IS NOT NULL))::integer + ((order_id IS NOT NULL))::integer) = 1))` |
| CHECK | `ck_pay_type` | `CHECK (((type)::text = ANY ((ARRAY['payment'::character varying, 'refund'::character varying])::text[])))` |
| Внешний ключ | `payments_order_id_fkey` | `FOREIGN KEY (order_id) REFERENCES orders(order_id) ON DELETE RESTRICT` |
| Внешний ключ | `payments_parent_payment_id_fkey` | `FOREIGN KEY (parent_payment_id) REFERENCES payments(payment_id) ON DELETE RESTRICT` |
| Внешний ключ | `payments_subscription_id_fkey` | `FOREIGN KEY (subscription_id) REFERENCES subscriptions(subscription_id) ON DELETE RESTRICT` |
| Первичный ключ | `payments_pkey` | `PRIMARY KEY (payment_id)` |
| UNIQUE | `payments_external_code_key` | `UNIQUE (external_code)` |

Индексы: `ix_pay_order`, `ix_pay_parent`, `ix_pay_subscription`

### 3.16 `bank_statement_lines`

Строки импортированной банковской выписки и результат сопоставления с платежами

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `line_id` | INT | да | PK | identity |
| `statement_date` | DATE | да |  |  |
| `amount` | NUMERIC(10,2) | да |  |  |
| `purpose` | VARCHAR(255) | нет |  |  |
| `payment_id` | INT | нет | FK |  |
| `match_status` | VARCHAR(20) | да |  | 'unmatched'::character varying |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_bank_amount` | `CHECK ((amount <> (0)::numeric))` |
| CHECK | `ck_bank_match` | `CHECK (((match_status)::text = ANY ((ARRAY['matched'::character varying, 'unmatched'::character varying, 'ambiguous'::character varying])::text[])))` |
| Внешний ключ | `bank_statement_lines_payment_id_fkey` | `FOREIGN KEY (payment_id) REFERENCES payments(payment_id) ON DELETE SET NULL` |
| Первичный ключ | `bank_statement_lines_pkey` | `PRIMARY KEY (line_id)` |

Индексы: `ix_bank_payment`

### 3.17 `products`

Товары спортивного питания: цена, остаток, артикул

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `product_id` | INT | да | PK | identity |
| `category` | VARCHAR(50) | да |  |  |
| `name` | VARCHAR(150) | да |  |  |
| `brand` | VARCHAR(80) | нет |  |  |
| `sku` | VARCHAR(40) | да | UNIQUE |  |
| `unit` | VARCHAR(10) | да |  |  |
| `price` | NUMERIC(10,2) | да |  |  |
| `stock_qty` | INT | да |  | 0 |
| `photo_url` | VARCHAR(255) | нет |  |  |
| `is_active` | BOOLEAN | да |  | true |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_products_price` | `CHECK ((price >= (0)::numeric))` |
| CHECK | `ck_products_stock` | `CHECK ((stock_qty >= 0))` |
| Первичный ключ | `products_pkey` | `PRIMARY KEY (product_id)` |
| UNIQUE | `products_sku_key` | `UNIQUE (sku)` |

Индексы: `ix_products_filter`

### 3.18 `orders`

Заказы магазина: сумма, скидка по подписке, итог, статус

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `order_id` | INT | да | PK | identity |
| `user_id` | INT | да | FK |  |
| `order_number` | VARCHAR(20) | да | UNIQUE |  |
| `subtotal` | NUMERIC(10,2) | да |  |  |
| `discount` | NUMERIC(10,2) | да |  | 0 |
| `total` | NUMERIC(10,2) | да |  |  |
| `status` | VARCHAR(20) | да |  | 'new'::character varying |
| `created_at` | TIMESTAMP | да |  | now() |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_orders_amounts` | `CHECK (((subtotal >= (0)::numeric) AND (discount >= (0)::numeric) AND (total >= (0)::numeric)))` |
| CHECK | `ck_orders_status` | `CHECK (((status)::text = ANY ((ARRAY['new'::character varying, 'paid'::character varying, 'cancelled'::character varying, 'refunded'::character varying])::text[])))` |
| CHECK | `ck_orders_total` | `CHECK ((total = (subtotal - discount)))` |
| Внешний ключ | `orders_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE RESTRICT` |
| Первичный ключ | `orders_pkey` | `PRIMARY KEY (order_id)` |
| UNIQUE | `orders_order_number_key` | `UNIQUE (order_number)` |

Индексы: `ix_orders_user`

### 3.19 `order_items`

Позиции заказа со снимком цены и процента скидки на момент оформления

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `order_item_id` | INT | да | PK | identity |
| `order_id` | INT | да | FK, UNIQUE |  |
| `product_id` | INT | да | FK, UNIQUE |  |
| `price_snapshot` | NUMERIC(10,2) | да |  |  |
| `discount_percent_snapshot` | INT | да |  | 0 |
| `quantity` | INT | да |  |  |
| `line_total` | NUMERIC(10,2) | да |  |  |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_items_discount` | `CHECK (((discount_percent_snapshot >= 0) AND (discount_percent_snapshot <= 100)))` |
| CHECK | `ck_items_price` | `CHECK ((price_snapshot >= (0)::numeric))` |
| CHECK | `ck_items_qty` | `CHECK ((quantity > 0))` |
| CHECK | `ck_items_total` | `CHECK ((line_total = round((((price_snapshot * (quantity)::numeric) * ((100 - discount_percent_snapshot))::numeric) / 100.0), 2)))` |
| Внешний ключ | `order_items_order_id_fkey` | `FOREIGN KEY (order_id) REFERENCES orders(order_id) ON DELETE CASCADE` |
| Внешний ключ | `order_items_product_id_fkey` | `FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE RESTRICT` |
| Первичный ключ | `order_items_pkey` | `PRIMARY KEY (order_item_id)` |
| UNIQUE | `uq_items_order_product` | `UNIQUE (order_id, product_id)` |

Индексы: `ix_items_product`

### 3.20 `audit_log`

Журнал изменений ключевых объектов: кто, когда, что, до и после, IP, user agent, причина

| Поле | Тип | Обяз. | Ключ | По умолчанию |
|---|---|---|---|---|
| `audit_id` | BIGINT | да | PK | identity |
| `user_id` | INT | нет | FK |  |
| `table_name` | VARCHAR(50) | да |  |  |
| `record_id` | INT | да |  |  |
| `action` | VARCHAR(10) | да |  |  |
| `ip_address` | VARCHAR(45) | нет |  |  |
| `user_agent` | VARCHAR(255) | нет |  |  |
| `correlation_id` | VARCHAR(36) | нет |  |  |
| `reason` | VARCHAR(200) | нет |  |  |
| `old_values` | JSONB | нет |  |  |
| `new_values` | JSONB | нет |  |  |
| `created_at` | TIMESTAMP | да |  | now() |

Ограничения целостности:

| Тип | Имя | Определение |
|---|---|---|
| CHECK | `ck_audit_action` | `CHECK (((action)::text = ANY ((ARRAY['INSERT'::character varying, 'UPDATE'::character varying, 'DELETE'::character varying, 'DENIED'::character varying])::text[])))` |
| Внешний ключ | `audit_log_user_id_fkey` | `FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL` |
| Первичный ключ | `audit_log_pkey` | `PRIMARY KEY (audit_id)` |

Индексы: `ix_audit_created`, `ix_audit_record`

## 4. Представление

`active_subscriptions` — действующие подписки: оплачены, сегодня внутри периода `start_date…end_date`, не на паузе. На него опираются лимит бесплатных тренировок, доступ к премиум-курсам и скидка в магазине. VIEW проверяет сохранённый статус (`active`/`paused`), оплату и даты, исключая текущий интервал паузы. Миграции 07 и 14 дополнительно исключают бесплатные тарифы (`price > 0`). Веб-приложение использует это представление для премиум-доступа; скидку при заказе рассчитывает SQL-функция `place_order`.

## 5. Серверная логика

| Объект | Что делает |
|---|---|
| `check_workout_access(user, workout)` | Правило доступа: опубликован ли курс, подписка, премиум, лимит бесплатных тренировок |
| `complete_workout(user, workout)` | Проверка доступа и запись прогресса; отказ пишется в аудит |
| `can_replace_exercise(a, b)` | Замена упражнения только на альтернативу той же группы мышц |
| `activate_subscription(user, plan, method, start)` | Подписка + платёж + активация + аудит одной операцией, при ошибке откат |
| `pause_subscription(sub, from, to, reason)` | Пауза, срок продлевается на длительность паузы |
| `renew_expiring_subscriptions(days)` | Массовое продление, ошибка по одной подписке откатывает только её |
| `close_expired_subscriptions()` | Закрытие периода: просроченные подписки получают статус `expired` |
| `place_order(user, items)` | Заказ в одной транзакции: проверка остатков, снимок цены и скидки, списание остатка |
| `pay_order(order, method)`, `cancel_order(order, reason)` | Оплата с номером счёта; отмена неоплаченного заказа с возвратом остатка |
| `refund_payment(payment, reason)` | Возврат: пересчёт доступа и скидки, возврат остатков |
| `final_test_eligibility`, `submit_test_attempt`, `revoke_certificate`, `verify_certificate` | Допуск к итоговому тесту, выдача и аннулирование сертификата, публичная проверка по номеру |
| `match_bank_statement()` | Автосопоставление строк банковской выписки с платежами |
| `write_audit(...)`, триггер `trg_audit_row` | Запись в `audit_log`: кто, когда, до/после, IP, user agent, correlation ID, причина |
| Триггер `products_stock_guard` | Запрет отрицательного остатка с понятным сообщением |
| Триггер `certificates_guard` | Выданный сертификат не редактируется и не удаляется, только аннулируется |
| Триггер `order_items_guard` | Позиции проведённого заказа не меняются |
| Триггеры `workout_exercises_equipment`, `courses_to_free`, `exercises_equipment_change` | Бесплатный курс содержит только упражнения без оборудования; оборудование допускается в премиум-курсах |

Приложение передаёт контекст перед операцией: `SELECT set_config('app.user_id', '7', true)`, а также `app.ip`, `app.user_agent`, `app.correlation_id`, `app.reason`.

## 6. Допущения

- Лимит бесплатных тренировок берётся из тарифа с ценой 0 («Бесплатный», по умолчанию 3). У платных тарифов поле `free_workout_limit` равно 0 и не используется, потому что активная подписка снимает лимит.
- Допуск к итоговому тесту: выполнено не менее 80% тренировок курса (фиксированное условие функции `final_test_eligibility`). Проходной балл и число попыток хранятся в `courses`.
- Категория товара и группа мышц хранятся текстом в `products.category` и `exercises.muscle_group`, отдельных справочников нет (решение КП).
- Бесплатные курсы — тренировки без инвентаря, премиум-курсы — версия для зала (гантели, турник, штанги, тренажёры). Правило держат три триггера: при добавлении упражнения, при переводе курса в бесплатный и при добавлении оборудования упражнению.
- Статусы, уровни и типы ограничены CHECK-проверками, справочная таблица не используется.
- В `audit_log` помимо полей из КП есть `reason` (причина изменения).
- В начальных SQL-данных имеются заглушки хешей. `passwords.py` формирует Argon2-хеши; старые хеши Werkzeug поддерживаются и обновляются после успешного входа.


## 7. Целевая матрица прав «Роль × Объект × Действие» (уточнённое КП)

C — создание, R — чтение, U — изменение, D — удаление; «—» — доступа нет. Права должен проверять сервер приложения; скрытие кнопок не считается защитой. Это проектная матрица, а не подтверждение реализации всех прав в текущем Flask-коде. «свои» — только записи самого пользователя; «своих курсов» — записи курсов, где он автор.

| Объект | Администратор | Тренер | Пользователь | Блогер | Аналитик-бухгалтер |
|---|---|---|---|---|---|
| `users` | CRUD | RU (свой) | RU (свой) | RU (свой) | R (ПДн маскируются) |
| `roles` | CRUD | — | — | — | R |
| `user_settings` | CRUD | RU (свои) | RU (свои) | RU (свои) | R |
| `api_tokens` | CRUD | — | — | — | — |
| `exercises` | R | CRUD | R (по доступу) | — | R |
| `courses` | R | CRUD (свои) | R (опубликованные) | R (публичный каталог) | R |
| `workouts`, `workout_exercises` | R | CRUD (своих курсов) | R (по доступу) | — | R |
| `workout_progress` | R | R (своих курсов) | CR (свои) | — | R |
| `test_attempts` | R | R (своих курсов) | CR (свои) | — | R |
| `blog_videos` | R/D (модерация, не создание) | R (своих курсов) | R (по доступу к тренировке) | CRUD (свои материалы) | R (по разрешённым правам) |
| `certificates` | RU (аннулирование) | R (своих курсов) | R (свои) | R (публичная проверка) | R |
| `subscription_plans` | CRUD | R | R | — | R |
| `subscriptions` | RU | — | CRU (свои, разрешённые операции) | — | CRUD |
| `payments` (включая возвраты) | RU | — | CR (свои) | — | CRUD |
| `bank_statement_lines` | R | — | — | — | CRUD |
| `products` | CRUD | — | R (активные) | R (активные) | R |
| `orders`, `order_items` | RU | — | CR (свои) | — | CRUD |
| `audit_log` | R | — | — | — | R |
| Отчёты и графики | R | — | — | — | R (формирование и экспорт) |

Примечания:
- **Блогер** входит через сайт с почтой и паролем, прикрепляет фото и видео к тренировкам. API-токен `catalog:read`, `workout:write` (совместимость с `blog:write`) — дополнительный способ интеграции. Гость видит только три исходных курса и товары; пять новых курсов доступны после входа. Гость не является ролью БД.
- **Блогер** добавляет видео в `blog_videos` (черновик → публикация); опубликованное видео обязано иметь дату публикации. Видео может быть привязано к курсу.
- **Аналитик-бухгалтер** управляет финансовыми объектами через разрешённые операции, формирует готовые отчёты с фильтром периода. Отдельная таблица дашбордов не требуется. Секреты и закрытые персональные данные недоступны.
- Изменение и удаление проведённых заказов, подписок и платежей выполняется с причиной и записью в `audit_log`. Запреты триггеров (отрицательный остаток, неизменяемость выданного сертификата, защита позиций проведённого заказа) и ограничения внешних ключей действуют для всех ролей, в том числе удаление платежа, на который ссылаются другие записи, будет отклонено.


## 8. Проверочный выпуск

- 20 предметных таблиц и прежние данные сохранены. Функции и ограничения SQL не изменялись при добавлении испытаний.
- В коде присутствуют кабинеты тренера и блогера, администрирование, аналитика, заказы, прогресс, API и отдельный сервис резервного копирования.
- Добавлены проверка недоступности БД, диагностика и аудит в админке, тест восстановления и нагрузочный тест. GitHub Actions настроен без контейнеров.
- Полная проверка PostgreSQL, браузера и отчётов ещё не выполнена в текущей среде. Целевая матрица прав и старые графические схемы не заменяют подтверждение фактической реализации.
- Отказ от контейнеризации и упрощение подробных требований следует согласовать с преподавателем.
