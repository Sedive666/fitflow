BEGIN;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE roles (
  role_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name VARCHAR(30) NOT NULL UNIQUE,
  description VARCHAR(200)
);

CREATE TABLE users (
  user_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  role_id INT NOT NULL REFERENCES roles(role_id) ON DELETE RESTRICT,
  email VARCHAR(100) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  full_name VARCHAR(100) NOT NULL,
  training_level VARCHAR(20),
  pd_consent BOOLEAN NOT NULL DEFAULT FALSE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT ck_users_email CHECK (email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  CONSTRAINT ck_users_level CHECK (training_level IS NULL OR training_level IN ('beginner','intermediate','advanced'))
);

CREATE TABLE user_settings (
  user_id INT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  theme VARCHAR(10) NOT NULL DEFAULT 'light',
  language VARCHAR(5) NOT NULL DEFAULT 'ru',
  date_format VARCHAR(20) NOT NULL DEFAULT 'DD.MM.YYYY',
  currency VARCHAR(3) NOT NULL DEFAULT 'RUB',
  decimal_sep VARCHAR(1) NOT NULL DEFAULT ',',
  units VARCHAR(10) NOT NULL DEFAULT 'kg',
  page_size INT NOT NULL DEFAULT 50,
  saved_filters JSONB NOT NULL DEFAULT '{}'::jsonb,
  CONSTRAINT ck_settings_theme CHECK (theme IN ('light','dark')),
  CONSTRAINT ck_settings_language CHECK (language IN ('ru','en')),
  CONSTRAINT ck_settings_currency CHECK (currency ~ '^[A-Z]{3}$'),
  CONSTRAINT ck_settings_decimal CHECK (decimal_sep IN (',','.')),
  CONSTRAINT ck_settings_units CHECK (units IN ('kg','lb')),
  CONSTRAINT ck_settings_page CHECK (page_size BETWEEN 10 AND 200)
);

CREATE TABLE api_tokens (
  token_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  token_hash VARCHAR(255) NOT NULL UNIQUE,
  scopes VARCHAR(255) NOT NULL,
  expires_at TIMESTAMP NOT NULL,
  is_revoked BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE exercises (
  exercise_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  alternative_id INT REFERENCES exercises(exercise_id) ON DELETE SET NULL,
  name VARCHAR(100) NOT NULL,
  muscle_group VARCHAR(50) NOT NULL,
  technique TEXT,
  equipment VARCHAR(100),
  difficulty VARCHAR(20) NOT NULL,
  video_url VARCHAR(255),
  CONSTRAINT ck_exercises_alt_self CHECK (alternative_id IS NULL OR alternative_id <> exercise_id),
  CONSTRAINT ck_exercises_difficulty CHECK (difficulty IN ('easy','medium','hard'))
);

CREATE TABLE courses (
  course_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  author_id INT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
  course_code VARCHAR(20) NOT NULL UNIQUE,
  title VARCHAR(150) NOT NULL,
  goal VARCHAR(100),
  level VARCHAR(20) NOT NULL,
  access_level VARCHAR(10) NOT NULL,
  is_published BOOLEAN NOT NULL DEFAULT FALSE,
  passing_threshold_pct INT NOT NULL DEFAULT 70,
  max_attempts INT NOT NULL DEFAULT 3,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT ck_courses_level CHECK (level IN ('beginner','intermediate','advanced')),
  CONSTRAINT ck_courses_access CHECK (access_level IN ('free','premium')),
  CONSTRAINT ck_courses_threshold CHECK (passing_threshold_pct BETWEEN 0 AND 100),
  CONSTRAINT ck_courses_attempts CHECK (max_attempts > 0)
);

CREATE TABLE workouts (
  workout_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  course_id INT NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
  title VARCHAR(150) NOT NULL,
  day_number INT,
  position INT NOT NULL,
  CONSTRAINT ck_workouts_day CHECK (day_number IS NULL OR day_number > 0),
  CONSTRAINT ck_workouts_position CHECK (position > 0),
  CONSTRAINT uq_workouts_position UNIQUE (course_id, position)
);

CREATE TABLE workout_exercises (
  workout_id INT NOT NULL REFERENCES workouts(workout_id) ON DELETE CASCADE,
  exercise_id INT NOT NULL REFERENCES exercises(exercise_id) ON DELETE RESTRICT,
  sets INT NOT NULL,
  reps INT NOT NULL,
  weight_kg NUMERIC(6,2),
  tempo VARCHAR(20),
  rest_seconds INT,
  position INT NOT NULL,
  PRIMARY KEY (workout_id, exercise_id),
  CONSTRAINT uq_we_position UNIQUE (workout_id, position),
  CONSTRAINT ck_we_sets CHECK (sets > 0),
  CONSTRAINT ck_we_reps CHECK (reps > 0),
  CONSTRAINT ck_we_weight CHECK (weight_kg IS NULL OR weight_kg >= 0),
  CONSTRAINT ck_we_rest CHECK (rest_seconds IS NULL OR rest_seconds >= 0),
  CONSTRAINT ck_we_position CHECK (position > 0)
);

CREATE TABLE workout_progress (
  progress_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  workout_id INT NOT NULL REFERENCES workouts(workout_id) ON DELETE CASCADE,
  completed_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT uq_progress_user_workout UNIQUE (user_id, workout_id)
);

CREATE TABLE test_attempts (
  attempt_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  course_id INT NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
  attempt_no INT NOT NULL,
  score_pct INT NOT NULL,
  is_passed BOOLEAN NOT NULL,
  taken_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT uq_attempt UNIQUE (user_id, course_id, attempt_no),
  CONSTRAINT ck_attempt_no CHECK (attempt_no > 0),
  CONSTRAINT ck_attempt_score CHECK (score_pct BETWEEN 0 AND 100)
);

CREATE TABLE certificates (
  certificate_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
  course_id INT NOT NULL REFERENCES courses(course_id) ON DELETE RESTRICT,
  number VARCHAR(30) NOT NULL UNIQUE,
  issued_at TIMESTAMP NOT NULL DEFAULT now(),
  status VARCHAR(12) NOT NULL DEFAULT 'issued',
  revoke_reason VARCHAR(200),
  CONSTRAINT uq_cert_user_course UNIQUE (user_id, course_id),
  CONSTRAINT ck_cert_status CHECK (status IN ('issued','revoked')),
  CONSTRAINT ck_cert_reason CHECK (status = 'issued' OR revoke_reason IS NOT NULL)
);

CREATE TABLE blog_videos (
  video_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  author_id INT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
  course_id INT REFERENCES courses(course_id) ON DELETE SET NULL,
  title VARCHAR(150) NOT NULL,
  description TEXT,
  video_url VARCHAR(255) NOT NULL,
  duration_seconds INT NOT NULL,
  status VARCHAR(12) NOT NULL DEFAULT 'draft',
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  published_at TIMESTAMP,
  CONSTRAINT ck_video_duration CHECK (duration_seconds BETWEEN 1 AND 60),
  CONSTRAINT ck_video_status CHECK (status IN ('draft','published')),
  CONSTRAINT ck_video_published CHECK (status = 'draft' OR published_at IS NOT NULL)
);

CREATE TABLE subscription_plans (
  plan_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name VARCHAR(50) NOT NULL UNIQUE,
  duration_days INT NOT NULL,
  price NUMERIC(10,2) NOT NULL,
  shop_discount_percent INT NOT NULL DEFAULT 0,
  free_workout_limit INT NOT NULL DEFAULT 0,
  CONSTRAINT ck_plans_duration CHECK (duration_days > 0),
  CONSTRAINT ck_plans_price CHECK (price >= 0),
  CONSTRAINT ck_plans_discount CHECK (shop_discount_percent BETWEEN 0 AND 100),
  CONSTRAINT ck_plans_limit CHECK (free_workout_limit >= 0)
);

CREATE TABLE subscriptions (
  subscription_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
  plan_id INT NOT NULL REFERENCES subscription_plans(plan_id) ON DELETE RESTRICT,
  subscription_number VARCHAR(20) NOT NULL UNIQUE,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  pause_start DATE,
  pause_end DATE,
  status VARCHAR(20) NOT NULL DEFAULT 'pending',
  amount_paid NUMERIC(10,2) NOT NULL DEFAULT 0,
  payment_status VARCHAR(20) NOT NULL DEFAULT 'unpaid',
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT ck_subs_dates CHECK (end_date > start_date),
  CONSTRAINT ck_subs_pause CHECK ((pause_start IS NULL AND pause_end IS NULL) OR
    (pause_start IS NOT NULL AND pause_end IS NOT NULL AND pause_end > pause_start)),
  CONSTRAINT ck_subs_status CHECK (status IN ('pending','active','paused','expired','cancelled')),
  CONSTRAINT ck_subs_amount CHECK (amount_paid >= 0),
  CONSTRAINT ck_subs_paid CHECK (payment_status IN ('unpaid','paid','refunded')),
  CONSTRAINT ex_subs_overlap EXCLUDE USING gist
    (user_id WITH =, daterange(start_date,end_date,'[]') WITH &&)
    WHERE (status IN ('active','paused'))
);

CREATE TABLE products (
  product_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  category VARCHAR(50) NOT NULL,
  name VARCHAR(150) NOT NULL,
  brand VARCHAR(80),
  sku VARCHAR(40) NOT NULL UNIQUE,
  unit VARCHAR(10) NOT NULL,
  price NUMERIC(10,2) NOT NULL,
  stock_qty INT NOT NULL DEFAULT 0,
  photo_url VARCHAR(255),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CONSTRAINT ck_products_price CHECK (price >= 0),
  CONSTRAINT ck_products_stock CHECK (stock_qty >= 0)
);

CREATE TABLE orders (
  order_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
  order_number VARCHAR(20) NOT NULL UNIQUE,
  subtotal NUMERIC(10,2) NOT NULL,
  discount NUMERIC(10,2) NOT NULL DEFAULT 0,
  total NUMERIC(10,2) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'new',
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT ck_orders_amounts CHECK (subtotal >= 0 AND discount >= 0 AND total >= 0),
  CONSTRAINT ck_orders_total CHECK (total = subtotal-discount),
  CONSTRAINT ck_orders_status CHECK (status IN ('new','paid','cancelled','refunded'))
);

CREATE TABLE order_items (
  order_item_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id INT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
  product_id INT NOT NULL REFERENCES products(product_id) ON DELETE RESTRICT,
  price_snapshot NUMERIC(10,2) NOT NULL,
  discount_percent_snapshot INT NOT NULL DEFAULT 0,
  quantity INT NOT NULL,
  line_total NUMERIC(10,2) NOT NULL,
  CONSTRAINT uq_items_order_product UNIQUE (order_id, product_id),
  CONSTRAINT ck_items_discount CHECK (discount_percent_snapshot BETWEEN 0 AND 100),
  CONSTRAINT ck_items_price CHECK (price_snapshot >= 0),
  CONSTRAINT ck_items_qty CHECK (quantity > 0),
  CONSTRAINT ck_items_total CHECK (line_total = round(price_snapshot*quantity*(100-discount_percent_snapshot)/100.0,2))
);

CREATE TABLE payments (
  payment_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  subscription_id INT REFERENCES subscriptions(subscription_id) ON DELETE RESTRICT,
  order_id INT REFERENCES orders(order_id) ON DELETE RESTRICT,
  parent_payment_id INT REFERENCES payments(payment_id) ON DELETE RESTRICT,
  type VARCHAR(10) NOT NULL DEFAULT 'payment',
  amount NUMERIC(10,2) NOT NULL,
  payment_method VARCHAR(20) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'pending',
  external_code VARCHAR(64) UNIQUE,
  invoice_number VARCHAR(20),
  invoice_pdf_url VARCHAR(255),
  refund_reason VARCHAR(200),
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT ck_pay_amount CHECK (amount > 0),
  CONSTRAINT ck_pay_method CHECK (payment_method IN ('card','invoice','sbp')),
  CONSTRAINT ck_pay_status CHECK (status IN ('pending','succeeded','failed')),
  CONSTRAINT ck_pay_type CHECK (type IN ('payment','refund')),
  CONSTRAINT ck_pay_target CHECK ((subscription_id IS NOT NULL)::int+(order_id IS NOT NULL)::int = 1),
  CONSTRAINT ck_pay_refund CHECK (
    (type='payment' AND parent_payment_id IS NULL AND refund_reason IS NULL) OR
    (type='refund' AND parent_payment_id IS NOT NULL AND refund_reason IS NOT NULL))
);

CREATE TABLE bank_statement_lines (
  line_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  statement_date DATE NOT NULL,
  amount NUMERIC(10,2) NOT NULL,
  purpose VARCHAR(255),
  payment_id INT REFERENCES payments(payment_id) ON DELETE SET NULL,
  match_status VARCHAR(20) NOT NULL DEFAULT 'unmatched',
  CONSTRAINT ck_bank_amount CHECK (amount <> 0),
  CONSTRAINT ck_bank_match CHECK (match_status IN ('matched','unmatched','ambiguous'))
);

CREATE TABLE audit_log (
  audit_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id INT REFERENCES users(user_id) ON DELETE SET NULL,
  table_name VARCHAR(50) NOT NULL,
  record_id INT NOT NULL,
  action VARCHAR(10) NOT NULL,
  ip_address VARCHAR(45),
  user_agent VARCHAR(255),
  correlation_id VARCHAR(36),
  reason VARCHAR(200),
  old_values JSONB,
  new_values JSONB,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT ck_audit_action CHECK (action IN ('INSERT','UPDATE','DELETE','DENIED'))
);

CREATE INDEX ix_api_tokens_user ON api_tokens(user_id);
CREATE INDEX ix_exercises_group ON exercises(muscle_group);
CREATE INDEX ix_courses_author ON courses(author_id);
CREATE INDEX ix_courses_catalog ON courses(is_published,access_level,level);
CREATE INDEX ix_progress_workout ON workout_progress(workout_id);
CREATE INDEX ix_attempts_course ON test_attempts(course_id);
CREATE INDEX ix_certificates_course ON certificates(course_id);
CREATE INDEX ix_videos_author ON blog_videos(author_id);
CREATE INDEX ix_videos_course ON blog_videos(course_id);
CREATE INDEX ix_videos_feed ON blog_videos(status,published_at DESC);
CREATE INDEX ix_subs_plan ON subscriptions(plan_id);
CREATE INDEX ix_subs_user_end ON subscriptions(user_id,end_date);
CREATE INDEX ix_products_filter ON products(is_active,category);
CREATE INDEX ix_orders_user ON orders(user_id,created_at DESC);
CREATE INDEX ix_items_product ON order_items(product_id);
CREATE INDEX ix_pay_order ON payments(order_id);
CREATE INDEX ix_pay_parent ON payments(parent_payment_id);
CREATE INDEX ix_pay_subscription ON payments(subscription_id);
CREATE INDEX ix_bank_payment ON bank_statement_lines(payment_id);
CREATE INDEX ix_audit_created ON audit_log(created_at DESC);
CREATE INDEX ix_audit_record ON audit_log(table_name,record_id);

CREATE VIEW active_subscriptions AS
SELECT s.*,p.name AS plan_name,p.shop_discount_percent,p.free_workout_limit
FROM subscriptions s JOIN subscription_plans p USING(plan_id)
WHERE s.status IN ('active','paused') AND s.payment_status = 'paid'
  AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
  AND NOT (s.pause_start IS NOT NULL AND CURRENT_DATE BETWEEN s.pause_start AND s.pause_end);

COMMIT;
