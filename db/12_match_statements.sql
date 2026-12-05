CREATE OR REPLACE FUNCTION match_bank_statement()
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE line_rec RECORD; candidates INT; pay_id INT; changed INT := 0;
BEGIN
  FOR line_rec IN SELECT * FROM bank_statement_lines WHERE match_status='unmatched' LOOP
    SELECT count(*),min(p.payment_id) INTO candidates,pay_id
    FROM payments p LEFT JOIN subscriptions s ON s.subscription_id=p.subscription_id
    LEFT JOIN orders o ON o.order_id=p.order_id
    WHERE p.status='succeeded' AND p.amount=abs(line_rec.amount)
      AND ((p.invoice_number IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(p.invoice_number))>0)
        OR (p.external_code IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(p.external_code))>0)
        OR (s.subscription_number IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(s.subscription_number))>0)
        OR (o.order_number IS NOT NULL AND strpos(lower(coalesce(line_rec.purpose,'')),lower(o.order_number))>0));
    IF candidates=1 THEN
      UPDATE bank_statement_lines SET payment_id=pay_id,match_status='matched' WHERE line_id=line_rec.line_id;
      changed:=changed+1;
    ELSIF candidates>1 THEN
      UPDATE bank_statement_lines SET match_status='ambiguous' WHERE line_id=line_rec.line_id;
    END IF;
  END LOOP;
  RETURN changed;
END $$;
