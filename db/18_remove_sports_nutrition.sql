-- Удаляются только данные магазина. Платежи и возвраты по подпискам сохраняются.
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='payments' AND column_name='order_id') THEN
    DELETE FROM bank_statement_lines WHERE payment_id IN (SELECT payment_id FROM payments WHERE order_id IS NOT NULL);
    DELETE FROM payments WHERE order_id IS NOT NULL AND parent_payment_id IS NOT NULL;
    DELETE FROM payments WHERE order_id IS NOT NULL;
  END IF;
END $$;

DROP FUNCTION IF EXISTS place_order(integer,jsonb);
DROP FUNCTION IF EXISTS pay_order(integer,text);
DROP FUNCTION IF EXISTS cancel_order(integer,text);
ALTER TABLE payments DROP CONSTRAINT IF EXISTS ck_pay_target;
ALTER TABLE payments DROP COLUMN IF EXISTS order_id;
ALTER TABLE payments ALTER COLUMN subscription_id SET NOT NULL;
DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS products;
DROP FUNCTION IF EXISTS order_items_guard();
DROP FUNCTION IF EXISTS products_stock_guard();

DROP VIEW IF EXISTS active_subscriptions;
ALTER TABLE subscription_plans DROP COLUMN IF EXISTS shop_discount_percent;
CREATE VIEW active_subscriptions AS
SELECT s.*,p.name AS plan_name,p.free_workout_limit
FROM subscriptions s JOIN subscription_plans p USING(plan_id)
WHERE s.status IN ('active','paused') AND s.payment_status='paid' AND p.price>0
  AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
  AND (s.status='active' OR (s.pause_end IS NOT NULL AND CURRENT_DATE >= s.pause_end))
  AND NOT (s.pause_start IS NOT NULL AND CURRENT_DATE >= s.pause_start AND CURRENT_DATE < s.pause_end);

CREATE OR REPLACE FUNCTION refund_payment(p_payment INT,p_reason TEXT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE original payments%ROWTYPE; rid INT;
BEGIN
  SELECT * INTO STRICT original FROM payments WHERE payment_id=p_payment FOR UPDATE;
  IF original.type<>'payment' OR original.status<>'succeeded' OR p_reason IS NULL OR btrim(p_reason)=''
    OR EXISTS(SELECT 1 FROM payments WHERE parent_payment_id=p_payment AND type='refund' AND status='succeeded') THEN
    RAISE EXCEPTION 'Возврат недоступен или уже выполнен';
  END IF;
  INSERT INTO payments(subscription_id,parent_payment_id,type,amount,payment_method,status,refund_reason)
  VALUES(original.subscription_id,p_payment,'refund',original.amount,original.payment_method,'succeeded',p_reason)
  RETURNING payment_id INTO rid;
  PERFORM set_config('app.reason',p_reason,true);
  UPDATE subscriptions SET status='cancelled',payment_status='refunded' WHERE subscription_id=original.subscription_id;
  RETURN rid;
END $$;

CREATE OR REPLACE FUNCTION match_bank_statement()
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE line_rec RECORD; candidates INT; pay_id INT; changed INT := 0;
BEGIN
  FOR line_rec IN SELECT * FROM bank_statement_lines WHERE match_status='unmatched' LOOP
    SELECT count(*),min(p.payment_id) INTO candidates,pay_id
    FROM payments p JOIN subscriptions s ON s.subscription_id=p.subscription_id
    WHERE p.status='succeeded' AND p.amount=abs(line_rec.amount)
      AND ((p.invoice_number IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(p.invoice_number))>0)
        OR (p.external_code IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(p.external_code))>0)
        OR (s.subscription_number IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(s.subscription_number))>0));
    IF candidates=1 THEN
      UPDATE bank_statement_lines SET payment_id=pay_id,match_status='matched' WHERE line_id=line_rec.line_id;
      changed:=changed+1;
    ELSIF candidates>1 THEN
      UPDATE bank_statement_lines SET match_status='ambiguous' WHERE line_id=line_rec.line_id;
    END IF;
  END LOOP;
  RETURN changed;
END $$;
