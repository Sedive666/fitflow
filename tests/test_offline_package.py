"""Статические проверки не требуют PostgreSQL или доступа в интернет."""
from pathlib import Path
import ast
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parents[1]

def test_python_sources_compile():
    for p in (ROOT / 'app.py',ROOT / 'database.py'):
        ast.parse(p.read_text(encoding='utf-8'),filename=str(p))


def test_all_templates_parse():
    from app import create_app
    application = create_app({'TESTING': True})
    for name in application.jinja_env.list_templates():
        application.jinja_env.get_template(name)


def test_five_course_covers_exist():
    from app import COURSE_ART
    for code in ('FREE-ENERGY','FREE-CORE','FREE-LEGS','GYM-BACK','GYM-PROGRESS'):
        path = ROOT/'static/images'/COURSE_ART[code]
        assert path.is_file() and path.stat().st_size>10000


def test_two_local_videos_have_valid_duration():
    for name in ('lat-pull-down.mp4','seated-cable-row.mp4'):
        path=ROOT/'media/exercises'/name
        assert path.is_file() and path.stat().st_size > 200000
        reader = imageio_ffmpeg.read_frames(str(path))
        try:
            metadata = next(reader)
            assert metadata['duration'] > 2
            assert next(reader)
        finally:
            reader.close()


def test_new_video_map_is_exercise_specific():
    from app import EXERCISE_VIDEOS
    assert EXERCISE_VIDEOS['Приседания']==('youtube','7FL4_VuwNyI',65)
    assert EXERCISE_VIDEOS['Отжимания']==('youtube','7FL4_VuwNyI',539)
    assert EXERCISE_VIDEOS['Планка']==('youtube','7FL4_VuwNyI',727)
    assert EXERCISE_VIDEOS['Тяга верхнего блока']==('local','lat-pull-down.mp4')
    assert EXERCISE_VIDEOS['Тяга блока к поясу']==('local','seated-cable-row.mp4')
