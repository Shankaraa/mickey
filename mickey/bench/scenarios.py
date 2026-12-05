"""Benchmark and demo scenarios on the fake desktop: multi-step tasks in the legacy ERP and the modern editor.

Each scenario has a task, a ScriptedLLM rule set (the "teacher" that solves it the first time), and a success check.
The next-action benchmark records the teacher's runs as demonstrations, then measures how well each policy
(memory kNN, world model) predicts the teacher's action on held-out episodes. Held-out means leave-one-episode-out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class Scenario:
    name: str
    app: str
    task: str
    start: str
    rules: list
    success: Callable[[object], bool]
    variants: list = None     # alternative phrasings of the task


def _export(inv: str, row_re: str) -> Scenario:
    return Scenario(
        name=f"export_{inv}", app="acmeerp.exe", task=f"export invoice {inv} as pdf", start="main",
        rules=[
            (rf"{inv}", r"Main Menu", {"type": "click", "name": r"Invoices", "reason": "Open Invoices"}),
            (rf"{inv}", r"- Invoices$", {"type": "click", "name": row_re, "reason": f"Open {inv}"}),
            (rf"{inv}", rf"Invoice {inv}", {"type": "click", "name": r"Export PDF", "reason": "Export as PDF"}),
            (rf"{inv}", r"Export complete", {"type": "done", "text": f"Exported {inv} as PDF."}),
        ],
        success=lambda p, inv=inv: p.state["acmeerp.exe"] == "exported",
        variants=[f"export {inv} to pdf", f"save invoice {inv} as a pdf", f"pdf export for {inv}"],
    )


def scenarios() -> list[Scenario]:
    new_inv = Scenario(
        name="new_invoice", app="acmeerp.exe", task="create a new invoice for Globex amount 500", start="main",
        rules=[
            (r"new invoice", r"Main Menu", {"type": "click", "name": r"Invoices", "reason": "Open Invoices"}),
            (r"new invoice", r"- Invoices$", {"type": "click", "name": r"New Invoice", "reason": "New invoice"}),
            (r"new invoice", r"New Invoice", {"type": "type", "name": r"Customer", "text": "Globex", "reason": "Customer",
                                                   "if_not": r'edit "Customer" value="Globex'}),
            (r"new invoice", r"New Invoice", {"type": "type", "name": r"Amount", "text": "500", "reason": "Amount",
                                                   "if_not": r'edit "Amount" value="500'}),
            (r"new invoice", r"New Invoice", {"type": "click", "name": r"Save", "reason": "Save"}),
            (r"new invoice", r"Saved", {"type": "done", "text": "Invoice saved."}),
        ],
        success=lambda p: p.state["acmeerp.exe"] == "saved",
        variants=["make a new invoice for Globex of 500", "new invoice Globex 500"],
    )
    save_as = Scenario(
        name="save_as", app="notes", task="save the document as report", start="doc",
        rules=[
            (r"save", r"^Notes - untitled$", {"type": "click", "name": r"Save As\.\.\.", "reason": "Choose Save As"}),
            (r"save", r"^Notes - untitled$", {"type": "click", "name": r"File", "reason": "Open File menu"}),
            (r"save", r"Save As", {"type": "key", "text": "enter", "reason": "Confirm save"}),
            (r"save", r"Notes - saved", {"type": "done", "text": "Saved."}),
        ],
        success=lambda p: p.state["notes"] == "doc_saved",
        variants=["save this document as report", "save as report"],
    )
    return [_export("INV-1001", r"INV-1001.*"), _export("INV-1002", r"INV-1002.*"),
            _export("INV-1003", r"INV-1003.*"), new_inv, save_as]
