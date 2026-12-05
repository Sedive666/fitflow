DROP TRIGGER IF EXISTS audit_api_tokens ON api_tokens;
CREATE TRIGGER audit_api_tokens AFTER INSERT OR UPDATE OR DELETE ON api_tokens
FOR EACH ROW EXECUTE FUNCTION trg_audit_row('token_id');
