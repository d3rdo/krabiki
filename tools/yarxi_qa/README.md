# Yarxi QA (kanji) — инструменты второго мнения

Локальные скрипты, которыми выполнялся пост-QA кандзи с Яркси (30.12.2026):
сравнение наших ответов с русским глоссом Яркси (`\n`) и поиск омонимических
ошибок перевода. **Яркси — только QA-справочник**: лицензия © В. Смоленский
(не CC BY-SA), в публичный датасет его глоссы не входят; приоритет источников —
WaniKani (учебное значение) + KANJIDIC2.

Отчёт: `docs/yarxi-qa-kanji.md`.

## Данные (локально, вне git: `raw/jardic/`)

```bash
# 1. Скачать Yarxi.jdd с jardic.ru (список словарей: https://www.jardic.ru/update/dictionary_list.txt)
curl -L -o raw/jardic/Yarxi.jdd https://www.jardic.ru/dictionaries/Yarxi.jdd
# SHA-256: bc7d37341378051529711364ce9975a2a8235341ce6735d77c7eff2d7b45bd52

# 2. Извлечь статьи (формат DMS 0x0404; ридер написан по открытым исходникам Jardic Pro)
python3 tools/yarxi_qa/extract_jdd.py raw/jardic/Yarxi.jdd raw/jardic/yarxi_articles.jsonl
```

## Сравнение с датасетом

```bash
# строки сравнения: subject_id, кандзи, WK-значения, наши ответы, глосс Яркси, тип совпадения
python3 tools/yarxi_qa/kanji_compare.py \
  --snapshot snapshots/2026-12-30/subjects.normalized.jsonl \
  --dataset dataset.json \
  --yarxi raw/jardic/yarxi_articles.jsonl \
  --out raw/jardic/kanji_match_rows.jsonl
```

Типы совпадения: `exact` → `token` → `stem` → `prefix` → `none` (лексическое
сравнение после нормализации, Snowball-стемминга и префиксной эвристики; если
`python-snowballstemmer` не установлен, используется упрощённая замена).

## Разбор кандидатов

```bash
# подробный разбор конкретных кандзи: WK / KANJIDIC2 / наши ответы / Яркси + обратная карта переводов
python3 tools/yarxi_qa/inspect_candidates.py 泉 鉛 党 爪

# семантические варианты KANJIDIC2 и покрытие (сколько кандзи имеют отдельный KD2-вариант)
python3 tools/yarxi_qa/semantic_variant.py
```

## Что дальше

Правки, найденные при QA, вносятся как overrides в `data/overrides.jsonl`
(в v1.1.0 внесено 63 правки, `reason_code=wrong_meaning`, `author=maintainer`,
пометка `Yarxi-QA: ...`), затем `tools/build_dataset.py --dataset-version ...`.
Полная таблица правок с английскими глоссами — локально:
`raw/jardic/kanji_qa_corrections.md` (в git не входит).
