CREATE OR REPLACE FUNCTION pay_order(p_order INT,p_method TEXT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE; pid INT;
BEGIN
  SELECT * INTO STRICT o FROM orders WHERE order_id=p_order FOR UPDATE;
  IF o.status <> 'new' OR o.total <= 0 THEN
    RAISE EXCEPTION 'Заказ нельзя оплатить';
  END IF;
  INSERT INTO payments(order_id,amount,payment_method,status,invoice_number,invoice_pdf_url)
    VALUES(p_order,o.total,p_method,'succeeded','INV-'||p_order,'/orders/'||p_order||'/receipt')
    RETURNING payment_id INTO pid;
  UPDATE orders SET status='paid' WHERE order_id=p_order;
  RETURN pid;
END $$;
