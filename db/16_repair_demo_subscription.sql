-- Обычных пользователей, их пароли и подписки миграция не затрагивает.
DO $$
DECLARE demo_id integer; premium_plan integer; days integer;
BEGIN
  SELECT user_id INTO demo_id FROM users WHERE email = 'premium@fitflow.local';
  SELECT plan_id, duration_days INTO premium_plan, days FROM subscription_plans WHERE name = 'Премиум' AND price > 0;
  IF demo_id IS NULL OR premium_plan IS NULL THEN RETURN; END IF;
  IF EXISTS (SELECT 1 FROM active_subscriptions WHERE user_id = demo_id) THEN RETURN; END IF;
  -- Не изменяем уже оформленные платные подписки, включая будущие и паузу.
  IF EXISTS (SELECT 1 FROM subscriptions s JOIN subscription_plans p USING(plan_id)
             WHERE s.user_id=demo_id AND p.price>0 AND s.status IN ('active','paused')
               AND s.end_date>=CURRENT_DATE) THEN RETURN; END IF;
  UPDATE subscriptions s SET status='cancelled' FROM subscription_plans p
   WHERE s.plan_id=p.plan_id AND s.user_id=demo_id AND p.price=0
     AND s.status IN ('active','paused') AND s.start_date<=CURRENT_DATE+days-1 AND s.end_date>=CURRENT_DATE;
  PERFORM activate_subscription(demo_id,premium_plan,'sbp');
END $$;