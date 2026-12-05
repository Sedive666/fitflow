"""Проверка вложений тренировок перед сохранением вне статической папки."""
import math
import re
import subprocess
import uuid
import warnings
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent / 'media' / 'workout_uploads'
Image.MAX_IMAGE_PIXELS = 20_000_000


def store_photo(upload):
    ROOT.mkdir(parents=True, exist_ok=True)
    path = ROOT / (uuid.uuid4().hex + '.png')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(upload.stream) as image:
                if image.format not in ('PNG', 'JPEG', 'WEBP'):
                    raise ValueError('Поддерживаются фотографии JPEG, PNG и WebP.')
                image.load()
                image.convert('RGB').save(path, format='PNG')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        path.unlink(missing_ok=True)
        raise ValueError('Не удалось проверить изображение.') from error
    return path.name


def store_video(upload):
    ROOT.mkdir(parents=True, exist_ok=True)
    path = ROOT / (uuid.uuid4().hex + '.mp4')
    try:
        upload.save(path)
        with path.open('rb') as stream:
            header = stream.read(16)
        if len(header) < 12 or header[4:8] != b'ftyp':
            raise ValueError('Поддерживаются только файлы MP4.')
        result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner',
            '-protocol_whitelist', 'file,pipe', '-i', str(path), '-map', '0:v:0',
            '-frames:v', '1', '-f', 'null', '-'], capture_output=True, timeout=25)
        text = result.stderr.decode('utf-8', errors='replace')
        duration = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', text)
        if result.returncode != 0 or not duration:
            raise ValueError('Не удалось проверить видео MP4.')
        seconds = math.ceil(int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3]))
        if not 0 < seconds < 2147483648:
            raise ValueError('Не удалось определить длительность видео.')
        return path.name, seconds
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        path.unlink(missing_ok=True)
        if isinstance(error, ValueError):
            raise
        raise ValueError('Не удалось проверить видео MP4.') from error
