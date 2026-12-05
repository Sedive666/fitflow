CREATE OR REPLACE VIEW active_subscriptions AS
SELECT s.*,p.name AS plan_name,p.shop_discount_percent,p.free_workout_limit
FROM subscriptions s JOIN subscription_plans p USING(plan_id)
WHERE s.status IN ('active','paused') AND s.payment_status='paid' AND p.price>0
  AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
  AND (s.status='active' OR (s.pause_end IS NOT NULL AND CURRENT_DATE >= s.pause_end))
  AND NOT (s.pause_start IS NOT NULL AND CURRENT_DATE >= s.pause_start AND CURRENT_DATE < s.pause_end);

CREATE OR REPLACE FUNCTION pause_subscription(p_sub INT,p_from DATE,p_to DATE,p_reason TEXT DEFAULT NULL)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE s subscriptions%ROWTYPE;
BEGIN
  SELECT * INTO STRICT s FROM subscriptions WHERE subscription_id=p_sub FOR UPDATE;
  IF s.status <> 'active' OR s.payment_status <> 'paid' OR p_from < CURRENT_DATE
      OR p_to <= p_from OR p_from < s.start_date OR p_from > s.end_date
      OR (s.pause_end IS NOT NULL AND s.pause_end > CURRENT_DATE) THEN
    RAISE EXCEPTION 'Неверный или пересекающийся период паузы';
  END IF;
  PERFORM set_config('app.reason',coalesce(p_reason,'Пауза подписки'),true);
  UPDATE subscriptions SET pause_start=p_from,pause_end=p_to,end_date=end_date+(p_to-p_from)
   WHERE subscription_id=p_sub;
END $$;
