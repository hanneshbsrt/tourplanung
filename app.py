"""Streamlit-Oberfläche: Tourscheine aus Notion als PDF herunterladen.

Der Notion-Token kommt aus den Streamlit-Secrets (NOTION_TOKEN) – nie aus dem Repo.
"""
import datetime as dt
import io
import zipfile

import streamlit as st

from tourscheine import (WOCHENTAGE, TourscheinFehler, dateiname, erzeuge_pdfs, naechstes_datum,
                         warnhinweis)

st.set_page_config(page_title="Tourscheine", page_icon="🚚")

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

heute_idx = min(dt.date.today().weekday(), 4)
tag = st.selectbox("Tag", WOCHENTAGE[:5], index=heute_idx)
datum = st.date_input("Datum auf dem Schein", naechstes_datum(tag), format="DD.MM.YYYY")

if st.button("Tourscheine erzeugen", type="primary"):
    try:
        with st.spinner("Lade Touren aus Notion …"):
            dateien, touren = erzeuge_pdfs(tag, datum.strftime("%d.%m.%Y"))
    except TourscheinFehler as e:
        st.error(str(e))
        st.stop()
    st.session_state.ergebnis = (tag, datum, dateien, touren)

if "ergebnis" in st.session_state:
    tag_e, datum_e, dateien, touren = st.session_state.ergebnis
    st.success(f"{len(touren)} Tourscheine für {tag_e}, {datum_e:%d.%m.%Y}")

    alle = f"Alle_Tourscheine_{tag_e}.pdf"
    st.download_button("📄 Alle Tourscheine (eine PDF zum Drucken)", dateien[alle],
                       file_name=f"{datum_e:%Y-%m-%d}_{alle}", mime="application/pdf")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        for name, daten in dateien.items():
            if name != alle:
                z.writestr(name, daten)
    st.download_button("🗂️ Einzelne Tourscheine (ZIP)", zbuf.getvalue(),
                       file_name=f"{datum_e:%Y-%m-%d}_Tourscheine_{tag_e}.zip", mime="application/zip")

    st.divider()
    for fahrer, lst in touren.items():
        c1, c2 = st.columns([3, 1])
        c1.markdown(f"**{fahrer}** – {len(lst)} Stopps{warnhinweis(lst)}")
        c2.download_button("PDF", dateien[f"Tourschein_{dateiname(fahrer)}.pdf"],
                           file_name=f"{datum_e:%Y-%m-%d}_Tourschein_{fahrer}.pdf",
                           mime="application/pdf", key=f"dl_{fahrer}")
