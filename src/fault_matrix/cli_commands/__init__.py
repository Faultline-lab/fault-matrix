"""The wave-1 commands (demo, validate, show, list, export, doctor).

Registered from ``fault_matrix.cli`` once the Typer app exists, so this package never
imports the app at module load. Typer gives each command its function name unless a
name is passed here (``list`` is a builtin name, so it is renamed).
"""

from __future__ import annotations


def register_all(app) -> None:
    from fault_matrix.cli_commands import commands

    for name, function in (
        ("demo", commands.demo),
        ("validate", commands.validate),
        ("show", commands.show),
        ("list", commands.list_results),
        ("export", commands.export),
        ("doctor", commands.doctor),
    ):
        app.command(name)(function)
