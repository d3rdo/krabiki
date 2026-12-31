# THIRD_PARTY_NOTICES

Атрибуция сторонних источников, использованных при подготовке русских ответов
`krabiki`. Примеры предложений, аудио, изображения и HTML в датасет не
включаются.

## 1. «Колобок 400k» v1.0.1 (Rich, Yomitan)

- Авторы: Stephen Kraus; Yuri Katkov (русская редакция).
- Лицензия: **CC BY-SA 4.0** (<https://creativecommons.org/licenses/by-sa/4.0/>).
- Источник: <https://github.com/ganqqwerty/jp-ru-kolobok-dictionary/releases/tag/v1.0.1>
- Файл: `jp-ru-kolobok-400k-v1.0.1-yomitan.zip`;
  SHA-256 `f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7`;
  revision `2026.08.21.0-jp-ru-kolobok-400k-v1.0.1-tags-ru-v1`.
- Изменения: извлечены senses/POS/пометки; значения отобраны, адаптированы и
  переформулированы для учебных meaning-карточек; примеры, аудио, изображения
  и HTML в датасет не включаются.

## 2. Jitendex

- Автор: Stephen Kraus (2023–2026).
- Лицензия: **CC BY-SA 4.0** — <https://creativecommons.org/licenses/by-sa/4.0/>.
- Сайт: <https://jitendex.org/> · <https://jitendex.org/pages/legal.html>.
- Дословная атрибуция из `index.json` «Колобка»:
  «© CC BY-SA 4.0 Stephen Kraus 2023-2026. You are free to use, modify, and
  redistribute Jitendex files under the terms of the Creative Commons
  Attribution-ShareAlike License (V4.0). Jitendex includes material from several
  copyrighted sources in compliance with the terms and conditions of those
  projects.»

## 3. EDRDG — JMdict

- Electronic Dictionary Research and Development Group (EDRDG).
- Лицензия: EDRDG general dictionary licence (CC BY-SA 4.0 для обозначенных
  компонентов) — <https://www.edrdg.org/edrdg/newlic.html>.
- Источник: <https://www.edrdg.org/pub/Nihongo/JMdict_e.gz>
- Версия: `created 2026-12-30`;
  SHA-256 `2c0cb0f0deaae6dd70afb8d16f78ed105350ca6604f90ec35831e760372b1198`.
- Использование: сопоставление английских значений (JMdict) с выбранными
  смыслами русскояпонских словарных статей для отбора подходящих sense.

## 4. EDRDG — KANJIDIC2

- Electronic Dictionary Research and Development Group (EDRDG).
- Лицензия: EDRDG general dictionary licence (CC BY-SA 4.0 для обозначенных
  компонентов) — <https://www.edrdg.org/edrdg/newlic.html>.
- Источник: <https://www.edrdg.org/kanjidic/kanjidic2.xml.gz>
- Версия: `file_version 4`, `database_version 2026-364`;
  SHA-256 `5a9e462c2f4ea3509ce43571b26b1a24a3afb364e91191a5ba86d8c38a290e47`.
- Использование: буквальный перевод учебного значения кандзи WaniKani + топ
  2–3 значения KANJIDIC2, переведённые на русский (дедупликация, 1–4 ответа;
  `々` — без KANJIDIC2, только буквальный перевод).

## 5. Tatoeba

- Примеры предложений (японский и английский) в составе Jitendex/«Колобка»:
  атрибуция из `index.json`: «Example sentences (Japanese and English) are
  provided by Tatoeba (https://tatoeba.org/). This data is licensed CC BY 2.0
  FR.»
- Примеры предложений в наш датасет и производные не включаются; атрибуция
  сохранена в соответствии с требованиями исходного индекса.

## 6. Warodai

- **Не используется** для публикуемых данных/определений: лицензия
  CC BY-NC-ND 3.0 (<https://www.warodai.ru/about/>) несовместима с публичным
  CC BY-SA набором. Допустима только локальная справочная сверка без
  копирования защищённых определений. В `manifest.json` Warodai не включён.

## 7. WaniKani / Tofugu

- Контент WaniKani не лицензируется и не включается: используются только
  числовые `subject_id` и собственные русские ответы. Проект соблюдает API
  Terms и Branding Rules: personal API tokens only, rate limit 48 RPM,
  проверка `subscription.active` и `max_level_granted`, пропуск hidden
  subjects, некоммерческий характер, статус «unofficial / not affiliated».

## 8. Шрифт Nosutaru Dot (M+) — локальный GUI

- `src/krabiki/static/Nosutaru.woff2` (из `Nosutaru-dotMPlusH-10-Regular.ttf`,
  <https://logotype.jp/nosutaru-dot.html>, на основе JF Dot M+ / M+ fonts).
- Лицензия шрифта (из name-таблицы): «These fonts are free software. Unlimited
  permission is granted to use, copy, and distribute them, with or without
  modification, either commercially or noncommercially. THESE FONTS ARE
  PROVIDED "AS IS" WITHOUT WARRANTY.»
  <http://mplus-fonts.osdn.jp/mplus-bitmap-fonts/#license>; текст —
  `src/krabiki/static/Nosutaru-LICENSE.txt`. Шрифт отдаётся только локальным
  GUI-сервером с loopback (внешних запросов нет).

## 9. Шрифт Epilepsy Sans — локальный GUI (латиница + кириллица)

- `src/krabiki/static/EpilepsySans.woff2`, `EpilepsySansBold.woff2`
  (Kreative Korporation, 2011; <https://www.fontspace.com/epilepsy-sans-font-f15248>).
- Freeware: бесплатно для личного и коммерческого использования (по листингу
  FontSpace); текст — `src/krabiki/static/EpilepsySans-LICENSE.txt`. В GUI
  используется для латиницы и кириллицы; японские глифы — Nosutaru Dot (M+).

## 10. Yarxi / Jardic — только QA (в датасет не входит)

- Словарь Yarxi (`Yarxi.jdd`, <https://www.jardic.ru/dictionaries/Yarxi.jdd>,
  © В. Смоленский) использовался **только как локальный QA-справочник**
  («второе мнение») при пост-QA перевода кандзи (30.12.2026): сравнение наших
  русских ответов с глоссами Яркси помогло найти омонимические ошибки перевода
  английских глоссов; 63 исправления внесены в датасет v1.1.0 (см.
  `CHANGELOG.md`).
- Лицензия Яркси несовместима с CC BY-SA 4.0; сам словарь и его глоссы в
  репозиторий и датасет **не входят**; в `manifest.json` Яркси не указан как
  источник (источники — Колобок/Jitendex/JMdict/KANJIDIC2).
- Скрипты сверки — `tools/yarxi_qa/` (работают с локальной копией словаря вне
  git, `raw/jardic/`).
