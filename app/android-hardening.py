#!/usr/bin/env python3
"""Правки AndroidManifest для публикации (идемпотентно, можно запускать повторно):
- android:allowBackup="false" — токены входа не попадают в облачные/adb-копии Android;
- убираем SCHEDULE_EXACT_ALARM из плагина уведомлений: точные будильники не нужны (уведомление раз в 2–3 дня
  может прийти на несколько минут позже), и Android не будет открывать экран «Будильники и напоминания».
Запуск: python3 app/android-hardening.py
"""
import re
from pathlib import Path

path = Path(__file__).parent / "android/app/src/main/AndroidManifest.xml"
s = path.read_text(encoding="utf-8")
before = s

if 'xmlns:tools=' not in s:
    s = s.replace('<manifest xmlns:android="http://schemas.android.com/apk/res/android"',
                  '<manifest xmlns:android="http://schemas.android.com/apk/res/android"\n'
                  '    xmlns:tools="http://schemas.android.com/tools"', 1)

if 'android:allowBackup=' in s:
    s = re.sub(r'android:allowBackup="[^"]*"', 'android:allowBackup="false"', s)
else:
    s = s.replace("<application", '<application\n        android:allowBackup="false"', 1)
if 'android:fullBackupContent=' not in s:
    s = s.replace('android:allowBackup="false"',
                  'android:allowBackup="false"\n        android:fullBackupContent="false"', 1)

line = '<uses-permission android:name="android.permission.SCHEDULE_EXACT_ALARM" tools:node="remove" />'
if 'SCHEDULE_EXACT_ALARM' not in s:
    s = s.replace("<application", f"{line}\n\n    <application", 1)

if 'xmlns:tools=' not in s or 'tools:node="remove"' not in s or 'allowBackup="false"' not in s:
    raise SystemExit("Не получилось поправить манифест — пришлите его содержимое")
if s != before:
    path.write_text(s, encoding="utf-8")
    print("AndroidManifest.xml обновлён")
else:
    print("AndroidManifest.xml уже в порядке")
