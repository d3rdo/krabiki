# CHANGELOG

## 1.1.0 — релиз (31.12.2026)

- **Репозиторий опубликован:** <https://github.com/d3rdo/krabiki> (public), GitHub
  Release **v1.1.0** — `krabiki-1.1.0.zip`, `dataset.json`, `manifest.json`,
  `SHA256SUMS`; README готов.
- **Импорт на втором компьютере/аккаунте завершён успешно** (0 ошибок).
- Все изменения — в разделах Unreleased ниже.

## Unreleased — правки мини-игры «крабик-бегунок» (31.12.2026)

- Игра вынесена из `<section>` в самый низ страницы (после `</main>`, во всю ширину
  окна, на пустом фоне): без заголовка и описания; счёт/рекорд — сверху справа
  поверх поля.
- Бродячие крабики не заходят на полосу игры, пока она видна.
- Прыжок зависит от удержания: тап — короткий, удержание — высокий и длинный;
  зажатый пробел не делает автопрыжок при приземлении (keydown repeat игнорируется).
- Препятствия: 7 разных пиксельных камней/кораллов (ширина 20–44, высота 12–28 px),
  все перепрыгиваются; спрайты, земля и текст — со свечением; земля движется
  медленнее (×0.22).
- В тексте «игра окончена» убран разделитель «·».
- Тесты: 284 passed (dev).

## Unreleased — мини-игра «крабик-бегунок» (31.12.2026)

- В самом низу GUI (после футера, по ширине колонки контента) — мини-игра в духе
  офлайн-динозавра: крабик бежит, **пробел / ↑ / клик** — прыжок, камни едут
  навстречу, счёт +1 за каждый перепрыгнутый камень, скорость растёт, рекорд
  живёт до перезагрузки. Canvas; цвета берутся из CSS-переменных темы;
  анимация уважает «стоп» и скрытую вкладку; без внешних ресурсов и localStorage.
- README: упоминание игры в разделе «веб-интерфейс».
- Тесты: 284 passed (dev).

## Unreleased — строка состояния dry-run в GUI (31.12.2026)

- `build_import_plan`, `fetch_all_study_materials`, `fetch_subjects_meta` принимают
  `progress`: текст на каждый этап/страницу (аккаунт, study materials N из M,
  subjects, «строю план»).
- GUI: `GET /api/dry-run-status` (`GuiState.dry_run_status()`) — `{"active", "text"}`;
  `dry_run()` обновляет текст по мере чтения.
- Страница: во время dry-run `#dryOut` опрашивает статус каждые 0.6 с и показывает
  живую строку; после завершения/ошибки опрос останавливается.
- Тесты: 282 passed (dev).

## Unreleased — правки GUI после запуска на втором компьютере (31.12.2026)

- **Текст про токен:** `profile picture → settings → api tokens → generate new token`,
  права `study_materials:create, study_materials:update` выделены цветом и свечением
  (`.hl`), добавлено «разрешение на чтение получают все выпущенные токены по
  умолчанию». README синхронизирован.
- **Кнопка импорта:** после dry-run состояние обновляется сразу (клик по
  «импортировать» больше не даёт ложную ошибку «сначала пробный прогон»); пока
  импорт/откат выполняется, кнопка неактивна и подписана «выполняется…», а не
  «продолжить прерванный импорт».
- **Диагностика:** `last run` для активного выполнения с pending теперь `[ ok ]`
  (pending — норма, пока процесс идёт; учитывается только у остановленного run).
- **Откат:** прогресс использует план `planned_items` (стабильный total, а не
  растущий 14/15 → 15/16), `skipped` входит в `done`/счётчики, ETA считается с
  учётом GET перед каждым PUT (2 запроса на элемент) — ETA теперь есть.
- **`abort_reason` при pending-обрыве** (таймаут/5xx/429/409): понятный текст
  («… safe to resume») вместо голого «pending».
- **Тесты:** 280 passed (dev).

## Unreleased — фиксы после запуска на втором компьютере (31.12.2026)

- **Бегущая строка:** если локальных снимков аккаунта нет (свежая установка),
  теперь показывается встроенный набор японских слов с чтениями
  (`TICKER_JP_FALLBACK`, 48 пар) вместе с русскими ответами. Раньше при
  отсутствии снимка оставались только русские слова.
- **`krabiki.sh`:** сам выставляет `chmod +x` на `krabiki.sh`/`krabiki.command`
  и снимает macOS quarantine с обоих файлов — после `bash krabiki.sh` двойной
  клик по `krabiki.command` работает, даже если архив распаковался без прав
  на запуск.
- **README:** подсказка про `bash krabiki.sh` / `chmod +x`, если `krabiki.command`
  не открывается.
- **Тесты:** 277 passed в dev (+1 на fallback бегущей строки).

## Unreleased — README и публикация (31.12.2026)

- Новый пользовательский README: датасет и методика, импортёр и гарантии, GUI,
  лаунчеры без Python, приватность и безопасность, лицензии и благодарности,
  ограничения, разработка. Логотип — `docs/art/krabiki-logo-transparent-eyes.png`
  (прозрачный фон и прозрачные глаза) и `docs/art/krabiki-wordmark.png`
  (надпись krabiki шрифтом Epilepsy Sans, прозрачный фон) вместо H1-заголовка —
  GitHub больше не рисует линию под названием.
- `pyproject.toml`: зависимость закреплена `httpx>=0.27,<1` (как в GUI и лаунчерах).
- `tests/test_release_checks.py`: проверки README обновлены под новый текст.
- Публичный срез теперь включает `README.md` и две картинки для него.

## Unreleased — лаунчеры без Python + атрибуция Yarxi/Jardic (31.12.2026)

- **Лаунчеры без Python:** `krabiki.command` (macOS, двойной клик), `krabiki.sh`
  (macOS/Linux), `krabiki.bat` + `krabiki.ps1` (Windows). Ищут Python ≥ 3.12
  (сначала переносной из прошлого запуска, потом PATH и стандартные места); если
  нет — предлагают скачать portable CPython 3.12.16 (python-build-standalone
  20261215, закреплённые URL + sha256 для macOS arm64/x86_64, Linux
  x86_64/aarch64, Windows x86_64/arm64), распаковывают в
  `~/.config/wanikani-ru/python` (Windows: `%LOCALAPPDATA%\krabiki\python`) без
  прав администратора, проверяют sha256, пишут `python.installed_by_krabiki=true`
  в ledger (в «самоуничтожении» появляется галочка «python (поставлен krabiki)»),
  ставят `httpx>=0.27,<1` и запускают `krabiki gui`.
- **`src/krabiki/bootstrap.py`** — stdlib-помощник лаунчеров: `record-python`,
  `ensure-httpx` (в ledger попадают только вновь появившиеся распределения;
  для системного python сначала `pip install --user`, потом обычный pip).
- **Самоуничтожение:** `_python_path_guard(..., allow_current=True)` для
  ledger-owned python — переносной Python, из которого запущен сам GUI, можно
  удалить (POSIX); если каталог уже удалён (например, пунктом tokens) — не ошибка.
- **Атрибуция:** в `THIRD_PARTY_NOTICES.md` добавлен раздел 10 — Yarxi/Jardic
  использован только как локальный QA-справочник, словарь и глоссы в датасет и
  репозиторий не входят.
- **Тесты:** `tests/test_launchers.py` (пины/хэши, синтаксис, bootstrap
  ledger/pip, guard; 12 тестов).

## Unreleased — bulk-preflight, самоуничтожение по владению, адаптация GUI (31.12.2026)

- **apply: один bulk-preflight вместо GET на каждый PUT.** `apply_plan` перед
  первой записью одним пагинированным `GET /study_materials` (~19 запросов)
  сверяет live и применяет те же правила (merge сохраняет добавленные
  синонимы, replace/wipe/restore при изменившемся live → `conflict`,
  live == target → `applied` no-op, `--precheck` строгий с
  `data_updated_at`). Затем PUT/POST идут без per-item GET; `resume` —
  по-прежнему per-item GET для pending-хвоста; при сбое preflight — 0 записей,
  run `incomplete`. Время полного replace снова ≈ 2 ч 56 мин при 48 RPM
  (было 4 ч 32 мин), окно 4 ч снова ок.
- **Самоуничтожение удаляет только то, что поставил krabiki.** Учёт владения —
  `~/.config/wanikani-ru/krabiki-installed.json` (0600): `install_deps`
  записывает только вновь появившиеся pip-распределения; `record_python_installed`
  — для будущего установщика Python. В плане 06 пункты `dep:*`/`python`:
  поставленное krabiki — с галочкой, стоявшее до krabiki — снято и неактивно
  («не трогаем»); сервер отказывает в удалении не-owned; предохранители для
  python (не текущий интерпретатор/не дом).
- **GUI адаптирован:** статусы `incomplete`/`interrupted`/`aborted`/
  `completed_with_errors`/`failed` в прогрессе и диагностике не выглядят
  успехом (показываются errors/conflicts/pending, `error_text`/`abort_reason`);
  «продолжить прерванный импорт» (resume) для незавершённого run;
  ошибка невалидного плана видна в GUI; секции 04/06/07 обновлены.
- **Тесты:** 264 passed (+writer bulk-preflight, +22 gui: ledger/статусы/resume).

## Unreleased — второй проход: бэклог логики и privacy + деанон (31.12.2026)

Закрыты оставшиеся пункты бэклога `docs/logic-review-fixes.md` §6 (1–9) и
`docs/privacy.md` (P3-14…P3-17, T6.2).

- **apply: свежий live-check перед каждым PUT** — `merge` больше не теряет
  синонимы, добавленные пользователем после dry-run (target пересчитывается
  от live, если live ⊇ before); `replace`/`wipe`/`restore` при изменившемся
  live → `conflict` (ничего не пишется). `--precheck` остался строгим.
  Цена: +1 GET на запись (полный replace ≈ 4 ч 32 мин при 48 RPM).
- **Валидация плана**: `writer.validate_plan` (`plan_version`, структура
  `items`) до журнала/сети; CLI `apply` → `ERROR`, exit 2. `--precheck` для
  `create` при существующем материале, равном target, → `applied` no-op.
- **CLI**: `dry-run --mode replace|merge --hidden-policy wipe` → `ERROR`, exit 2
  (без traceback); `tools/write_ops.py` тоже ловит `ValueError`; вывод
  `write_ops.py`/`preflight_write.py` редактируется (без account id/Bearer).
- **Датасет**: `load_release` требует `manifest.json` (sha256 сверяется
  всегда); `tools/build_dataset.py` — `--dataset-version`/`--changelog`
  обязательны.
- **Версии**: версия пакета (`__version__`/pyproject/`User-Agent`) и
  `dataset_version` — независимые, описано в README.
- **GUI**: «свой вариант» уровней валидируется как `parse_levels` (1..60), без
  молчаливой подмены; при ошибке — сообщение и disabled dry-run.
- **Расписание Phase 6**: дата в прошлом → exit 2 (+ `--year`); задание
  одноразовое (`--one-shot` снимает LaunchAgent после прогона).
- **Снимки**: `fetch_snapshot` не перезаписывает существующий каталог.
- **Privacy**: `sources.py --download` проверяет sha256 при загрузке (и не
  оставляет файл при несовпадении); CI — `permissions: contents: read`, actions
  запинены по commit SHA.
- **Деанон (T6.2)**: `krabiki contributors` вместо личного имени, пути/второй
  аккаунт вычищены, email в истории git → GitHub noreply, содержимое старых
  коммитов очищено; в футере GUI оставлены только ссылки GitHub/Telegram.
- **Тесты**: 234 passed (26 privacy, 7 schedule, +writer/importer/gui/snapshot/dataset).

## Unreleased — privacy hardening (2026-12-31)

По итогам полного privacy-first ревью (документ — `docs/privacy.md`).
Функциональность импорта не менялась; изменения — в защите локального GUI,
сетевом клиенте, правах файлов и документации.

- **GUI, защита от DNS rebinding:** `Host`/`Origin` проверяются точно
  (`urlparse`: hostname из `{127.0.0.1, localhost, ::1}` и порт == порту
  сервера) вместо префиксного `startswith`; `--host ::1`/`localhost`
  работают (IPv6-сервер, URL из фактического host/port).
- **GUI, заголовки:** `Content-Security-Policy` (`default-src 'none';
  frame-ancestors 'none'; …`), `X-Frame-Options: DENY`,
  `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`;
  `Server` больше не раскрывает версию Python; сессионный токен сравнивается
  через `hmac.compare_digest`.
- **GUI, сеть:** диагностика не ходит в сеть в фоне — `GET /user` только по
  кнопке «проверить» (результат кешируется для чек-листа); таймеры не тикают
  в фоновой вкладке.
- **GUI, приватность и токен:** новый раздел `07 приватность`; напоминание
  отозвать personal API token в WaniKani — в разделах 01, 07 и на финальном
  экране «самоуничтожения» (плюс `reminder` в ответе `POST /api/uninstall`).
- **API-клиент:** `next_url`/абсолютные URL допускаются только на тот же
  origin `https://api.wanikani.com` (scheme+host+port), иначе
  `WaniKaniError`; `follow_redirects=False` — Bearer-токен не уходит на
  чужие хосты.
- **Права файлов:** планы — атомарно `0600`; журнал и lock-файл создаются
  `0600`; снимки — файлы `0600`, каталог `0700`; логи/отчёты GUI и
  `tools/phase6_scheduled_import.py` — `0600`; `save_token` — атомарно
  `0600`, `chmod 700` только для дефолтного `~/.config/wanikani-ru`.
- **Токен:** `api.token_file_permission_warning()`; CLI предупреждает о
  свободных правах файла токена, диагностика GUI показывает это в чек-листе;
  `pip install` из GUI — с пином `httpx>=0.27,<1 --no-input`;
  `snapshot.main` больше не печатает id аккаунта.
- **Документация:** `docs/privacy.md` (модель угроз, карта данных/сети,
  находки и исправления, что осталось, отзыв токена, чек-лист перед
  публикацией), раздел «Приватность» в `README.md`, обновлён `docs/gui.md`,
  T6.7b в `docs/roadmap.md` отмечен выполненным.
- **Тесты:** `tests/test_privacy.py` — 20 тестов (rebinding Host/Origin,
  заголовки, origin pinning, права файлов, предупреждение о правах токена,
  диагностика без сети, раздел приватности/отзыв токена).

## Unreleased — логика импорта: восстановление и изоляция аккаунтов (2026-12-31)

По итогам полного логического ревью (документ — `docs/logic-review-fixes.md`).
Форматы датасета/манифеста/overrides и happy-path импорта не менялись.

- **`resume` доводит прерванный apply до конца (было — ложный успех).**
  `apply_plan` теперь заводит все write-элементы плана как `pending` сразу
  после `create_run`; при любом раннем выходе (422/401/403/429/5xx/verify
  mismatch/Ctrl-C/краш) остаток остаётся в журнале, run получает статус
  `incomplete` / `aborted` / `interrupted` (новый), а `resume_run` дожимает
  и никогда не начатые элементы (GET → applied / запись, если live == before /
  conflict, если live изменился). Раньше `resume` видел только `pending`-
  элемент, рапортовал `completed`/exit 0, а не начатые записи оставались
  нетронутыми (`verify` проверяет только `applied` — у `incomplete`-рана он
  показывал `ok=true`).
- **`resume` для `create`:** если материал уже существует с другими
  синонимами — `conflict` (раньше был бы POST → 422 → abort всего resume).
- **Краш/Ctrl-C:** `apply_plan`/`resume_run` помечают run `interrupted`
  (раньше навсегда `running`); `_attempt_write` трактует `ValueError`
  (в т.ч. `JSONDecodeError` на 2xx без JSON) как unknown outcome →
  reconcile через GET без слепого повтора.
- **Второй аккаунт (T6.3a):** подсказка в `AccountMismatchError` про отдельный
  `--journal`; GUI показывает `status: failed` и текст ошибки воркера
  (раньше ошибка терялась в логе); `docs/phase6-import-runbook.md` §7
  переписан (восстановление), §10 — команды для второго аккаунта с отдельным
  журналом.
- **`--mode wipe --levels`:** `--levels` теперь ограничивает wipe (раньше
  игнорировался — wipe всего аккаунта); `parse_levels` принимает `–`/`—`/`−`.
- **GUI:** чип «41–50» починен (`data-lv="41-50"`, был en dash → `ValueError`);
  «откатить»/«проверить» не берут rollback-run как цель; `last run` в
  диагностике ok только для `completed` (или активного без ошибок);
  авто-`verify` не запускается для `aborted`/`incomplete`; после `completed`
  план очищается; «импортировать» для того же плана с незавершённым run
  запускает `resume`; ошибки подпроцесса видны в `runOut`.
- **Самоуничтожение:** `REPO_ROOT`/чекбоксы `repo`/`snapshots`/`raw`/
  `sources`/`venv` только для реального чекаута (`pyproject.toml` +
  `src/krabiki/gui.py`); жёсткая проверка перед `rmtree(repo)` (в wheel-
  установке `parents[2]` — каталог библиотеки Python); `launchctl bootout`
  перед удалением plist.
- **Тесты:** +4 `test_writer.py` (aborted→resume, 422-хвост, create-conflict
  на resume, crash→interrupted), +2 `test_importer_cli.py` (wipe+levels,
  unicode-тире), +8 `test_gui_pause.py` (чипы, uninstall-guard, выбор run,
  ошибка воркера, unfinished-run по плану, очистка плана); 3 теста обновлены
  под новую семантику статусов; всего 193 passed.

## 1.1.0 — 2026-12-30

Точечные исправления кандзи по итогам пост-QA с Яркси (MINOR по
`docs/specs/data-schema.md` §5: замена ответов + новые overrides).

- 63 правки в 63 кандзи (3,0% кандзи): омонимические ошибки перевода английских
  глоссов WK/KANJIDIC2 (например, 泉 «весна» → «родник», 鉛 «вести» → «свинец»,
  党 «вечеринка» → «партия», 爪 «гвоздь» → «ноготь»). Источник: KANJIDIC2 +
  буквальный перевод WK; Яркси использован только как QA-сигнал (в датасет не
  входит). Отчёт: `docs/yarxi-qa-kanji.md`.
- `data/overrides.jsonl`: 3 → 66 записей (63 новых, `reason_code=wrong_meaning`,
  `author=maintainer`, `created_at=2026-12-30T23:00:00Z`).
- `dataset.json` 1.1.0: 9 431 запись, 947 312 Б, SHA-256
  `5b362f55b406ae6cf01c508971fc810c73220057a0928914a54ff856f3732273`;
  изменились ровно 63 subject_id, остальные 9 368 без изменений.
- Валидатор: 0 ошибок (72 обоснованных предупреждения без изменений); тесты:
  154 passed.
- Публикация GitHub Release и импорт в WaniKani не выполнялись.

## 1.0.0 — 2026-12-30

Первый публичный релиз `krabiki` (неофициальный некоммерческий проект).

### Датасет

- Полный датасет `dataset.json`: **9 431** видимый subject WaniKani (по
  официальному снимку 2026-12-30): 491 radical, 2 104 kanji, 6 776 vocabulary,
  60 kana vocabulary; только `subject_id` + собственные русские
  `meaning_synonyms` (1–4 ответа, отсортировано по `subject_id`, канонический
  JSON).
- `manifest.json` (`schema_version: 1`, `dataset_version: 1.0.0`, лицензия
  `CC-BY-SA-4.0`, `sources` с версиями/SHA-256, `subject_count`, `sha256`,
  `counts`), `SHA256SUMS`.
- Полный датасет прошёл автовалидатор (0 ошибок, 72 обоснованных
  предупреждения о длине/числе слов), независимый QA (100% accept) и
  стратифицированный аудит 50 карточек владельцем: 48/50 accept, 2/50
  revise (4% неприемлемых ≤7%), оба замечания исправлены через overrides (ответы владельца сохранены
  дословно, включая пояснения в скобках/квадратных скобках) и перепроверены; до этого в ходе предварительной проверки было исправлено
  3 системных замечания.
- Golden-регрессия: `match_any_rate = 1.0` (80/80), `acceptable_rate = 1.0`
  по QA; расхождение только в строгом наборе вариантов (v2 добавляет
  KANJIDIC2-значения для кандзи).
- Точечная ручная очередь: 3 overrides в `data/overrides.jsonl` (1 мейнтейнер + 2 по итогам аудита владельца); массовая ручная очередь отменена.

### Правила и QA

- Добавлены `prompts/guidelines-v2.md`, `prompts/generation-v2.md`,
  `prompts/qa-v2.md` и схемы v2: лексика — смысл v1; радикалы — буквальный
  перевод учебного значения/slug (1–2 ответа); кандзи — буквальный перевод +
  топ 2–3 значения KANJIDIC2 на русский (1–4 ответа; `々` — только буквальный).
  Замороженные файлы v1 не изменялись.
- `ValidationConfig.max_chars` обновлён с 80 до 64 Unicode-символов (Q04).
- QA-отчёт: `docs/qa-report.md`.

### Импортёр и CLI

- Пакет `krabiki` 1.0.0 с консольной командой `krabiki`:
  `dry-run`, `apply`, `resume`, `rollback`, `restore`, `verify`, `status`;
  `--execute` обязателен для записи, блокировка журнала (POSIX `flock` +
  Windows `msvcrt.locking`), проверка подписки/`max_level_granted`, пропуск
  hidden subjects, выбор уровней и subject id, маскированный ввод токена,
  прогресс/ETA без токена.
- Модули: `dataset.py`, `editing.py`, `importer.py`, `cli.py`, `qa.py`,
  `audit.py`; инструменты `tools/build_dataset.py`,
  `tools/validate_dataset.py`; CI (Ubuntu + Windows job) без секретов и
  live-тестов.
- Добавлены тесты Phase 5; базовые 110 тестов сохранены.

### Лицензии и атрибуция

- `LICENSE` (MIT, Copyright (c) 2026 krabiki contributors),
  `DATA_LICENSE.md` (CC BY-SA 4.0), `NOTICE`, `THIRD_PARTY_NOTICES.md`
  (Колобок v1.0.1, Jitendex, EDRDG JMdict/KANJIDIC2, Tatoeba).
- Проект неофициальный: не связан с Tofugu LLC / WaniKani, не одобрен и не
  спонсируется ими; WaniKani — товарный знак Tofugu LLC.

### Известные ограничения

- WaniKani API не имеет DELETE для study materials: откат созданной записи —
  `PUT meaning_synonyms: []`.
- Импортёр не изменяет заметки (`meaning_note`, `reading_note` не передаются)
  и пропускает hidden subjects по умолчанию.
- Публикация GitHub Release и массовая запись в аккаунт в этом релизе не
  выполнялись (подготовлен только dry-run план).
