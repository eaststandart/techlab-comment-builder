#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
@module  manifest_frontmatter.py
@about   Дополнение Front Matter настройками преподавателя.
@purpose Добавляет в метаданные готового комплекта отсутствующие настройки из _data/comment-buildere-{teacher}.yml, не изменяя существующие значения и данные комплекта.
@author  TechLab
@version 1.0.0
"""

import json
import os
import re

import yaml


DATA_DIR = os.path.join(os.getcwd(), "_data")
CONFIG_PREFIX = "comment-buildere-"
CONFIG_SUFFIX = ".yml"
CONFIG_KEYS = (
    "publish_as_bot",
    "tg_personal_id",
    "tg_public_notify",
    "wa_personal_id",
)


def enrich_manifest_frontmatter(
    meta,
    updated_body_text,
    target_files_list,
    base_filename,
    teacher,
):
    """
    Дополняет отсутствующие поля Front Matter настройками преподавателя.

    Все входные данные comment_renamer возвращаются без изменений.
    Изменяется только словарь meta.
    """
    teacher = str(teacher or "").strip()
    if not teacher or not re.fullmatch(r"[A-Za-z0-9-]+", teacher):
        print(
            "[manifest_frontmatter] Настройки не загружены: "
            f"недопустимый логин преподавателя {teacher!r}."
        )
        return meta, updated_body_text, target_files_list, base_filename

    config_path = os.path.join(
        DATA_DIR, f"{CONFIG_PREFIX}{teacher}{CONFIG_SUFFIX}"
    )
    if not os.path.isfile(config_path):
        print(
            "[manifest_frontmatter] Файл настроек преподавателя не найден: "
            f"{os.path.relpath(config_path)}. Используются поля манифеста."
        )
        return meta, updated_body_text, target_files_list, base_filename

    try:
        with open(config_path, "r", encoding="utf-8") as config_file:
            document = yaml.safe_load(config_file) or {}
    except Exception as error:
        raise RuntimeError(
            f"Не удалось прочитать файл настроек '{config_path}': {error}"
        ) from error

    if not isinstance(document, dict):
        raise ValueError(
            f"Файл настроек '{config_path}' должен содержать YAML-словарь."
        )

    config = document.get("config", {})
    if not isinstance(config, dict):
        raise ValueError(
            f"Секция config в файле '{config_path}' должна быть YAML-словарём."
        )

    added_keys = []
    for key in CONFIG_KEYS:
        # Наличие ключа в манифесте всегда имеет приоритет,
        # в том числе если его значение — пустой список.
        if key in meta:
            print(
                f"[manifest_frontmatter] Поле {key} уже задано в манифесте: "
                f"{meta[key]}. Значение сохранено, настройка из _data пропущена."
            )
            continue

        if key not in config or config[key] is None:
            print(
                f"[manifest_frontmatter] Поле {key} отсутствует в конфигурации "
                "или имеет значение null. Пропуск."
            )
            continue

        value = config[key]

        if key in ("tg_personal_id", "wa_personal_id"):
            # Персональные ID в Front Matter всегда хранятся строками.
            value = [str(item) for item in value]

        elif key == "tg_public_notify":
            # Преобразуем channel_id + chat_id в плоский список,
            # который ожидает cb_tgbot_notify.py.
            recipients = []
            for recipient in value:
                if not isinstance(recipient, dict):
                    raise ValueError(
                        "Каждый элемент tg_public_notify должен быть YAML-словарём."
                    )

                channel_id = str(recipient.get("channel_id", "")).strip()
                chat_ids = recipient.get("chat_id", [])
                if not isinstance(chat_ids, (list, tuple)):
                    chat_ids = [chat_ids]

                for chat_id in chat_ids:
                    chat_id = str(chat_id).strip()
                    if channel_id and chat_id:
                        recipients.append(f"{channel_id}_{chat_id}")

            value = recipients

        # Компактный JSON совместим с построчным разбором manifest-analyzer
        # и последующим ast.literal_eval в cb_data_parser.py.
        meta[key] = json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        print(
            f"[manifest_frontmatter] Добавлено {key}: {meta[key]}"
        )

    print(
        "[manifest_frontmatter] Обработка Front Matter завершена: "
        f"{sum(1 for key in CONFIG_KEYS if key in meta)} полей настроек "
        "присутствуют в итоговых метаданных."
    )

    return meta, updated_body_text, target_files_list, base_filename
