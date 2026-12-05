"""Проверки, не требующие Flask/PostgreSQL. Не заменяют испытания сайта."""
from pathlib import Path
import ast
import re
from time import perf_counter
from jinja2 import Environment
from csv_imports import parse_csv

ROOT=Path(__file__).resolve().parents[1]


def test_all_python_files_and_templates_parse():
    paths=list(ROOT.glob('*.py'))+list((ROOT/'tests').glob('*.py'))
    for path in paths:
        ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
    env=Environment()
    templates=list((ROOT/'templates').glob('*.html'))
    assert templates
    for path in templates:
        env.parse(path.read_text(encoding='utf-8-sig'))
    print(f'Python: {len(paths)}, HTML/Jinja: {len(templates)}')


def test_api_paths_match_openapi():
    # Проверяем покрытие путей/HTTP-методов без дополнительной зависимости YAML.
    # Имена переменных Flask и OpenAPI могут различаться, нормализуем их.
    source=ast.parse((ROOT/'app.py').read_text(encoding='utf-8'))
    normalize=lambda path: re.sub(r'<[^>]+>|\{[^}]+\}', '{}', path)
    actual=set()
    for function in ast.walk(source):
        if not isinstance(function,ast.FunctionDef): continue
        for d in function.decorator_list:
            if not isinstance(d,ast.Call) or not isinstance(d.func,ast.Attribute) or getattr(d.func.value,'id',None)!='app' or not d.args: continue
            arg=d.args[0]
            if not isinstance(arg,ast.Constant) or not isinstance(arg.value,str) or not arg.value.startswith('/api/v1/'): continue
            if arg.value=='/api/v1/openapi.yaml': continue
            actual.add((normalize(arg.value.removeprefix('/api/v1')),d.func.attr))
    expected=set(); path=None
    for line in (ROOT/'openapi.yaml').read_text(encoding='utf-8').splitlines():
        match=re.fullmatch(r'  (/[^:]+):',line)
        if match: path=match.group(1)
        method=re.fullmatch(r'    (get|post|put|delete|patch):',line)
        if method and path: expected.add((normalize(path),method.group(1)))
    assert actual and actual==expected
    print(f'Совпадение маршрутов/HTTP-методов: {len(actual)}')


def test_csv_parser_10000_valid_rows():
    text='name,muscle_group,technique,equipment,difficulty\n'+''.join(f'Проверка-{i},Ноги,Контроль,,easy\n' for i in range(10000))
    start=perf_counter(); rows,errors=parse_csv(text.encode('utf-8'),'exercises'); elapsed=perf_counter()-start
    assert len(rows)==10000 and not errors
    assert rows[-1][1]['name']=='Проверка-9999'
    print(f'Валидация 10000 строк без записи в БД: {elapsed:.4f} с')


def test_csv_invalid_rows_report_line_numbers():
    text='name,muscle_group,technique,equipment,difficulty\nA,Ноги,Контроль,,invalid\nB,Ноги,Контроль,,easy\nC,Ноги,Контроль,,invalid\n'
    rows,errors=parse_csv(text.encode('utf-8'),'exercises')
    assert [number for number,_ in errors]==[2,4]
    assert len(rows)==1 and rows[0][0]==3
