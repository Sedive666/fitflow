"""Фиксированные CSV-шаблоны и построчная проверка без записи в базу."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

HEADERS = {
    'exercises': ('name','muscle_group','technique','equipment','difficulty'),
    'statements': ('statement_date','amount','purpose'),
    'statistics': ('user_id','workout_id','completed_at'),
}
ROLES = {'exercises':'trainer','statements':'analyst','statistics':'analyst'}
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000


def money(value, allow_negative=False):
    try:
        value=Decimal(value)
    except InvalidOperation:
        raise ValueError('Некорректная сумма.') from None
    if not value.is_finite() or value.as_tuple().exponent < -2 or value.adjusted()>7 or value.copy_abs()>Decimal('99999999.99'):
        raise ValueError('Сумма должна иметь не более двух знаков после точки.')
    if value < 0 and not allow_negative:
        raise ValueError('Сумма не может быть отрицательной.')
    return value


def parse_csv(content,kind):
    if kind not in HEADERS:
        raise ValueError('Неизвестный вид импорта.')
    if len(content)>MAX_BYTES:
        raise ValueError('Размер CSV не должен превышать 5 МБ.')
    try:
        text=content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('Сохрани CSV в кодировке UTF-8.') from None
    rows=[]; errors=[]; seen_exercises=set(); seen_statistics=set()
    try:
        reader=csv.DictReader(io.StringIO(text,newline=''),strict=True)
        if tuple(reader.fieldnames or ()) != HEADERS[kind]:
            raise ValueError('Заголовок не соответствует шаблону: '+','.join(HEADERS[kind]))
        for line in reader:
            number=reader.line_num
            if len(rows)+len(errors)>=MAX_ROWS:
                raise ValueError('Допустимо не более 20 000 строк.')
            if None in line or any(v is None for v in line.values()):
                errors.append((number,'Неверное число колонок.')); continue
            values={k:v.strip() for k,v in line.items()}
            try:
                if kind=='exercises':
                    if (not values['name'] or len(values['name'])>100 or not values['muscle_group'] or
                        len(values['muscle_group'])>50 or len(values['equipment'])>100 or
                        not values['technique'] or len(values['technique'])>3000 or values['difficulty'] not in ('easy','medium','hard')):
                        raise ValueError('Проверь поля и сложность: easy, medium или hard.')
                    normalized=values['name'].lower()
                    if normalized in seen_exercises: raise ValueError('Название упражнения повторяется в файле.')
                    seen_exercises.add(normalized)
                elif kind=='statistics':
                    for field in ('user_id','workout_id'):
                        raw=values[field]
                        if not raw.isascii() or not raw.isdigit() or len(raw)>9 or int(raw)<1: raise ValueError('ID должны быть положительными целыми числами.')
                        values[field]=int(raw)
                    pair=(values['user_id'],values['workout_id'])
                    if pair in seen_statistics: raise ValueError('Пользователь и тренировка повторяются в файле.')
                    seen_statistics.add(pair)
                    completed=datetime.fromisoformat(values['completed_at'])
                    if completed.tzinfo is not None or completed.year<1970 or completed>datetime.now():
                        raise ValueError('Укажи прошедшую дату и время без часового пояса.')
                    values['completed_at']=completed
                else:
                    values['statement_date']=date.fromisoformat(values['statement_date'])
                    values['amount']=money(values['amount'],allow_negative=True)
                    if not values['amount'] or len(values['purpose'])>255:
                        raise ValueError('Сумма не может быть нулевой; назначение — до 255 символов.')
                rows.append((number,values))
            except ValueError as error:
                errors.append((number,str(error) or 'Некорректная строка.'))
    except csv.Error as error:
        raise ValueError('Ошибка CSV: '+str(error)) from None
    if not rows and not errors:
        raise ValueError('В файле нет строк.')
    return rows,errors
