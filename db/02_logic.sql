BEGIN;

CREATE OR REPLACE FUNCTION write_audit(
  p_table TEXT, p_record INT, p_action TEXT,
  p_old JSONB DEFAULT NULL, p_new JSONB DEFAULT NULL,
  p_reason TEXT DEFAULT NULL, p_user INT DEFAULT NULL
) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO audit_log(user_id,table_name,record_id,action,old_values,new_values,
                        reason,ip_address,user_agent,correlation_id)
  VALUES(p_user,left(p_table,50),p_record,p_action,p_old,p_new,left(p_reason,200),
    left(current_setting('app.ip',true),45),
    left(current_setting('app.user_agent',true),255),
    left(current_setting('app.correlation_id',true),36));
END $$;

CREATE OR REPLACE FUNCTION trg_audit_row() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
  old_j JSONB; new_j JSONB; rec_id INT; actor INT;
BEGIN
  IF TG_OP <> 'INSERT' THEN old_j := to_jsonb(OLD) - 'password_hash' - 'token_hash'; END IF;
  IF TG_OP <> 'DELETE' THEN new_j := to_jsonb(NEW) - 'password_hash' - 'token_hash'; END IF;
  rec_id := COALESCE((new_j ->> TG_ARGV[0])::INT,(old_j ->> TG_ARGV[0])::INT);
  actor := NULLIF(current_setting('app.user_id',true),'')::INT;
  PERFORM write_audit(TG_TABLE_NAME,rec_id,TG_OP,old_j,new_j,
                      current_setting('app.reason',true),actor);
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER audit_users AFTER INSERT OR UPDATE OR DELETE ON users
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('user_id');
CREATE TRIGGER audit_courses AFTER INSERT OR UPDATE OR DELETE ON courses
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('course_id');
CREATE TRIGGER audit_blog_videos AFTER INSERT OR UPDATE OR DELETE ON blog_videos
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('video_id');
CREATE TRIGGER audit_subscriptions AFTER INSERT OR UPDATE OR DELETE ON subscriptions
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('subscription_id');
CREATE TRIGGER audit_orders AFTER INSERT OR UPDATE OR DELETE ON orders
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('order_id');
CREATE TRIGGER audit_payments AFTER INSERT OR UPDATE OR DELETE ON payments
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('payment_id');
CREATE TRIGGER audit_products AFTER INSERT OR UPDATE OR DELETE ON products
  FOR EACH ROW EXECUTE FUNCTION trg_audit_row('product_id');

CREATE OR REPLACE FUNCTION products_stock_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.stock_qty < 0 THEN
    RAISE EXCEPTION 'Недостаточно товара %, отрицательный остаток запрещён', NEW.sku;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER products_stock_guard BEFORE INSERT OR UPDATE OF stock_qty ON products
  FOR EACH ROW EXECUTE FUNCTION products_stock_guard();

CREATE OR REPLACE FUNCTION certificates_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Сертификат нельзя удалить; используйте аннулирование';
  END IF;
  IF OLD.status = 'issued' AND NEW.status = 'revoked'
     AND NEW.revoke_reason IS NOT NULL
     AND (to_jsonb(OLD)-'status'-'revoke_reason') = (to_jsonb(NEW)-'status'-'revoke_reason') THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'Сертификат нельзя редактировать; разрешено только аннулирование';
END $$;
CREATE TRIGGER certificates_guard BEFORE UPDATE OR DELETE ON certificates
  FOR EACH ROW EXECUTE FUNCTION certificates_guard();

CREATE OR REPLACE FUNCTION order_items_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE oid INT; ostatus TEXT;
BEGIN
  oid := CASE WHEN TG_OP='DELETE' THEN OLD.order_id ELSE NEW.order_id END;
  SELECT status INTO ostatus FROM orders WHERE order_id=oid;
  IF ostatus IS DISTINCT FROM 'new' THEN
    RAISE EXCEPTION 'Позиции заказа % со статусом % менять нельзя', oid, ostatus;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER order_items_guard BEFORE INSERT OR UPDATE OR DELETE ON order_items
  FOR EACH ROW EXECUTE FUNCTION order_items_guard();

CREATE OR REPLACE FUNCTION workout_exercises_equipment() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM workouts w JOIN courses c USING(course_id)
    JOIN exercises e ON e.exercise_id=NEW.exercise_id
    WHERE w.workout_id=NEW.workout_id AND c.access_level='free'
      AND NULLIF(btrim(e.equipment),'') IS NOT NULL
  ) THEN
    RAISE EXCEPTION 'В бесплатном курсе нельзя использовать упражнение с оборудованием';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER workout_exercises_equipment BEFORE INSERT OR UPDATE ON workout_exercises
  FOR EACH ROW EXECUTE FUNCTION workout_exercises_equipment();

CREATE OR REPLACE FUNCTION courses_to_free() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.access_level='free' AND EXISTS (
    SELECT 1 FROM workouts w JOIN workout_exercises we USING(workout_id)
    JOIN exercises e USING(exercise_id)
    WHERE w.course_id=NEW.course_id AND NULLIF(btrim(e.equipment),'') IS NOT NULL
  ) THEN
    RAISE EXCEPTION 'Курс с оборудованием нельзя перевести в free';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER courses_to_free BEFORE UPDATE OF access_level ON courses
  FOR EACH ROW EXECUTE FUNCTION courses_to_free();

CREATE OR REPLACE FUNCTION exercises_equipment_change() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  IF NULLIF(btrim(NEW.equipment),'') IS NOT NULL AND EXISTS (
    SELECT 1 FROM workout_exercises we JOIN workouts w USING(workout_id)
    JOIN courses c USING(course_id)
    WHERE we.exercise_id=NEW.exercise_id AND c.access_level='free'
  ) THEN
    RAISE EXCEPTION 'Упражнение из бесплатного курса не может требовать оборудование';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER exercises_equipment_change BEFORE UPDATE OF equipment ON exercises
  FOR EACH ROW EXECUTE FUNCTION exercises_equipment_change();

CREATE OR REPLACE FUNCTION can_replace_exercise(p_old INT,p_new INT)
RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM exercises a JOIN exercises b ON b.exercise_id=p_new
    WHERE a.exercise_id=p_old AND a.alternative_id=p_new
      AND a.muscle_group=b.muscle_group
  );
$$;

CREATE OR REPLACE FUNCTION check_workout_access(p_user INT,p_workout INT)
RETURNS BOOLEAN LANGUAGE plpgsql STABLE AS $$
DECLARE c RECORD; done_count INT; free_limit INT;
BEGIN
  SELECT c2.course_id,c2.access_level,c2.is_published INTO c
    FROM workouts w JOIN courses c2 USING(course_id)
    WHERE w.workout_id=p_workout;
  IF NOT FOUND OR NOT c.is_published THEN RETURN FALSE; END IF;
  IF EXISTS (SELECT 1 FROM active_subscriptions WHERE user_id=p_user) THEN RETURN TRUE; END IF;
  IF c.access_level='premium' THEN RETURN FALSE; END IF;
  SELECT count(*) INTO done_count FROM workout_progress WHERE user_id=p_user;
  SELECT coalesce(max(free_workout_limit),3) INTO free_limit
    FROM subscription_plans WHERE price=0;
  RETURN done_count < free_limit OR EXISTS (
    SELECT 1 FROM workout_progress WHERE user_id=p_user AND workout_id=p_workout);
END $$;

CREATE OR REPLACE FUNCTION complete_workout(p_user INT,p_workout INT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
  IF NOT check_workout_access(p_user,p_workout) THEN
    PERFORM write_audit('workout_progress',p_workout,'DENIED',NULL,
      jsonb_build_object('user_id',p_user,'workout_id',p_workout),
      'Нет доступа к тренировке',p_user);
    RETURN FALSE;
  END IF;
  INSERT INTO workout_progress(user_id,workout_id)
    VALUES(p_user,p_workout) ON CONFLICT(user_id,workout_id) DO NOTHING;
  RETURN TRUE;
END $$;

CREATE OR REPLACE FUNCTION activate_subscription(
  p_user INT,p_plan INT,p_method TEXT,p_start DATE DEFAULT CURRENT_DATE)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE p subscription_plans%ROWTYPE; sid INT;
BEGIN
  SELECT * INTO STRICT p FROM subscription_plans WHERE plan_id=p_plan;
  INSERT INTO subscriptions(user_id,plan_id,subscription_number,start_date,end_date,
                            status,amount_paid,payment_status)
  VALUES (p_user,p_plan,'SUB-'||substr(replace(gen_random_uuid()::text,'-',''),1,16),
          p_start,p_start+p.duration_days,'active',p.price,'paid')
  RETURNING subscription_id INTO sid;
  IF p.price > 0 THEN
    INSERT INTO payments(subscription_id,amount,payment_method,status,external_code)
      VALUES(sid,p.price,p_method,'succeeded',gen_random_uuid()::text);
  END IF;
  RETURN sid;
END $$;

CREATE OR REPLACE FUNCTION pause_subscription(
  p_sub INT,p_from DATE,p_to DATE,p_reason TEXT DEFAULT NULL)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE s subscriptions%ROWTYPE;
BEGIN
  SELECT * INTO STRICT s FROM subscriptions WHERE subscription_id=p_sub FOR UPDATE;
  IF s.status <> 'active' OR p_to <= p_from OR p_from < s.start_date
      OR p_from > s.end_date THEN
    RAISE EXCEPTION 'Неверный период паузы для подписки %',p_sub;
  END IF;
  PERFORM set_config('app.reason',coalesce(p_reason,'Пауза подписки'),true);
  UPDATE subscriptions SET status='paused',pause_start=p_from,pause_end=p_to,
    end_date=end_date+(p_to-p_from) WHERE subscription_id=p_sub;
END $$;

CREATE OR REPLACE FUNCTION close_expired_subscriptions()
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE n INT;
BEGIN
  UPDATE subscriptions SET status='expired'
  WHERE status IN ('active','paused') AND end_date < CURRENT_DATE;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

CREATE OR REPLACE FUNCTION renew_expiring_subscriptions(p_days INT DEFAULT 7)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE s RECORD; n INT := 0; p subscription_plans%ROWTYPE;
BEGIN
  IF p_days < 0 THEN RAISE EXCEPTION 'Число дней не может быть отрицательным'; END IF;
  FOR s IN SELECT * FROM subscriptions WHERE status='active'
    AND payment_status='paid' AND end_date BETWEEN CURRENT_DATE AND CURRENT_DATE+p_days
  LOOP
    BEGIN
      SELECT * INTO p FROM subscription_plans WHERE plan_id=s.plan_id;
      UPDATE subscriptions SET end_date=end_date+p.duration_days
       WHERE subscription_id=s.subscription_id;
      n := n+1;
    EXCEPTION WHEN OTHERS THEN
      RAISE NOTICE 'Не удалось продлить подписку %: %',s.subscription_id,SQLERRM;
    END;
  END LOOP;
  RETURN n;
END $$;

CREATE OR REPLACE FUNCTION place_order(p_user INT,p_items JSONB)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE oid INT; obj JSONB; p products%ROWTYPE; qty INT;
        discount_pct INT := 0; subtotal_sum NUMERIC(10,2):=0;
        discount_sum NUMERIC(10,2):=0; line_discount NUMERIC(10,2);
BEGIN
  IF jsonb_typeof(p_items) <> 'array' OR jsonb_array_length(p_items)=0 THEN
    RAISE EXCEPTION 'Позиции заказа должны быть непустым JSON-массивом';
  END IF;
  SELECT coalesce(max(shop_discount_percent),0) INTO discount_pct
    FROM active_subscriptions WHERE user_id=p_user;
  INSERT INTO orders(user_id,order_number,subtotal,discount,total)
    VALUES(p_user,'ORD-'||substr(replace(gen_random_uuid()::text,'-',''),1,16),0,0,0)
    RETURNING order_id INTO oid;
  FOR obj IN SELECT value FROM jsonb_array_elements(p_items) LOOP
    qty := (obj->>'quantity')::INT;
    IF qty IS NULL OR qty<=0 THEN RAISE EXCEPTION 'Некорректное количество'; END IF;
    SELECT * INTO STRICT p FROM products WHERE product_id=(obj->>'product_id')::INT FOR UPDATE;
    IF NOT p.is_active OR p.stock_qty<qty THEN
      RAISE EXCEPTION 'Товар % недоступен или закончился',p.sku;
    END IF;
    UPDATE products SET stock_qty=stock_qty-qty WHERE product_id=p.product_id;
    line_discount := round(p.price*qty*discount_pct/100.0,2);
    INSERT INTO order_items(order_id,product_id,price_snapshot,
      discount_percent_snapshot,quantity,line_total)
    VALUES(oid,p.product_id,p.price,discount_pct,qty,p.price*qty-line_discount);
    subtotal_sum:=subtotal_sum+p.price*qty;
    discount_sum:=discount_sum+line_discount;
  END LOOP;
  UPDATE orders SET subtotal=subtotal_sum,discount=discount_sum,
    total=subtotal_sum-discount_sum WHERE order_id=oid;
  RETURN oid;
END $$;

CREATE OR REPLACE FUNCTION pay_order(p_order INT,p_method TEXT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE; pid INT;
BEGIN
  SELECT * INTO STRICT o FROM orders WHERE order_id=p_order FOR UPDATE;
  IF o.status <> 'new' OR o.total <= 0 THEN
    RAISE EXCEPTION 'Заказ нельзя оплатить';
  END IF;
  INSERT INTO payments(order_id,amount,payment_method,status,invoice_number)
    VALUES(p_order,o.total,p_method,'succeeded','INV-'||p_order)
    RETURNING payment_id INTO pid;
  UPDATE orders SET status='paid' WHERE order_id=p_order;
  RETURN pid;
END $$;

CREATE OR REPLACE FUNCTION cancel_order(p_order INT,p_reason TEXT)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE; item RECORD;
BEGIN
  SELECT * INTO STRICT o FROM orders WHERE order_id=p_order FOR UPDATE;
  IF o.status <> 'new' THEN RAISE EXCEPTION 'Можно отменить только неоплаченный заказ'; END IF;
  FOR item IN SELECT product_id,quantity FROM order_items WHERE order_id=p_order LOOP
    UPDATE products SET stock_qty=stock_qty+item.quantity WHERE product_id=item.product_id;
  END LOOP;
  PERFORM set_config('app.reason',coalesce(p_reason,'Отмена заказа'),true);
  UPDATE orders SET status='cancelled' WHERE order_id=p_order;
END $$;

CREATE OR REPLACE FUNCTION refund_payment(p_payment INT,p_reason TEXT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE original payments%ROWTYPE; rid INT; item RECORD;
BEGIN
  SELECT * INTO STRICT original FROM payments WHERE payment_id=p_payment FOR UPDATE;
  IF original.type<>'payment' OR original.status<>'succeeded' OR p_reason IS NULL
    OR btrim(p_reason)='' OR EXISTS(SELECT 1 FROM payments WHERE parent_payment_id=p_payment
                                  AND type='refund' AND status='succeeded') THEN
    RAISE EXCEPTION 'Возврат недоступен или уже выполнен';
  END IF;
  INSERT INTO payments(subscription_id,order_id,parent_payment_id,type,amount,
                       payment_method,status,refund_reason)
  VALUES(original.subscription_id,original.order_id,p_payment,'refund',original.amount,
         original.payment_method,'succeeded',p_reason) RETURNING payment_id INTO rid;
  PERFORM set_config('app.reason',p_reason,true);
  IF original.subscription_id IS NOT NULL THEN
    UPDATE subscriptions SET status='cancelled',payment_status='refunded'
      WHERE subscription_id=original.subscription_id;
  ELSE
    FOR item IN SELECT product_id,quantity FROM order_items WHERE order_id=original.order_id LOOP
      UPDATE products SET stock_qty=stock_qty+item.quantity WHERE product_id=item.product_id;
    END LOOP;
    UPDATE orders SET status='refunded' WHERE order_id=original.order_id;
  END IF;
  RETURN rid;
END $$;

CREATE OR REPLACE FUNCTION final_test_eligibility(p_user INT,p_course INT)
RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM courses c WHERE c.course_id=p_course AND c.is_published
      AND (SELECT count(*) FROM workouts w WHERE w.course_id=p_course)>0
      AND (SELECT count(*) FROM workout_progress wp JOIN workouts w USING(workout_id)
           WHERE wp.user_id=p_user AND w.course_id=p_course)::numeric >=
          0.8*(SELECT count(*) FROM workouts w WHERE w.course_id=p_course)
      AND (SELECT count(*) FROM test_attempts t
           WHERE t.user_id=p_user AND t.course_id=p_course)<c.max_attempts
      AND NOT EXISTS (SELECT 1 FROM certificates k
        WHERE k.user_id=p_user AND k.course_id=p_course AND k.status='issued')
  );
$$;

CREATE OR REPLACE FUNCTION submit_test_attempt(p_user INT,p_course INT,p_score INT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
DECLARE attempt_n INT; threshold INT; passed BOOLEAN;
BEGIN
  PERFORM pg_advisory_xact_lock(p_user,p_course);
  IF NOT final_test_eligibility(p_user,p_course) THEN
    RAISE EXCEPTION 'Пользователь пока не допущен к итоговому тесту';
  END IF;
  SELECT passing_threshold_pct INTO threshold FROM courses WHERE course_id=p_course;
  SELECT count(*)+1 INTO attempt_n FROM test_attempts
    WHERE user_id=p_user AND course_id=p_course;
  passed:=p_score>=threshold;
  INSERT INTO test_attempts(user_id,course_id,attempt_no,score_pct,is_passed)
    VALUES(p_user,p_course,attempt_n,p_score,passed);
  IF passed THEN
    INSERT INTO certificates(user_id,course_id,number)
      VALUES(p_user,p_course,'CERT-'||substr(replace(gen_random_uuid()::text,'-',''),1,20));
  END IF;
  RETURN passed;
END $$;

CREATE OR REPLACE FUNCTION revoke_certificate(p_certificate INT,p_reason TEXT)
RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
  IF p_reason IS NULL OR btrim(p_reason)='' THEN RAISE EXCEPTION 'Укажите причину'; END IF;
  UPDATE certificates SET status='revoked',revoke_reason=p_reason
    WHERE certificate_id=p_certificate AND status='issued';
  IF NOT FOUND THEN RAISE EXCEPTION 'Сертификат не найден или уже аннулирован'; END IF;
END $$;

CREATE OR REPLACE FUNCTION verify_certificate(p_number TEXT)
RETURNS TABLE(valid BOOLEAN,owner_name TEXT,course_title TEXT,issued_at TIMESTAMP)
LANGUAGE sql STABLE AS $$
  SELECT k.status='issued',u.full_name::TEXT,c.title::TEXT,k.issued_at
  FROM certificates k JOIN users u USING(user_id) JOIN courses c USING(course_id)
  WHERE k.number=p_number;
$$;

CREATE OR REPLACE FUNCTION match_bank_statement()
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE line_rec RECORD; candidates INT; pay_id INT; changed INT := 0;
BEGIN
  FOR line_rec IN SELECT * FROM bank_statement_lines WHERE match_status='unmatched' LOOP
    SELECT count(*),min(payment_id) INTO candidates,pay_id
    FROM payments WHERE status='succeeded'
      AND amount=abs(line_rec.amount)
      AND (line_rec.purpose ILIKE '%'||coalesce(invoice_number,'{NONE}')||'%'
           OR line_rec.purpose ILIKE '%'||coalesce(external_code,'{NONE}')||'%')
      AND (invoice_number IS NOT NULL OR external_code IS NOT NULL);
    IF candidates=1 THEN
      UPDATE bank_statement_lines SET payment_id=pay_id,match_status='matched'
        WHERE line_id=line_rec.line_id;
      changed:=changed+1;
    ELSIF candidates>1 THEN
      UPDATE bank_statement_lines SET match_status='ambiguous' WHERE line_id=line_rec.line_id;
    END IF;
  END LOOP;
  RETURN changed;
END $$;

COMMIT;
