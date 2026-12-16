import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from pymongo.errors import WriteError

sys.path.append(str(Path(__file__).parent / "src"))

from config import LOGS_DIR, MONGO_COLLECTION, get_db
from queries import (
    agg_language_and_queue,
    agg_null_completeness_by_language,
    agg_top_tags,
    agg_type_and_priority,
    build_filter_query,
    create_ticket,
    delete_ticket,
    search_tickets,
    update_ticket,
)

st.set_page_config(page_title="Sistem Tiket Bantuan (MongoDB)", layout="wide")
db = get_db()
collection = db[MONGO_COLLECTION]

st.sidebar.title("Pengaturan Peran")
role = st.sidebar.radio("Masuk sebagai:", ["Petugas Layanan", "Administrator"])
st.sidebar.metric("Total Dokumen di MongoDB", f"{collection.count_documents({}):,}")

st.title("Sistem Pengelolaan Layanan & Tiket Bantuan")
st.caption("Prototipe Document Database (MongoDB) — Dataset Multilingual Customer Support Tickets v10")

tab1, tab2, tab3 = st.tabs(["Pencarian & Ekspor", "Kelola Tiket (CRUD)", "Ringkasan & Agregasi"])

# --- TAB 1: PENCARIAN, FILTER, DETAIL & EKSPOR ---
with tab1:
    c1, c2, c3, c4, c5 = st.columns(5)
    lang = c1.selectbox("Bahasa", ["Semua", "en", "de"])
    prio = c2.selectbox("Prioritas", ["Semua", "high", "medium", "low"])
    ttype = c3.selectbox("Tipe Tiket", ["Semua", "Incident", "Request", "Problem", "Change"])
    queue_options = [
        "Semua",
        "Technical Support",
        "Product Support",
        "Customer Service",
        "IT Support",
        "Billing and Payments",
        "Returns and Exchanges",
        "Service Outages and Maintenance",
        "Sales and Pre-Sales",
        "Human Resources",
        "General Inquiry",
    ]
    queue = c4.selectbox("Antrean (Queue)", queue_options)
    subj_stat = c5.selectbox("Status Subject", ["Semua", "Terisi", "Kosong (null)"])

    c6, c7 = st.columns(2)
    tag_input = c6.text_input("Filter Tag (contoh: Security, Billing, Technical)")
    kw_input = c7.text_input("Kata Kunci (Text Index pada Subject/Body)")

    query = build_filter_query(lang, prio, ttype, queue, tag_input, kw_input, subj_stat)
    docs, total_found = search_tickets(collection, query, limit=50)
# --- TAB 2: CRUD + VALIDASI ---
with tab2:
    st.subheader("Tambah Tiket Baru (Tervalidasi $jsonSchema)")
    with st.form("form_create"):
        f_subj = st.text_input("Subject (opsional, boleh kosong)")
        f_body = st.text_area("Body / Isi Pesan (wajib)")
        f_ans = st.text_area("Answer / Jawaban (opsional)")
        fc1, fc2, fc3, fc4 = st.columns(4)
        f_type = fc1.selectbox("Type", ["Incident", "Request", "Problem", "Change"])
        f_prio = fc2.selectbox("Priority", ["high", "medium", "low"])
        f_lang = fc3.selectbox("Language", ["en", "de"])
        f_queue = fc4.text_input("Queue", value="Technical Support")
        f_tags = st.text_input("Tags (pisahkan dengan koma, minimal 1)", value="Technical, Support")
        submitted = st.form_submit_button("Simpan Tiket")
        if submitted:
            tag_list = [t.strip() for t in f_tags.split(",") if t.strip()]
            try:
                res = create_ticket(collection, {
                    "subject": f_subj, "body": f_body, "answer": f_ans,
                    "type": f_type, "priority": f_prio, "language": f_lang,
                    "queue": f_queue, "tags": tag_list,
                })
                st.success(f"Tiket berhasil ditambahkan dengan ID: {res.inserted_id}")
            except WriteError as e:
                st.error(f"Validasi MongoDB menolak dokumen (code {e.code}): {e.details.get('errmsg')}")

    st.divider()
    st.subheader("Ubah Prioritas / Hapus Tiket")
    target_id = st.text_input("Masukkan ObjectId Tiket")
    new_prio = st.selectbox("Prioritas Baru", ["high", "medium", "low"], key="upd_prio")
    b1, b2 = st.columns(2)
    if b1.button("Update Prioritas") and target_id:
        try:
            res = update_ticket(collection, target_id, {"classification.priority": new_prio})
            st.success(f"Modified count: {res.modified_count}")
        except Exception as e:
            st.error(str(e))
    if role == "Administrator":
        if b2.button("Hapus Tiket (Admin)") and target_id:
            try:
                res = delete_ticket(collection, target_id)
                st.warning(f"Deleted count: {res.deleted_count}")
            except Exception as e:
                st.error(str(e))
    else:
        b2.caption("Fitur hapus hanya tersedia untuk peran Administrator.")

# --- TAB 3: RINGKASAN & AGREGASI ---
with tab3:
    st.subheader("4 Kueri Agregasi MongoDB")
    a1, a2 = st.columns(2)
    with a1:
        st.markdown("**1. Distribusi Tipe & Prioritas**")
        st.dataframe(pd.DataFrame(agg_type_and_priority(collection)), use_container_width=True, hide_index=True)
        st.markdown("**3. Top 15 Tags Terbanyak**")
        st.dataframe(pd.DataFrame(agg_top_tags(collection, 15)), use_container_width=True, hide_index=True)
    with a2:
        st.markdown("**2. Distribusi Bahasa & Antrean (Queue)**")
        st.dataframe(pd.DataFrame(agg_language_and_queue(collection)), use_container_width=True, hide_index=True)
        st.markdown("**4. Kelengkapan Field Opsional per Bahasa**")
        st.dataframe(pd.DataFrame(agg_null_completeness_by_language(collection)), use_container_width=True, hide_index=True)

    if role == "Administrator":
        log_file = LOGS_DIR / "import_summary.json"
        if log_file.exists():
            st.divider()
            st.subheader("Log Impor Terakhir (Administrator)")
            st.json(json.loads(log_file.read_text(encoding="utf-8")))
