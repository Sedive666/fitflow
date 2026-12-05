CREATE OR REPLACE VIEW active_subscriptions AS
SELECT s.*, p.name AS plan_name, p.shop_discount_percent, p.free_workout_limit
FROM subscriptions s JOIN subscription_plans p USING(plan_id)
WHERE s.status='active' AND s.payment_status='paid' AND p.price > 0
  AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
  AND NOT (s.pause_start IS NOT NULL AND CURRENT_DATE BETWEEN s.pause_start AND s.pause_end);

CREATE OR REPLACE FUNCTION activate_subscription(
  p_user INT,p_plan INT,p_method TEXT,p_start DATE DEFAULT CURRENT_DATE)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE p subscription_plans%ROWTYPE; sid INT;
BEGIN
  SELECT * INTO STRICT p FROM subscription_plans WHERE plan_id=p_plan;
  INSERT INTO subscriptions(user_id,plan_id,subscription_number,start_date,end_date,
                            status,amount_paid,payment_status)
  VALUES (p_user,p_plan,'SUB-'||substr(replace(gen_random_uuid()::text,'-',''),1,16),
          p_start,p_start+p.duration_days-1,'active',p.price,'paid')
  RETURNING subscription_id INTO sid;
  IF p.price > 0 THEN
    INSERT INTO payments(subscription_id,amount,payment_method,status,external_code)
      VALUES(sid,p.price,p_method,'succeeded',gen_random_uuid()::text);
  END IF;
  RETURN sid;
END $$;

-- Блокировка пользователя предотвращает одновременное превышение лимита.
CREATE OR REPLACE FUNCTION complete_workout(p_user INT,p_workout INT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
  PERFORM 1 FROM users WHERE user_id=p_user FOR UPDATE;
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
