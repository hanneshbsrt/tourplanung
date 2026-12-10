#!/usr/bin/env python3
"""
Tourscheine aus Notion als PDF erzeugen.

Liest die Anrufliste (Kopie) über die Notion-API, nimmt alle Einträge des
gewählten Tages mit Touren-Check und erzeugt pro Fahrer einen Tourschein im
Layout der Papiervorlage (TourBeispiel.pdf) – plus eine Sammel-PDF zum Drucken.

Reihenfolge wie in der Tourplanung:
  Fahrer in der Reihenfolge der Fahrer-Optionen in Notion,
  Stopps nach "StoppNr." (leer = hinten), dann nach Stadt (Notion-Optionsreihenfolge).

Aufruf:
  python tourscheine.py --tag Freitag
  python tourscheine.py --tag Freitag --datum 11.12.2026 --fahrer Arben
  python tourscheine.py --demo demo_freitag.json --tag Freitag   (ohne Notion, Testdaten)

Token: Umgebungsvariable NOTION_TOKEN oder Datei .env neben dem Skript
(NOTION_TOKEN=ntn_...). Die Notion-Integration muss mit der Datenbank
"Anrufliste (Kopie)" verbunden sein (••• → Verbindungen).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import requests
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ---------------------------------------------------------------- Konfiguration

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_SOURCE_ID = "19fae2f4-5c90-822d-a1a4-07f8fad65448"  # Anrufliste (Kopie) → Anrufliste (1)
NOTION_VERSION = "2025-09-03"
API = "https://api.notion.com/v1"
POS_FELD = "StoppNr."  # Reihenfolge auf der Tour (Zahl, Text oder Auswahl – leer = nach Stadt dahinter)

WOCHENTAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MIN_ZEILEN = 20          # Tourtabelle hat mindestens 20 Zeilen wie die Vorlage
MIN_TEL_ZEILEN = 9       # Telefonliste mindestens 9 Zeilen wie die Vorlage

# Farben/Maße angelehnt an TourBeispiel.pdf
GRAU_KOPF = colors.HexColor("#BFBFBF")
GRAU_SPALTE = colors.HexColor("#F2F2F2")
LINIE = colors.HexColor("#808080")


class TourscheinFehler(RuntimeError):
    pass


# ---------------------------------------------------------------- Notion

def lade_token() -> str:
    """Token-Quellen in dieser Reihenfolge – der Token steht NIE im Repository:
    1. Streamlit-Secrets (st.secrets["NOTION_TOKEN"]) – auf Streamlit Cloud
    2. Umgebungsvariable NOTION_TOKEN
    3. lokale Datei .env neben dem Skript (in .gitignore)
    """
    token = None
    try:
        import streamlit as st  # nur vorhanden, wenn als Streamlit-App ausgeführt
        token = st.secrets.get("NOTION_TOKEN")
    except Exception:
        pass
    token = token or os.environ.get("NOTION_TOKEN")
    env_file = SCRIPT_DIR / ".env"
    if not token and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*NOTION_TOKEN\s*=\s*(.+?)\s*$", line)
            if m:
                token = m.group(1).strip().strip('"').strip("'")
    if not token:
        raise TourscheinFehler(
            "Kein NOTION_TOKEN gefunden (Streamlit-Secrets, Umgebungsvariable oder .env).")
    return token


class Notion:
    def __init__(self, token: str):
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        })

    def _check(self, r: requests.Response):
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
            except ValueError:
                msg = r.text
            hint = ""
            if r.status_code in (401, 403, 404):
                hint = ("\nTipp: Token prüfen und die Integration in Notion mit der Datenbank "
                        "'Anrufliste (Kopie)' verbinden (••• → Verbindungen).")
            raise TourscheinFehler(f"Notion-API-Fehler {r.status_code}: {msg}{hint}")
        return r.json()

    def schema(self, ds_id: str) -> dict:
        return self._check(self.s.get(f"{API}/data_sources/{ds_id}"))

    def update_page(self, page_id: str, properties: dict) -> dict:
        import time
        for versuch in range(5):
            r = self.s.patch(f"{API}/pages/{page_id}", json={"properties": properties})
            if r.status_code != 429:  # 429 = zu viele Anfragen → kurz warten
                return self._check(r)
            time.sleep(float(r.headers.get("Retry-After", 1)) * (versuch + 1))
        return self._check(r)

    def query(self, ds_id: str, body: dict) -> list[dict]:
        out, cursor = [], None
        while True:
            b = dict(body, page_size=100)
            if cursor:
                b["start_cursor"] = cursor
            data = self._check(self.s.post(f"{API}/data_sources/{ds_id}/query", json=b))
            out.extend(data.get("results", []))
            if not data.get("has_more"):
                return out
            cursor = data.get("next_cursor")


def _text(prop: dict | None) -> str:
    if not prop:
        return ""
    t = prop.get("type")
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in prop.get(t) or []).strip()
    if t == "select":
        return (prop.get("select") or {}).get("name", "")
    if t == "multi_select":
        return ", ".join(o.get("name", "") for o in prop.get("multi_select") or [])
    if t == "phone_number":
        return (prop.get("phone_number") or "").strip()
    if t == "number":
        n = prop.get("number")
        return "" if n is None else str(n)
    if t == "checkbox":
        return "ja" if prop.get("checkbox") else ""
    if t == "formula":
        f = prop.get("formula") or {}
        return str(f.get(f.get("type"), "") or "")
    return ""


def hole_stopps(notion: Notion, tag: str) -> tuple[list[dict], list[str], list[str]]:
    """Gibt (stopps, fahrer_reihenfolge, stadt_reihenfolge) zurück."""
    schema = notion.schema(DATA_SOURCE_ID)
    props = schema.get("properties", {})

    def optionen(name: str) -> list[str]:
        p = props.get(name, {})
        return [o["name"] for o in (p.get(p.get("type"), {}) or {}).get("options", [])]

    fahrer_order = optionen("Fahrer")
    stadt_order = optionen("Stadt")
    title_name = next((n for n, p in props.items() if p.get("type") == "title"), "")

    pages = notion.query(DATA_SOURCE_ID, {
        "filter": {"and": [
            {"property": "Tag", "select": {"equals": tag}},
            {"property": "Touren-Check", "checkbox": {"equals": True}},
        ]},
        # gleiche Sortierung wie die Tagesansicht in der Tourplanung
        "sorts": [{"property": "Stadt", "direction": "ascending"}],
    })

    stopps = []
    for pg in pages:
        p = pg["properties"]
        stopps.append({
            "kunde": _text(p.get(title_name)),
            "fahrer": _text(p.get("Fahrer")),
            "stadt": _text(p.get("Stadt")),
            "pos": zahl(_text(p.get(POS_FELD))),
            "zahlungsart": _text(p.get("Zahlungsart")),
            "beifahrer": _text(p.get("Beifahrer")),
            "keller": bool((p.get("Keller?") or {}).get("checkbox")),
            "telefon": _text(p.get("Bestellnummer")),
            "notiz": " · ".join(x for x in (_text(p.get("Notiz")), _text(p.get("Text"))) if x),
            "abholung": "ABHOLUNG" in _text(p.get("Bestellabgabe")).upper(),
            "url": pg.get("url", ""),
            "id": pg.get("id", ""),
        })
    return stopps, fahrer_order, stadt_order


# ---------------------------------------------------------------- Sortierung

def zahl(txt: str) -> float | None:
    """'3', '3.', '03', '2,5' → Zahl; leer/kein Wert → None."""
    m = re.search(r"\d+(?:[.,]\d+)?", txt or "")
    return float(m.group().replace(",", ".")) if m else None


def sortiere(stopps: list[dict], fahrer_order: list[str], stadt_order: list[str]) -> dict[str, list[dict]]:
    def idx(lst, v):
        return lst.index(v) if v in lst else len(lst)

    # 1. StoppNr. aufsteigend (leer = ans Ende)  2. Stadt in Notion-Optionsreihenfolge.
    # Python-sort ist stabil: bei Gleichstand bleibt Notions Reihenfolge erhalten.
    touren: dict[str, list[dict]] = {}
    for s in stopps:
        touren.setdefault(s["fahrer"] or "Ohne Fahrer", []).append(s)
    for lst in touren.values():
        lst.sort(key=lambda s: (s.get("pos") is None, s.get("pos") or 0, idx(stadt_order, s["stadt"])))
    reihenfolge = sorted(touren, key=lambda f: (f == "Ohne Fahrer", idx(fahrer_order, f), f))
    return {f: touren[f] for f in reihenfolge}


# ---------------------------------------------------------------- PDF

ST_NORMAL = ParagraphStyle("n", fontName="Helvetica", fontSize=9.5, leading=11.5)
ST_KLEIN = ParagraphStyle("k", fontName="Helvetica", fontSize=7.5, leading=9, textColor=colors.HexColor("#555555"))
ST_ZENTRIERT = ParagraphStyle("z", parent=ST_NORMAL, alignment=TA_CENTER)
ST_KOPF = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=9.5, leading=11.5, alignment=TA_CENTER)
ST_KOPF_SERIF = ParagraphStyle("hs", fontName="Times-Bold", fontSize=12, leading=14, alignment=TA_CENTER)
ST_TAG = ParagraphStyle("t", fontName="Times-Bold", fontSize=14, leading=17, alignment=TA_CENTER)
ST_ABHOLUNG = ParagraphStyle("a", fontName="Helvetica-Bold", fontSize=12, leading=14, alignment=TA_CENTER)
ST_LABEL = ParagraphStyle("l", fontName="Helvetica-Bold", fontSize=9.5, leading=11.5, alignment=2)  # rechts


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def kunden_zelle(s: dict):
    name = s["kunde"]
    if s["stadt"] and s["stadt"].lower() not in name.lower():
        name = f"{name} {s['stadt']}"
    if s["abholung"]:
        return Paragraph(f"{esc(name)} Abholung", ST_ABHOLUNG)
    teile = [Paragraph(esc(name), ST_NORMAL)]
    extra = []
    if s["keller"]:
        extra.append("<b>Keller</b>")
    if s["notiz"]:
        extra.append(esc(s["notiz"]))
    if extra:
        teile.append(Paragraph(" · ".join(extra), ST_KLEIN))
    return teile


def beifahrer_zelle(s: dict):
    if s["beifahrer"]:
        return Paragraph(esc(s["beifahrer"]), ST_ZENTRIERT)
    if s["keller"]:
        return Paragraph('<font color="#C00000"><b>FEHLT</b></font>', ST_ZENTRIERT)
    return ""


def kopfbereich(fahrer: str, datum: str, tag: str, breite: float):
    # Fahrer: ____Name____        Datum: ____dd.mm.yyyy____
    kopf = Table(
        [[Paragraph("<b>Fahrer:</b>", ST_NORMAL), Paragraph(f"<b>{esc(fahrer)}</b>", ST_NORMAL), "",
          Paragraph("<b>Datum:</b>", ST_NORMAL), Paragraph(f"<b>{esc(datum)}</b>", ST_NORMAL)]],
        colWidths=[22 * mm, 45 * mm, breite - 22 * mm - 45 * mm - 20 * mm - 45 * mm, 20 * mm, 45 * mm],
    )
    kopf.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (1, 0), 1, colors.black),
        ("LINEBELOW", (3, 0), (4, 0), 1, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return [kopf, Spacer(1, 3 * mm), Paragraph(esc(tag), ST_TAG), Spacer(1, 2 * mm)]


def tourtabelle(stopps: list[dict], breite: float):
    cw = [0.145, 0.445, 0.17, 0.12, 0.12]
    cw = [c * breite for c in cw]
    daten = [[Paragraph("Nr.:", ST_KOPF_SERIF), Paragraph("Kunde", ST_KOPF_SERIF),
              Paragraph("Zahlungsart", ST_KOPF), Paragraph("Beifahrer", ST_KOPF),
              Paragraph("Bezahlt", ST_KOPF)]]
    zeilen = max(MIN_ZEILEN, len(stopps))
    for i in range(zeilen):
        if i < len(stopps):
            s = stopps[i]
            zahl = "" if s["abholung"] else s["zahlungsart"]
            daten.append([str(i + 1), kunden_zelle(s), Paragraph(esc(zahl), ST_ZENTRIERT),
                          beifahrer_zelle(s), ""])
        else:
            daten.append([str(i + 1), "", "", "", ""])
    n = len(daten)
    # Fußzeilen: Label (gespannt über Spalten 0–2), Wert (gespannt über 3–4)
    daten.append([Paragraph("Sonstige Kosten:", ST_LABEL), "", "", "-", ""])
    daten.append([Paragraph("Gesamtbetrag:", ST_LABEL), "", "", "", ""])

    # Gefüllte Zeilen wachsen mit dem Inhalt, leere Zeilen haben feste Höhe
    hoehen = ([8 * mm]
              + [None if i < len(stopps) else 7.2 * mm for i in range(zeilen)]
              + [7.5 * mm, 7.5 * mm])
    t = Table(daten, colWidths=cw, rowHeights=hoehen, repeatRows=1)
    stil = [
        ("FONT", (0, 1), (0, n - 1), "Helvetica", 9.5),
        ("ALIGN", (0, 1), (0, n - 1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 0), (-1, 0), GRAU_KOPF),
        ("BACKGROUND", (2, 1), (2, n - 1), GRAU_SPALTE),
        ("GRID", (0, 0), (-1, n - 1), 0.5, LINIE),
        ("BOX", (0, 0), (-1, -1), 1, colors.black),
        ("TOPPADDING", (0, 1), (-1, n - 1), 3),
        ("BOTTOMPADDING", (0, 1), (-1, n - 1), 3),
        ("SPAN", (0, n), (2, n)), ("SPAN", (3, n), (4, n)),
        ("SPAN", (0, n + 1), (2, n + 1)), ("SPAN", (3, n + 1), (4, n + 1)),
        ("LINEABOVE", (0, n), (-1, n), 1, colors.black),
        ("LINEABOVE", (0, n + 1), (-1, n + 1), 1, colors.black),
        ("LINEBEFORE", (3, n), (3, n + 1), 1, colors.black),
        ("FONT", (3, n), (3, n), "Helvetica", 9.5),
    ]
    t.setStyle(TableStyle(stil))
    return t


def telefontabelle(stopps: list[dict], breite: float):
    cw = [0.145 * breite, 0.855 * breite]
    daten = [[Paragraph("Kunde", ST_KOPF), Paragraph("Kunden Telefonnummern", ST_KOPF)]]
    for i in range(max(MIN_TEL_ZEILEN, len(stopps))):
        if i < len(stopps):
            s = stopps[i]
            txt = esc(s["telefon"]) if s["telefon"] else "–"
            txt += f'  <font size="8" color="#666666">({esc(s["kunde"])})</font>'
            daten.append([str(i + 1), Paragraph(txt, ST_NORMAL)])
        else:
            daten.append([str(i + 1), ""])
    t = Table(daten, colWidths=cw, rowHeights=[7 * mm] * len(daten), repeatRows=1)
    t.setStyle(TableStyle([
        ("FONT", (0, 1), (0, -1), "Helvetica", 9),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, LINIE),
    ]))
    return t


def tourschein_story(fahrer: str, stopps: list[dict], datum: str, tag: str, breite: float) -> list:
    story = kopfbereich(fahrer, datum, tag, breite)
    story.append(tourtabelle(stopps, breite))
    story.append(Spacer(1, 18 * mm))
    story.append(telefontabelle(stopps, breite))
    return story


def baue_pdf(ziel, story: list, titel: str = "Tourschein") -> None:
    """ziel: Dateipfad oder file-like (z. B. io.BytesIO für Streamlit)."""
    doc = SimpleDocTemplate(ziel if not isinstance(ziel, Path) else str(ziel), pagesize=A4,
                            leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=titel, author="Tourplanung")
    doc.build(story)


def lade_touren(tag: str, fahrer: list[str] | None = None,
                demo: str | None = None) -> dict[str, list[dict]]:
    """{fahrer: [stopp, …]} in Tour-Reihenfolge (StoppNr., dann Stadt)."""
    if demo:
        d = json.loads(Path(demo).read_text(encoding="utf-8"))
        stopps = [s for s in d["stopps"] if s.get("tag", tag) == tag]
        fahrer_order, stadt_order = d.get("fahrer_order", []), d.get("stadt_order", [])
    else:
        stopps, fahrer_order, stadt_order = hole_stopps(Notion(lade_token()), tag)

    touren = sortiere(stopps, fahrer_order, stadt_order)
    if fahrer:
        touren = {f: v for f, v in touren.items() if f in fahrer}
    if not touren:
        raise TourscheinFehler(f"Keine Stopps für {tag} mit Touren-Check gefunden.")
    return touren


def pdfs_aus_touren(touren: dict[str, list[dict]], tag: str, datum: str) -> dict[str, bytes]:
    """{dateiname: pdf_bytes} – pro Fahrer eine PDF plus 'Alle_Tourscheine_<Tag>.pdf'."""
    import io

    breite = A4[0] - 30 * mm
    dateien, sammel = {}, []
    for f, lst in touren.items():
        buf = io.BytesIO()
        baue_pdf(buf, tourschein_story(f, lst, datum, tag, breite), f"Tourschein {f} {datum}")
        dateien[f"Tourschein_{dateiname(f)}.pdf"] = buf.getvalue()
        sammel += tourschein_story(f, lst, datum, tag, breite) + [PageBreak()]
    buf = io.BytesIO()
    baue_pdf(buf, sammel[:-1], f"Alle Tourscheine {tag} {datum}")
    dateien[f"Alle_Tourscheine_{tag}.pdf"] = buf.getvalue()
    return dateien


def erzeuge_pdfs(tag: str, datum: str, fahrer: list[str] | None = None,
                 demo: str | None = None) -> tuple[dict[str, bytes], dict[str, list[dict]]]:
    touren = lade_touren(tag, fahrer, demo)
    return pdfs_aus_touren(touren, tag, datum), touren


def speichere_reihenfolge(touren: dict[str, list[dict]]) -> int:
    """Schreibt die aktuelle Reihenfolge (1, 2, 3 …) ins Feld StoppNr. zurück.
    Nur geänderte Einträge werden geschrieben. Gibt die Anzahl Änderungen zurück."""
    notion = Notion(lade_token())
    feld = notion.schema(DATA_SOURCE_ID).get("properties", {}).get(POS_FELD)
    if not feld:
        raise TourscheinFehler(f"Feld '{POS_FELD}' fehlt in der Anrufliste.")
    typ = feld["type"]

    def wert(n: int) -> dict:
        if typ == "number":
            return {"number": n}
        if typ == "rich_text":
            return {"rich_text": [{"text": {"content": str(n)}}]}
        if typ == "select":
            return {"select": {"name": str(n)}}
        raise TourscheinFehler(f"Feld '{POS_FELD}' hat Typ '{typ}' – bitte Zahl oder Text verwenden.")

    geaendert = 0
    for lst in touren.values():
        for n, s in enumerate(lst, start=1):
            if s.get("pos") != n and s.get("id"):
                notion.update_page(s["id"], {POS_FELD: wert(n)})
                s["pos"] = float(n)
                geaendert += 1
    return geaendert


# ---------------------------------------------------------------- Main

def naechstes_datum(tag: str) -> dt.date:
    heute = dt.date.today()
    ziel = WOCHENTAGE.index(tag)
    return heute + dt.timedelta(days=(ziel - heute.weekday()) % 7)


def dateiname(s: str) -> str:
    return re.sub(r"[^\w\-äöüÄÖÜß ]", "_", s).strip().replace(" ", "_")


def main():
    ap = argparse.ArgumentParser(description="Tourscheine aus Notion als PDF erzeugen")
    ap.add_argument("--tag", required=True, choices=WOCHENTAGE, help="Wochentag, z. B. Freitag")
    ap.add_argument("--datum", help="Datum auf dem Schein (TT.MM.JJJJ). Standard: nächster passender Tag")
    ap.add_argument("--fahrer", action="append", help="Nur diese(n) Fahrer (mehrfach möglich)")
    ap.add_argument("--out", default=str(SCRIPT_DIR / "ausgabe"), help="Ausgabeordner")
    ap.add_argument("--demo", help="Testdaten-JSON statt Notion verwenden")
    args = ap.parse_args()

    datum = args.datum or naechstes_datum(args.tag).strftime("%d.%m.%Y")
    dateien, touren = erzeuge_pdfs(args.tag, datum, args.fahrer, args.demo)

    out = Path(args.out) / f"{datum[6:]}-{datum[3:5]}-{datum[:2]}_{args.tag}"
    out.mkdir(parents=True, exist_ok=True)
    for name, daten in dateien.items():
        (out / name).write_bytes(daten)

    for fahrer, lst in touren.items():
        print(f"  {fahrer:<12} {len(lst):>2} Stopps" + warnhinweis(lst))
    print(f"\n{len(touren)} Tourscheine für {args.tag}, {datum} → {out}")


def warnhinweis(lst: list[dict]) -> str:
    warn = [s["kunde"] for s in lst if s["keller"] and not s["beifahrer"]]
    txt = f"   ⚠ Keller ohne Beifahrer: {', '.join(warn)}" if warn else ""
    if len(lst) > MIN_ZEILEN:
        txt += f"   (mehr als {MIN_ZEILEN} Stopps – Tabelle verlängert)"
    return txt


if __name__ == "__main__":
    try:
        main()
    except TourscheinFehler as e:
        sys.exit(str(e))
