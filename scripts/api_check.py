#!/usr/bin/env python3
"""Проверка вызовов базы: число аргументов должно совпадать с сигнатурой метода.

Инцидент 28.11: `db.clear_chat_state(chat_id, "for_client")`, а метод принимал
только `chat_id` — обработчик падал уже в бою. Ruff такое не видит, тесты тоже,
если путь не покрыт. Здесь статически сверяются сигнатуры `Database` и места
вызова `db.<метод>(...)` во всех модулях бота.

Запуск: venv/bin/python scripts/api_check.py
Код возврата 1 — есть вызов, который упадёт с TypeError.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_FILE = BASE_DIR / "orderbot" / "db.py"
TARGET_CLASS = "Database"

# Имена переменных, по которым узнаём объект базы в коде обработчиков.
DB_NAMES = {"db", "database", "self"}


def signature(func: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[list[str], set[str], bool, bool]:
    """(позиционные, все имена, есть *args, есть **kwargs)."""
    args = func.args
    positional = [a.arg for a in args.posonlyargs] + [a.arg for a in args.args]
    if positional:
        positional = positional[1:]  # self
    kwonly = [a.arg for a in args.kwonlyargs]
    return positional, set(positional) | set(kwonly), args.vararg is not None, args.kwarg is not None


def limits(func: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[list[str], int, set[str], bool, bool]:
    """Позиционные без умолчаний: (имена, минимум позиционных, все имена, *args, **kwargs)."""
    args = func.args
    positional, names, vararg, kwarg = signature(func)
    defaults = len(args.defaults)
    required, need_kwonly = [], set()
    for index, name in enumerate(positional):
        if index < len(positional) - defaults:
            required.append(name)
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        if default is None and arg.arg != "self":
            need_kwonly.add(arg.arg)
    return required, len(positional), names | need_kwonly, vararg, kwarg


def methods() -> dict[str, tuple[list[str], int, set[str], bool, bool]]:
    tree = ast.parse(DB_FILE.read_text(encoding="utf-8"))
    result = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == TARGET_CLASS:
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    result[item.name] = limits(item)
    return result


def sources() -> list[Path]:
    files = sorted((BASE_DIR / "orderbot").glob("*.py"))
    if (BASE_DIR / "main.py").exists():
        files.append(BASE_DIR / "main.py")
    files.extend(sorted((BASE_DIR / "webapp").glob("*.py")))
    return files


def check_file(path: Path, known: dict[str, tuple[list[str], int, set[str], bool, bool]]) -> list[str]:
    problems: list[str] = []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    try:
        rel = path.relative_to(BASE_DIR)
    except ValueError:
        rel = path
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr not in known:
            continue
        owner = func.value
        if isinstance(owner, ast.Name):
            if owner.id not in DB_NAMES:
                continue
        elif not (isinstance(owner, ast.Attribute) and owner.attr in {"db", "database"}):
            continue
        required, maximum, names, vararg, kwarg = known[func.attr]
        positional = len([a for a in node.args if not isinstance(a, ast.Starred)])
        stars = any(isinstance(a, ast.Starred) for a in node.args)
        keywords = {k.arg for k in node.keywords if k.arg}
        has_double_star = any(k.arg is None for k in node.keywords)
        where = f"{rel}:{node.lineno}"
        if not stars and not vararg and positional > maximum:
            problems.append(
                f"{where} db.{func.attr}(): передано {positional} арг., метод принимает не больше {maximum}"
            )
        if not has_double_star and not kwarg:
            wrong = keywords - names
            if wrong:
                problems.append(
                    f"{where} db.{func.attr}(): нет параметра {', '.join(sorted(wrong))}"
                )
        missing = [name for name in required if name not in keywords]
        missing = missing[positional:] if not stars else []
        if missing and not has_double_star:
            problems.append(
                f"{where} db.{func.attr}(): не хватает аргументов {', '.join(missing)}"
            )
    return problems


def main() -> int:
    known = methods()
    problems: list[str] = []
    for path in sources():
        problems.extend(check_file(path, known))
    if problems:
        print("Вызовы базы не совпадают с методами:")
        for line in problems:
            print(f"  ✗ {line}")
        return 1
    print(f"✅ вызовы базы совпадают с методами ({len(known)} методов проверено)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
