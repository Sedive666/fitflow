from conftest import new_test_user
from pathlib import Path
from uuid import uuid4


def test_audit_omits_personal_data_and_scrubs_old_rows(db):
    with db() as conn:
        user=new_test_user(conn,uuid4().hex + '@test.local','Тест ФИО','hash',role='user',phone='+79990000000')
        entry=conn.execute("SELECT new_values FROM audit_log WHERE table_name='users' AND record_id=%s ORDER BY audit_id DESC LIMIT 1",(user['user_id'],)).fetchone()
        assert not ({'email','full_name','phone','birth_date','password_hash'} & entry['new_values'].keys())
        conn.execute("""INSERT INTO audit_log(table_name,record_id,action,old_values)
            VALUES('users',%s,'UPDATE',%s::jsonb)""",(user['user_id'],'{"email":"private@example.com","phone":"123","is_active":true}'))
        script=(Path(__file__).resolve().parents[1]/'db'/'19_audit_privacy.sql').read_text(encoding='utf-8')
        conn.execute(script,prepare=False)
        conn.execute(script,prepare=False)
        old=conn.execute("SELECT old_values FROM audit_log WHERE table_name='users' AND record_id=%s AND old_values IS NOT NULL ORDER BY audit_id DESC LIMIT 1",(user['user_id'],)).fetchone()['old_values']
        assert old == {'is_active':True}