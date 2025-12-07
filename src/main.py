#!/usr/bin/env python3
from math import ceil
from os import path, remove
from subprocess import run
from sys import argv, exit, stderr

from validators import url

try:
    import torch
    import whisper
    from whisper.utils import get_writer

except ImportError as e:
    print(
        f"❌ Ошибка: Не найдены необходимые библиотеки (torch/whisper). Установите их. {e}"
    )
    exit(1)

try:
    from translate_vtt_lib import translate_vtt_file
except ImportError:
    print(
        "❌ Ошибка: Не найден translate_vtt_lib.py. Убедитесь, что он находится в той же директории."
    )
    exit(1)

FINAL_OUTPUT_MKV = "final_lesson_with_subs.mkv"
WHISPER_MODEL = "small"
AUDIO_SEGMENT_DURATION = 300
MANIFEST_TXT = "manifest.txt"
DECODED_MANIFEST_FILENAME = "decoded_manifest.mpd"
OUTPUT_FILENAME_TEMPLATE = "lesson_%(title)s.%(ext)s"


def main():
    if len(argv) != 3:
        print("Usage: python main.py <MANIFEST_URL_WITH_TOKEN> <PAGE_URL>")
        exit(1)

    manifest_url = argv[1]
    page_url = argv[2]

    is_valid_manifest = url(manifest_url)
    is_valid_page = url(page_url)

    if not is_valid_manifest or not is_valid_page:
        print("Invalid URL")
        exit(1)

    print("\n--- 2.1. Получение manifest.txt ---")
    run(f'curl -o {MANIFEST_TXT} "{manifest_url}"', shell=True, check=True)

    print("\n--- 2.2. Декодирование манифеста ---")
    run(
        f"jq -r '.playlist' {MANIFEST_TXT} | base64 -d > {DECODED_MANIFEST_FILENAME}",
        shell=True,
        check=True,
    )

    print("\n--- 3. Скачивание видео ---")
    decoded_path = path.abspath("decoded_manifest.mpd")

    cmd = (
        f"yt-dlp --cookies-from-browser firefox "
        f'--extractor-args "generic:impersonate=chrome" '
        f'--extractor-args "generic:url_type=dash" '
        f"--enable-file-urls "
        f"--downloader ffmpeg "
        f'-o "{OUTPUT_FILENAME_TEMPLATE}" '
        f'--referer "{page_url}" '
        f'"file://{decoded_path}"'
    )

    run(cmd, shell=True, check=True)

    exported_filename = OUTPUT_FILENAME_TEMPLATE.replace(
        "%(title)s", "decoded_manifest"
    ).replace("%(ext)s", "mp4")
    print(f"Видео сохранено как: {exported_filename}")

    print("\n--- 4. Получение длительности ---")
    duration = run(
        f"ffprobe -i '{exported_filename}' -show_entries format=duration -v error -of csv=p=0",
        shell=True,
        capture_output=True,
        text=True,
    )

    print("ffprobe stdout:", duration.stdout)
    print("ffprobe stderr:", duration.stderr)

    try:
        duration_seconds = float(duration.stdout.strip())
    except ValueError:
        print(f"❌ Ошибка: FFprobe вернул неверную длительность: {duration}")
        exit(1)

    total_segments = ceil(duration_seconds / AUDIO_SEGMENT_DURATION)
    start_time = 0
    audio_segment_list = []
    video_segment_list = []

    for i in range(total_segments):
        if i == total_segments - 1:
            segment_duration = duration_seconds - start_time
        else:
            segment_duration = AUDIO_SEGMENT_DURATION

        ss_minutes = (start_time % 3600) // 60
        ss_seconds = start_time % 60
        start_time_str = f"00:{int(ss_minutes):02d}:{int(ss_seconds):02d}"

        video_segment_name = f"part_{i:03d}.mp4"
        audio_segment_name = f"part_{i:03d}.mp3"

        video_segment_list.append(video_segment_name)
        audio_segment_list.append(audio_segment_name)

        run(
            f"ffmpeg -i '{exported_filename}' -ss {start_time_str} -t {segment_duration} -c copy {video_segment_name}",
            shell=True,
            check=True,
        )

        run(
            f"ffmpeg -i {video_segment_name} -vn -q:a 0 {audio_segment_name}",
            shell=True,
            check=True,
        )

        start_time += segment_duration

    print("\n--- 6. Склейка аудио для Whisper ---")
    full_audio_file = "full_audio_for_whisper.mp3"

    with open("audio_playlist.txt", "w") as f:
        for audio_file in audio_segment_list:
            f.write(f"file '{audio_file}'\n")

    run(
        f"ffmpeg -f concat -safe 0 -i audio_playlist.txt -c copy {full_audio_file}",
        shell=True,
        check=True,
    )

    try:
        print("\n--- 7. Транскрипция: Whisper ---")
        device = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"Используется устройство: {device}. Модель: {WHISPER_MODEL}")

        model = whisper.load_model(WHISPER_MODEL, device=device)
        output_vtt_en = "full_audio_en.vtt"

        print(f"Используется устройство: {device}")
        print(f"Начало транскрипции файла: {full_audio_file}")

        result = model.transcribe(
            full_audio_file,
            language="en",
            fp16=False,
        )

        output_vtt_en = "full_audio_en.vtt"

        vtt_writer_func = get_writer("vtt", ".")

        try:
            vtt_writer_func(
                result, output_vtt_en, {"max_line_width": 50, "max_line_count": 2}
            )
        except Exception as e:
            print(f"Ошибка при сохранении VTT-файла: {e}")
            exit(1)

        print(f"Транскрипция успешно завершена. Файл сохранен как: {output_vtt_en}")

    except Exception as e:
        print(f"❌ Ошибка при выполнении Whisper: {e}")
        exit(1)

    output_vtt_ru = "full_audio_ru.vtt"
    try:
        translate_vtt_file(
            input_file=output_vtt_en, output_file=output_vtt_ru, target_lang="ru"
        )
    except Exception as e:
        print(f"Ошибка при переводе VTT-файла: {e}")
        exit(1)

    print("\n--- 9. Финальная Склейка Видео и Муксирование в MKV ---")
    final_merged_video_name = "temp_merged_video.mkv"
    output_srt_ru = "full_audio_ru.srt"

    with open("video_playlist.txt", "w") as f:
        for video_file in video_segment_list:
            f.write(f"file '{video_file}'\n")

    run(
        f"ffmpeg -y -f concat -safe 0 -i video_playlist.txt -c copy {final_merged_video_name}",
        shell=True,
        check=True,
    )

    run(
        f"ffmpeg -y -i {output_vtt_ru} {output_srt_ru}",
        shell=True,
        check=True,
    )

    run(
        f'ffmpeg -y -i "{final_merged_video_name}" -i "{output_srt_ru}" \
        -map 0:v -map 0:a -map 1:s \
        -c copy -c:s srt \
        -metadata:s:s:0 language=rus \
        "{FINAL_OUTPUT_MKV}"',
        shell=True,
        check=True,
    )

    print("\n--- 10. Очистка временных файлов ---")

    files_to_remove = [
        MANIFEST_TXT,
        DECODED_MANIFEST_FILENAME,
        exported_filename,
        full_audio_file,
        "audio_playlist.txt",
        "video_playlist.txt",
        final_merged_video_name,
        output_vtt_en,
        output_vtt_ru,
        output_srt_ru,
    ]

    files_to_remove.extend(video_segment_list)
    files_to_remove.extend(audio_segment_list)

    for f in files_to_remove:
        try:
            remove(f)
        except OSError as e:
            print(f"Не удалось удалить файл {f}: {e.strerror}", file=stderr)

    print("Очистка завершена.")
    print(f"\n✅ ВСЕ ЗАДАЧИ ВЫПОЛНЕНЫ! Финальный файл с субтитрами: {FINAL_OUTPUT_MKV}")


if __name__ == "__main__":
    main()
