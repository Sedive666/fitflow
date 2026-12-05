UPDATE audit_log SET old_values=old_values-'email'-'full_name'-'phone'-'birth_date'-'email_hmac',
                     new_values=new_values-'email'-'full_name'-'phone'-'birth_date'-'email_hmac'
WHERE table_name='users' AND (old_values IS NOT NULL OR new_values IS NOT NULL);

CREATE OR REPLACE FUNCTION trg_audit_row() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE old_j JSONB; new_j JSONB; rec_id INT; actor INT;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    old_j := to_jsonb(OLD) - 'password_hash' - 'token_hash' - 'email' - 'full_name' - 'phone' - 'birth_date' - 'email_hmac';
  END IF;
  IF TG_OP <> 'DELETE' THEN
    new_j := to_jsonb(NEW) - 'password_hash' - 'token_hash' - 'email' - 'full_name' - 'phone' - 'birth_date' - 'email_hmac';
  END IF;
  rec_id := COALESCE((new_j ->> TG_ARGV[0])::INT,(old_j ->> TG_ARGV[0])::INT);
  actor := NULLIF(current_setting('app.user_id',true),'')::INT;
  PERFORM write_audit(TG_TABLE_NAME,rec_id,TG_OP,old_j,new_j,current_setting('app.reason',true),actor);
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
