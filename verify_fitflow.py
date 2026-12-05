"""Одна команда для независимых проверок на локальной fitflow_test (без Docker)."""
from datetime import datetime
from getpass import getpass
from pathlib import Path
import json
import os
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parent


def main():
    try:
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        from database import database_url
        import pytest, flask
    except ImportError as error:
        print(f'Не хватает зависимостей: {error}. Установи python -m pip install -r requirements-test.txt')
        return 2
    url=database_url(test=True)
    params=conninfo_to_dict(url)
    host=params.get('host') or os.environ.get('PGHOST','localhost')
    if params.get('dbname')!='fitflow_test' or host not in ('localhost','127.0.0.1','::1') or params.get('hostaddr','') not in ('','127.0.0.1','::1') or 'service' in params:
        print('Прекращено: проверки разрешены только на локальной fitflow_test.')
        return 2
    if not os.environ.get('PGPASSWORD') and not params.get('password'):
        os.environ['PGPASSWORD']=getpass('Пароль PostgreSQL для тестовой БД: ')
    try:
        with psycopg.connect(url, connect_timeout=5) as conn:
            assert conn.execute('SELECT current_database()').fetchone()[0]=='fitflow_test'
    except (psycopg.Error, AssertionError):
        print('Не удалось подключиться к fitflow_test. Проверь пароль, запусти PostgreSQL и создай пустую fitflow_test в pgAdmin, если её нет.')
        return 2
    if os.name=='nt':
        if not os.environ.get('FITFLOW_PG_BIN'):
            path=Path(r'C:\Program Files\PostgreSQL\16\bin')
            if (path/'pg_dump.exe').is_file(): os.environ['FITFLOW_PG_BIN']=str(path)
        if not os.environ.get('FITFLOW_CHROMIUM_PATH'):
            for variable in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
                if not os.environ.get(variable): continue
                path=Path(os.environ[variable])/'Google'/'Chrome'/'Application'/'chrome.exe'
                if path.is_file():
                    os.environ['FITFLOW_CHROMIUM_PATH']=str(path); break
    # Даже тесты с фабрикой приложения без явного URL не используют рабочую БД.
    os.environ['FITFLOW_DATABASE_URL']=url
    os.environ['FITFLOW_TEST_DATABASE_URL']=url
    folder=ROOT/'reports'; folder.mkdir(exist_ok=True)
    # Не оставляем старый отчёт нагрузки, если новый запуск завершится раньше.
    for name in ('load_results.json','verification_summary.json','verification_results.zip','suite.xml','load.xml','suite.log','load.log'):
        (folder/name).unlink(missing_ok=True)
    stages=[('suite',['--ignore=tests/test_acceptance_load.py']),('load',['tests/test_acceptance_load.py'])]
    results={}
    for stage,args in stages:
        cmd=[sys.executable,'-m','pytest','-q','--durations=12',f'--junitxml={folder/stage}.xml',*args]
        print(f'\n=== {stage}: запуск ===',flush=True)
        with (folder/f'{stage}.log').open('w',encoding='utf-8') as log:
            process=subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                text=True,encoding='utf-8',errors='replace',env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONUTF8':'1'})
            for line in process.stdout:
                log.write(line); log.flush(); print(line,end='',flush=True)
            code=process.wait()
        results[stage]={'exit_code':code}
        xml=folder/f'{stage}.xml'
        if xml.exists():
            import xml.etree.ElementTree as ET
            root=ET.parse(xml).getroot()
            suites=[root] if root.tag=='testsuite' else root.findall('testsuite')
            results[stage].update({k:sum(int(s.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')})
            results[stage]['seconds']=round(sum(float(s.get('time',0)) for s in suites),3)
    summary={'finished_at':datetime.now().astimezone().isoformat(),'database':'fitflow_test','stages':results}
    if (folder/'load_results.json').exists():
        summary['load']=json.loads((folder/'load_results.json').read_text(encoding='utf-8'))
    (folder/'verification_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    with zipfile.ZipFile(folder/'verification_results.zip','w',zipfile.ZIP_DEFLATED) as archive:
        for name in ('verification_summary.json','suite.log','suite.xml','load.log','load.xml','load_results.json'):
            if (folder/name).is_file(): archive.write(folder/name,name)
    print('\nРезультаты: reports/verification_results.zip. Пропущенные испытания не считаются пройденными.')
    return int(any(r['exit_code'] or r.get('skipped',0) for r in results.values()))

if __name__=='__main__':
    raise SystemExit(main())
