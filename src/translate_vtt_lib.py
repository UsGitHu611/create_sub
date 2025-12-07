from deep_translator import GoogleTranslator
from webvtt import Caption, WebVTT


def translate_vtt_file(input_file, output_file, target_lang="ru"):
    try:
        vtt = WebVTT().read(input_file)
    except Exception as e:
        print(f"❌ Ошибка чтения VTT: {e}")
        return

    print("\n--- 8. Перевод: DeepTranslator ---")
    translator = GoogleTranslator(source="auto", target=target_lang)
    new_vtt = WebVTT()

    total_captions = len(vtt.captions)
    print(f"Начало перевода {total_captions} субтитров...")

    for i, caption in enumerate(vtt.captions):
        print(f"Перевод субтитра {i + 1}/{total_captions}", end="\r", flush=True)

        translated_text = translator.translate(caption.text)

        new_caption = Caption(caption.start, caption.end, translated_text)
        new_vtt.captions.append(new_caption)

    print("Перевод субтитров завершен.                 ")

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            new_vtt.write(f)
        print(f"✅ Успех! Переведенный файл сохранен как: {output_file}")
    except Exception as e:
        print(f"❌ Ошибка сохранения VTT-файла: {e}")
        raise
