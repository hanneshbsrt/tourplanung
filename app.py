"""Streamlit-Oberfläche: Touren laden → Reihenfolge per Drag & Drop → PDFs.

Der Notion-Token kommt aus den Streamlit-Secrets (NOTION_TOKEN) – nie aus dem Repo.
Farben und Schrift stehen in .streamlit/config.toml, das Feintuning im CSS unten.
"""
import datetime as dt
import html
import io
import zipfile

import streamlit as st
from streamlit_sortables import sort_items

from tourscheine import (OHNE_FAHRER, setze_fahrer, WOCHENTAGE, TourscheinFehler, dateiname, lade_touren, naechstes_datum,
                         pdfs_aus_touren, warnhinweis)

st.set_page_config(page_title="Tourscheine", page_icon="🚚", layout="wide")

PETROL, TINTE, LINIE, WARN, WARN_BG = "#0B5C63", "#1C2430", "#D3D7CE", "#F4B400", "#FFF3CC"
SCHRIFT = "https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..800&display=swap"

st.markdown(f"""
<style>
  .block-container {{ padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1320px; }}
  h1, h2, h3 {{ font-stretch: 112%; letter-spacing: -0.01em; }}

  /* Kopfzeile */
  .ts-kopf {{ display: flex; align-items: baseline; justify-content: space-between; gap: 1rem;
             flex-wrap: wrap; border-bottom: 2px solid {TINTE}; padding-bottom: .55rem; margin-bottom: 1.6rem; }}
  .ts-kopf h1 {{ font-size: 2rem; margin: 0; padding: 0; line-height: 1.1; }}
  .ts-kopf h1 a, .ts-kopf h1 span[data-testid] {{ display: none; }}
  .ts-kopf .ts-stand {{ color: #5B6470; font-size: .95rem; font-variant-numeric: tabular-nums; }}
  .ts-kopf .ts-stand b {{ color: {TINTE}; }}

  /* Schritt-Überschriften 1 → 2 → 3 */
  .ts-schritt {{ display: flex; align-items: center; gap: .7rem; margin: 1.9rem 0 .2rem; }}
  .ts-schritt .nr {{ flex: none; width: 1.9rem; height: 1.9rem; border-radius: 50%; display: grid;
                    place-items: center; font-weight: 750; font-size: 1rem; color: #fff; background: {PETROL}; }}
  .ts-schritt.aus .nr {{ background: transparent; color: #8A929C; border: 2px solid {LINIE}; }}
  .ts-schritt .titel {{ font-weight: 700; font-size: 1.25rem; font-stretch: 110%; }}
  .ts-schritt.aus .titel {{ color: #8A929C; }}
  .ts-hinweis {{ color: #5B6470; margin: 0 0 .9rem 2.6rem; font-size: .93rem; max-width: 70ch; }}
  @media (max-width: 640px) {{ .ts-hinweis {{ margin-left: 0; }} }}

  /* Fahrerkarten */
  .ts-fahrer {{ display: flex; justify-content: space-between; align-items: baseline; gap: .5rem; }}
  .ts-fahrer .name {{ font-weight: 700; font-size: 1.08rem; font-stretch: 108%; }}
  .ts-fahrer .rechts {{ display: flex; align-items: baseline; gap: .45rem; }}
  .ts-kellerzeile {{ display: flex; flex-wrap: wrap; gap: .4rem; margin: 0 0 .5rem; }}
  .ts-warnzeile + .ts-warnzeile {{ margin-top: .3rem; }}
  .ts-keller {{ background: #4A2C8F; color: #fff; font-size: .74rem; font-weight: 700; letter-spacing: .04em;
                padding: .1rem .45rem; border-radius: .25rem; white-space: nowrap; }}
  .ts-fahrer .anzahl {{ color: #5B6470; font-size: .88rem; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .ts-warnzeile {{ background: {WARN_BG}; border-left: 4px solid {WARN}; color: #6B4600; font-size: .86rem;
                   padding: .35rem .6rem; border-radius: 0 .3rem .3rem 0; margin-top: .15rem; }}
  div[class*="st-key-karte_warn"] {{ border-color: {WARN} !important; box-shadow: inset 4px 0 0 {WARN}; }}
  div[class*="st-key-karte"] {{ background: #FFFFFF; }}

  /* Leer-Zustand */
  .ts-leer {{ border: 2px dashed {LINIE}; border-radius: .5rem; padding: 1.4rem 1.5rem; color: #5B6470; max-width: 70ch; }}
  .ts-leer b {{ color: {TINTE}; }}
</style>
""", unsafe_allow_html=True)

# Style für die Drag-&-Drop-Listen (laufen in einem eigenen iframe, daher eigene Schrift + Farben)
LISTEN_STIL = f"""
@import url('{SCHRIFT}');
html, body {{ background: transparent !important; }}
.sortable-component, .sortable-item {{ font-family: Archivo, system-ui, sans-serif; }}
.sortable-component.vertical {{
  display: grid !important; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 14px; align-items: start; background: transparent; padding: 0; margin: 0;
}}
.sortable-component.vertical .sortable-container {{
  padding: 10px 12px 12px; min-width: 0; margin: 0; width: auto;
  background: #FFFFFF; border: 1px solid {LINIE}; border-radius: 8px;
}}
.sortable-container-header {{
  padding: 0 0 8px; margin: 0; background: transparent; color: {TINTE};
  font-weight: 700; font-size: 16px; text-align: left;
}}
.sortable-container-body {{
  background: transparent; padding: 0; min-height: 46px; counter-reset: pos;
  border-radius: 6px;
}}
.sortable-container-body:empty {{ border: 2px dashed {LINIE}; }}
.sortable-container-body:empty::after {{
  content: "Stopps hierher ziehen"; display: flex; height: 42px; align-items: center;
  justify-content: center; color: #8A929C; font-size: 13px;
}}
.sortable-item, .sortable-item:hover {{
  counter-increment: pos; position: relative; display: block; margin: 0 0 6px 0; width: 100%;
  padding: 7px 10px 7px 46px; text-align: left; white-space: pre-line; line-height: 1.3;
  font-size: 14px; color: {TINTE}; background: #FFFFFF; border: 1px solid {LINIE}; border-radius: 6px;
}}
.sortable-item:last-child {{ margin-bottom: 0; }}
.sortable-item:hover {{ border-color: {PETROL}; background: #F6F8F7; }}
.sortable-item::before {{
  content: counter(pos); position: absolute; left: 0; top: 0; bottom: 0; width: 34px;
  display: flex; align-items: center; justify-content: center; border-radius: 5px 0 0 5px;
  background: {PETROL}; color: #fff; font-weight: 750; font-size: 15px; font-variant-numeric: tabular-nums;
}}
.sortable-item::first-line {{ font-weight: 650; }}
.sortable-item.active {{ opacity: .35; }}
.sortable-item.dragging {{ box-shadow: 0 8px 20px rgba(28,36,48,.22); border-color: {PETROL}; }}
.sortable-item.dragging::before {{ content: "↕"; }}
"""


def schritt(nr: int, titel: str, hinweis: str = "", aktiv: bool = True) -> None:
    st.markdown(f'<div class="ts-schritt{"" if aktiv else " aus"}"><span class="nr">{nr}</span>'
                f'<span class="titel">{html.escape(titel)}</span></div>'
                + (f'<p class="ts-hinweis">{hinweis}</p>' if hinweis else ""), unsafe_allow_html=True)


def plural(n: int, ein: str, mehr: str) -> str:
    return f"{n} {ein if n == 1 else mehr}"


# Optionaler Zugangsschutz: APP_PASSWORT in den Secrets setzen
try:
    passwort = st.secrets.get("APP_PASSWORT")
except Exception:  # keine secrets.toml vorhanden (z. B. lokal)
    passwort = None
if passwort and st.session_state.get("ok") is not True:
    st.markdown('<div class="ts-kopf"><h1>Tourscheine</h1></div>', unsafe_allow_html=True)
    links, _ = st.columns([1, 2])
    eingabe = links.text_input("Passwort", type="password", placeholder="Passwort eingeben und Enter drücken")
    if eingabe == passwort:
        st.session_state.ok = True
        st.rerun()
    elif eingabe:
        links.error("Passwort stimmt nicht.")
    st.stop()

touren_da = "touren" in st.session_state
if touren_da:
    _t = {f: l for f, l in st.session_state.touren.items() if l and f != OHNE_FAHRER}
    stand = (f"Geladen: <b>{html.escape(st.session_state.tag)}</b>, {plural(len(_t), 'Fahrer', 'Fahrer')}, "
             f"{plural(sum(map(len, _t.values())), 'Stopp', 'Stopps')}")
else:
    stand = "Noch nichts geladen"
st.markdown(f'<div class="ts-kopf"><h1>Tourscheine</h1><span class="ts-stand">{stand}</span></div>',
            unsafe_allow_html=True)

# ------------------------------------------------------------------ 1. Laden
schritt(1, "Touren laden", "Fahrer, Keller, Zahlungsart usw. kommen aus Notion. "
        "Neu laden setzt die Reihenfolge zurück.")
c1, c2, c3 = st.columns([1, 1, 1.2], vertical_alignment="bottom")
heute_idx = min(dt.date.today().weekday(), 4)
tag = c1.selectbox("Tag", WOCHENTAGE[:5], index=heute_idx)
datum = c2.date_input("Datum auf dem Schein", naechstes_datum(tag), format="DD.MM.YYYY")
if c3.button("Touren aus Notion laden", type="primary" if not touren_da else "secondary",
             icon=":material/cloud_download:", use_container_width=True):
    try:
        with st.spinner(f"Lade Touren für {tag} aus Notion …"):
            st.session_state.touren = lade_touren(tag, mit_leeren=True)
    except TourscheinFehler as e:
        st.error(f"**Touren konnten nicht geladen werden.** {e}", icon=":material/error:")
        st.stop()
    st.session_state.tag = tag
    st.session_state.ladung = st.session_state.get("ladung", 0) + 1  # setzt Drag-&-Drop-Listen zurück
    st.session_state.pop("pdfs", None)
    st.rerun()  # Kopfzeile + Button-Zustand sofort aktualisieren

if not touren_da:
    schritt(2, "Reihenfolge festlegen", aktiv=False)
    st.markdown('<div class="ts-leer"><b>Noch keine Touren geladen.</b> Tag wählen und '
                '„Touren aus Notion laden“ klicken. Danach erscheint für jeden Fahrer eine Liste, '
                'in der du die Stopps per Drag &amp; Drop sortierst.</div>', unsafe_allow_html=True)
    schritt(3, "Tourscheine drucken", aktiv=False)
    st.stop()

touren: dict[str, list[dict]] = st.session_state.touren
tag_geladen = st.session_state.tag
if tag_geladen != tag:
    st.warning(f"Geladen ist noch **{tag_geladen}**. Für {tag} bitte neu laden.", icon=":material/sync_problem:")

if not touren:
    st.info(f"Für {tag_geladen} sind in Notion keine Stopps eingetragen.", icon=":material/inbox:")
    st.stop()


def ohne_beifahrer(s: dict) -> bool:
    return bool(s["keller"] and not s["beifahrer"])


def label(s: dict) -> str:
    """Zwei Zeilen: Kunde (fett) / Ort und Hinweise."""
    zeile2 = []
    if s["stadt"] and s["stadt"].lower() not in s["kunde"].lower():
        zeile2.append(s["stadt"])
    if s.get("abholung"):
        zeile2.append("Abholung")
    txt = s["kunde"] + ("\n" + ", ".join(zeile2) if zeile2 else "")
    if s["keller"]:  # eigene, auffällige Zeile
        txt += ("\n🟪 KELLER · ⚠️ BEIFAHRER FEHLT" if ohne_beifahrer(s)
                else f"\n🟪 KELLER · Beifahrer: {s['beifahrer']}")
    return txt


# ------------------------------------------------------------------ 2. Reihenfolge
schritt(2, f"Touren festlegen ({tag_geladen})",
        "Stopps innerhalb einer Spalte ziehen = Reihenfolge (oben ist der erste Stopp; wird nicht gespeichert). "
        "Stopp zu einem <b>anderen Fahrer</b> ziehen = Fahrer wird <b>sofort in Notion</b> geändert. "
        "Am Tablet kurz gedrückt halten, dann ziehen.")
uebersicht = st.container()  # wird unten befüllt, wenn die neue Aufteilung feststeht

# eindeutige Beschriftungen über alle Fahrer (falls ein Kunde doppelt vorkommt)
zuordnung: dict[str, dict] = {}
spalten_daten = []
for fahrer, lst in touren.items():
    labels = []
    for s in lst:
        l, n = label(s), 2
        while l in zuordnung:
            l, n = f"{label(s)} ({n})", n + 1
        labels.append(l)
        zuordnung[l] = s
    spalten_daten.append({"header": fahrer, "items": labels})

ergebnis = sort_items(spalten_daten, multi_containers=True, direction="vertical", custom_style=LISTEN_STIL,
                      key=f"sort_{tag_geladen}_{st.session_state.ladung}")
neu: dict[str, list[dict]] = {c["header"]: [zuordnung[l] for l in c["items"]] for c in ergebnis}

# Fahrerwechsel sofort nach Notion zurückschreiben
for fahrer, lst in neu.items():
    ziel = "" if fahrer == OHNE_FAHRER else fahrer
    for s in lst:
        if s["fahrer"] == ziel or s.get("fehlgeschlagen") == ziel:
            continue
        try:
            with st.spinner(f"Speichere {s['kunde']} → {ziel or 'ohne Fahrer'} in Notion …"):
                setze_fahrer(s.get("id", ""), ziel or None)
            s["fahrer"] = ziel
            s.pop("fehlgeschlagen", None)
            st.toast(f"**{s['kunde']}** → {ziel or 'ohne Fahrer'} (in Notion gespeichert)", icon="✅")
        except TourscheinFehler as e:
            s["fehlgeschlagen"] = ziel
            st.error(f"**{s['kunde']}** konnte nicht zu {ziel or 'ohne Fahrer'} verschoben werden: {e} "
                     "In Notion steht weiterhin der alte Fahrer.", icon=":material/error:")

# Übersicht über der Fläche: Keller und Warnungen je Fahrer (aktueller Stand)
with uebersicht:
    keller = [(f, sum(1 for s in l if s["keller"])) for f, l in neu.items() if any(s["keller"] for s in l)]
    if keller:
        st.markdown('<div class="ts-kellerzeile">' + "".join(
            f'<span class="ts-keller">🟪 {html.escape(f)}: {n}× KELLER</span>' for f, n in keller) + "</div>",
            unsafe_allow_html=True)
    for f, l in neu.items():
        warn = [s["kunde"] for s in l if ohne_beifahrer(s)]
        if warn:
            st.markdown(f'<div class="ts-warnzeile">⚠️ <b>{html.escape(f)}</b> – Keller ohne Beifahrer: '
                        f'{html.escape(", ".join(warn))}</div>', unsafe_allow_html=True)
    if neu.get(OHNE_FAHRER):
        st.markdown(f'<div class="ts-warnzeile">⚠️ {plural(len(neu[OHNE_FAHRER]), "Stopp", "Stopps")} ohne Fahrer '
                    '– bekommt keinen Tourschein.</div>', unsafe_allow_html=True)

# nur Fahrer mit Stopps bekommen einen Tourschein
druck = {f: l for f, l in neu.items() if l and f != OHNE_FAHRER}

# ------------------------------------------------------------------ 3. PDFs
def pdfs_veraltet() -> bool:
    """True, wenn seit dem Erstellen Reihenfolge oder Datum geändert wurden."""
    _, datum_e, touren_e = st.session_state.pdfs
    # gleiche Stopp-Objekte aus der Sitzung → Vergleich über id() erkennt jede Umsortierung
    return (datum_e != datum or
            {f: [id(s) for s in l] for f, l in touren_e.items()} != {f: [id(s) for s in l] for f, l in druck.items()})


schritt(3, "Tourscheine drucken", f"Erstellt einen Schein pro Fahrer mit Datum {datum:%d.%m.%Y}.")
aktuell = "pdfs" in st.session_state and not pdfs_veraltet()
if st.button("Tourscheine erstellen", type="secondary" if aktuell else "primary", icon=":material/print:"):
    with st.spinner("Erstelle PDFs …"):
        st.session_state.pdfs = (pdfs_aus_touren(druck, tag_geladen, datum.strftime("%d.%m.%Y")),
                                 datum, druck)
    st.rerun()  # damit „Erstellen“ zurücktritt und der Download die Hauptaktion ist

if "pdfs" in st.session_state:
    dateien, datum_e, touren_e = st.session_state.pdfs
    alle = f"Alle_Tourscheine_{tag_geladen}.pdf"
    if pdfs_veraltet():
        st.warning("Touren oder Datum wurden seit dem Erstellen geändert. "
                   "Bitte „Tourscheine erstellen“ erneut klicken, sonst druckst du den alten Stand.",
                   icon=":material/history:")
    else:
        st.success(f"{plural(len(touren_e), 'Tourschein', 'Tourscheine')} für {tag_geladen}, "
                   f"{datum_e:%d.%m.%Y} erstellt.", icon=":material/check_circle:")

    d1, d2, _ = st.columns([1.3, 1, 0.7])
    d1.download_button("Alle Tourscheine als eine PDF (zum Drucken)", dateien[alle],
                       file_name=f"{datum_e:%Y-%m-%d}_{alle}", mime="application/pdf",
                       type="primary", icon=":material/picture_as_pdf:", use_container_width=True)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        for name, daten in dateien.items():
            if name != alle:
                z.writestr(name, daten)
    d2.download_button("Einzelne Tourscheine (ZIP)", zbuf.getvalue(),
                       file_name=f"{datum_e:%Y-%m-%d}_Tourscheine_{tag_geladen}.zip",
                       mime="application/zip", icon=":material/folder_zip:", use_container_width=True)

    st.markdown("**Einzeln pro Fahrer**")
    hinweise = [(f, warnhinweis(l).strip()) for f, l in touren_e.items() if warnhinweis(l).strip()]
    for fahrer, txt in hinweise:
        st.warning(f"**{fahrer}:** {txt.lstrip('⚠ ')}", icon=":material/warning:")
    reihe = st.columns(4)
    for j, (fahrer, lst) in enumerate(touren_e.items()):
        reihe[j % 4].download_button(
            f"{fahrer} ({len(lst)})", dateien[f"Tourschein_{dateiname(fahrer)}.pdf"],
            file_name=f"{datum_e:%Y-%m-%d}_Tourschein_{fahrer}.pdf", mime="application/pdf",
            key=f"dl_{fahrer}", icon=":material/description:", use_container_width=True)
