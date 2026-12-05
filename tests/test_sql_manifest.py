"""Проверяет состав SQL v5 без исполнения в PostgreSQL."""
from collections import defaultdict
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
MIGRATION=(ROOT/'db/06_add_five_courses.sql').read_text('utf-8')
NEW_FREE={'FREE-ENERGY','FREE-CORE','FREE-LEGS'}
NEW_PREMIUM={'GYM-BACK','GYM-PROGRESS'}


def test_exact_course_labels_and_migration_schema():
    catalog=MIGRATION.split('WITH catalog(',1)[1].split('INSERT INTO courses',1)[0]
    assert len(re.findall(r"\('FREE-(?:ENERGY|CORE|LEGS)'",catalog))==3
    assert len(re.findall(r"\('GYM-(?:BACK|PROGRESS)'",catalog))==2
    for code in NEW_FREE: assert re.search(r"\('"+code+r"'.+?'free',",catalog,re.S)
    for code in NEW_PREMIUM: assert re.search(r"\('"+code+r"'.+?'premium',",catalog,re.S)
    assert 'ALTER TABLE courses ADD COLUMN IF NOT EXISTS description' in MIGRATION
    assert 'ALTER TABLE courses ADD COLUMN IF NOT EXISTS cover_image' in MIGRATION
    assert 'ON CONFLICT(course_code) DO NOTHING' in MIGRATION
    assert 'TRUNCATE ' not in MIGRATION.upper()
    assert 'DROP TABLE' not in MIGRATION.upper()
    assert 'DELETE FROM users' not in MIGRATION


def test_fifteen_days_and_exercise_links_are_unique():
    daychunk=MIGRATION.split('WITH days(',1)[1].split('INSERT INTO workouts',1)[0]
    dayrows=re.findall(r"\('([A-Z-]+)',(\d+),'([^']+)'\)",daychunk)
    assert len(dayrows)==15
    codes=NEW_FREE|NEW_PREMIUM
    for code in codes: assert {int(day) for c,day,_ in dayrows if c==code} == {1,2,3}
    planchunk=MIGRATION.split('WITH plan(',1)[1].split('INSERT INTO workout_exercises',1)[0]
    rows=re.findall(r"\('([A-Z-]+)',(\d+),'([^']+)',(\d+),(\d+),(\d+),(\d+)\)",planchunk)
    assert len(rows)>=45
    names=set()
    seen=set()
    grouped=defaultdict(list)
    for code,day,exercise,sets,reps,rest,position in rows:
        assert code in codes and (code,day,exercise) not in seen
        seen.add((code,day,exercise))
        names.add(exercise)
        grouped[(code,int(day))].append(int(position))
        assert int(sets)>0 and int(reps)>0 and int(rest)>=0
    for code in codes:
        for day in (1,2,3):
            positions=sorted(grouped[(code,day)])
            assert len(positions)>=3 and positions==list(range(1,len(positions)+1))
    assert names == {'Приседания','Отжимания','Планка','Выпады назад','Птица-собака',
                     'Тяга верхнего блока','Тяга блока к поясу','Тяга гантели','Румынская тяга'}
