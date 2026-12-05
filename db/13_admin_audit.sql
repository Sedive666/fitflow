DROP TRIGGER IF EXISTS audit_roles ON roles;
CREATE TRIGGER audit_roles AFTER INSERT OR UPDATE OR DELETE ON roles
FOR EACH ROW EXECUTE FUNCTION trg_audit_row('role_id');
DROP TRIGGER IF EXISTS audit_subscription_plans ON subscription_plans;
CREATE TRIGGER audit_subscription_plans AFTER INSERT OR UPDATE OR DELETE ON subscription_plans
FOR EACH ROW EXECUTE FUNCTION trg_audit_row('plan_id');
DROP TRIGGER IF EXISTS audit_user_settings ON user_settings;
CREATE TRIGGER audit_user_settings AFTER INSERT OR UPDATE OR DELETE ON user_settings
FOR EACH ROW EXECUTE FUNCTION trg_audit_row('user_id');
