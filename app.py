"""Streamlit-Oberfläche: Touren laden → Reihenfolge per Drag & Drop → PDFs.

Der Notion-Token kommt aus den Streamlit-Secrets (NOTION_TOKEN) – nie aus dem Repo.
"""
import datetime as dt
import io
import zipfile

import streamlit as st
from streamlit_sortables import sort_items

from tourscheine import (WOCHENTAGE, TourscheinFehler, dateiname, lade_touren, naechstes_datum,
                         pdfs_aus_touren, speichere_reihenfolge, warnhinweis)

st.set_page_config(page_title="Tourscheine", page_icon="🚚", layout="wide")

# Optionaler Zugangsschutz: APP_PASSWORT in den Secrets setzen
try:
    passwort = st.secrets.get("APP_PASSWORT")
except Exception:  # keine secrets.toml vorhanden (z. B. lokal)
    passwort = None
if passwort and st.session_state.get("ok") is not True:
    if st.text_input("Passwort", type="password") == passwort:
        st.session_state.ok = True
        st.rerun()
    st.stop()

st.title("🚚 Tourscheine")

# ------------------------------------------------------------------ 1. Laden
c1, c2, c3 = st.columns([1, 1, 1])
heute_idx = min(dt.date.today().weekday(), 4)
tag = c1.selectbox("Tag", WOCHENTAGE[:5], index=heute_idx)
datum = c2.date_input("Datum auf dem Schein", naechstes_datum(tag), format="DD.MM.YYYY")
c3.write("")
c3.write("")
if c3.button("🔄 Touren aus Notion laden", type="primary", use_container_width=True):
    try:
        with st.spinner("Lade Touren aus Notion …"):
            st.session_state.touren = lade_touren(tag)
    except TourscheinFehler as e:
        st.error(str(e))
        st.stop()
    st.session_state.tag = tag
    st.session_state.ladung = st.session_state.get("ladung", 0) + 1  # setzt Drag-&-Drop-Listen zurück
    st.session_state.pop("pdfs", None)

if "touren" not in st.session_state:
    st.info("Tag wählen und Touren laden. Fahrer, Keller, Zahlungsart usw. werden in Notion gepflegt – "
            "die Reihenfolge der Stopps legst du hier per Drag & Drop fest.")
    st.stop()

touren: dict[str, list[dict]] = st.session_state.touren
tag_geladen = st.session_state.tag
if tag_geladen != tag:
    st.warning(f"Geladen ist noch **{tag_geladen}** – für {tag} bitte neu laden.")


def label(s: dict) -> str:
    txt = s["kunde"]
    if s["stadt"] and s["stadt"].lower() not in txt.lower():
        txt += f" · {s['stadt']}"
    if s["keller"]:
        txt += " · 🪜 Keller" + ("" if s["beifahrer"] else " ⚠️ ohne Beifahrer")
    return txt


# ------------------------------------------------------------------ 2. Reihenfolge
st.subheader(f"Reihenfolge – {tag_geladen}")
st.caption("Stopps mit der Maus in die richtige Reihenfolge ziehen. Oben = erster Stopp.")

neu: dict[str, list[dict]] = {}
spalten = st.columns(3)
for i, (fahrer, lst) in enumerate(touren.items()):
    # eindeutige Beschriftungen (falls ein Kunde doppelt vorkommt)
    labels, zuordnung = [], {}
    for s in lst:
        l, n = label(s), 2
        while l in zuordnung:
            l, n = f"{label(s)} ({n})", n + 1
        labels.append(l)
        zuordnung[l] = s
    with spalten[i % 3]:
        st.markdown(f"**{fahrer}** – {len(lst)} Stopps")
        sortiert = sort_items(labels, direction="vertical",
                              key=f"sort_{tag_geladen}_{fahrer}_{st.session_state.ladung}")
    neu[fahrer] = [zuordnung[l] for l in sortiert]

# ------------------------------------------------------------------ 3. Speichern + PDFs
st.divider()
if st.button("💾 Reihenfolge speichern & Tourscheine erstellen", type="primary"):
    try:
        with st.spinner("Speichere Reihenfolge in Notion …"):
            anzahl = speichere_reihenfolge(neu)
        with st.spinner("Erstelle PDFs …"):
            st.session_state.pdfs = (pdfs_aus_touren(neu, tag_geladen, datum.strftime("%d.%m.%Y")),
                                     datum, neu)
        st.toast(f"Reihenfolge gespeichert ({anzahl} Änderungen in Notion).")
    except TourscheinFehler as e:
        st.error(str(e))

if "pdfs" in st.session_state:
    dateien, datum_e, touren_e = st.session_state.pdfs
    alle = f"Alle_Tourscheine_{tag_geladen}.pdf"
    st.success(f"{len(touren_e)} Tourscheine für {tag_geladen}, {datum_e:%d.%m.%Y}")

    d1, d2 = st.columns(2)
    d1.download_button("📄 Alle Tourscheine (eine PDF zum Drucken)", dateien[alle],
                       file_name=f"{datum_e:%Y-%m-%d}_{alle}", mime="application/pdf",
                       use_container_width=True)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        for name, daten in dateien.items():
            if name != alle:
                z.writestr(name, daten)
    d2.download_button("🗂️ Einzelne Tourscheine (ZIP)", zbuf.getvalue(),
                       file_name=f"{datum_e:%Y-%m-%d}_Tourscheine_{tag_geladen}.zip",
                       mime="application/zip", use_container_width=True)

    for fahrer, lst in touren_e.items():
        e1, e2 = st.columns([4, 1])
        e1.markdown(f"**{fahrer}** – {len(lst)} Stopps{warnhinweis(lst)}")
        e2.download_button("PDF", dateien[f"Tourschein_{dateiname(fahrer)}.pdf"],
                           file_name=f"{datum_e:%Y-%m-%d}_Tourschein_{fahrer}.pdf",
                           mime="application/pdf", key=f"dl_{fahrer}")
