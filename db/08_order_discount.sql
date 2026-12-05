CREATE OR REPLACE FUNCTION place_order(p_user INT,p_items JSONB)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE oid INT; obj JSONB; p products%ROWTYPE; qty INT;
        discount_pct INT := 0; subtotal_sum NUMERIC(10,2):=0;
        discount_sum NUMERIC(10,2):=0; line_discount NUMERIC(10,2);
BEGIN
  IF jsonb_typeof(p_items) <> 'array' OR jsonb_array_length(p_items)=0 THEN
    RAISE EXCEPTION 'Позиции заказа должны быть непустым JSON-массивом';
  END IF;
  SELECT CASE WHEN EXISTS(SELECT 1 FROM active_subscriptions WHERE user_id=p_user) THEN 15 ELSE 0 END INTO discount_pct;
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

