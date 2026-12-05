ALTER TABLE audit_log ALTER COLUMN action TYPE varchar(20);
ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS ck_audit_action;
ALTER TABLE audit_log ADD CONSTRAINT ck_audit_action CHECK(action IN ('INSERT','UPDATE','DELETE','DENIED','LOGIN','LOGOUT','REGISTER','FAILED','START','FINISH','TEST','IMPORT','EXPORT','BACKUP','RESTORE'));
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS role_snapshot varchar(30);
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS outcome varchar(20);
CREATE OR REPLACE FUNCTION write_audit(p_table TEXT,p_record INT,p_action TEXT,p_old JSONB DEFAULT NULL,p_new JSONB DEFAULT NULL,p_reason TEXT DEFAULT NULL,p_user INT DEFAULT NULL)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE actor_role text;
BEGIN
  SELECT r.name INTO actor_role FROM users u JOIN roles r USING(role_id) WHERE u.user_id=p_user;
  INSERT INTO audit_log(table_name,record_id,action,old_values,new_values,reason,user_id,ip_address,user_agent,correlation_id,role_snapshot,outcome)
  VALUES(p_table,p_record,p_action,p_old,p_new,p_reason,p_user,
    NULLIF(current_setting('app.ip',true),''),left(current_setting('app.user_agent',true),255),
    left(current_setting('app.correlation_id',true),36),actor_role,
    CASE WHEN p_action IN ('DENIED','FAILED') THEN 'failure' ELSE 'success' END);
END $$;
