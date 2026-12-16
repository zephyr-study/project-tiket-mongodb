import json
from pathlib import Path

import pandas as pd
import streamlit as st
from bson.errors import InvalidId
from pymongo.errors import WriteError

from src.config import get_db
from src.queries import (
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

st.set_page_config(
    page_title="Sistem Pengelolaan Layanan & Tiket Bantuan",
    layout="wide",
)

QUEUE_OPTIONS = [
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

db = get_db()
collection = db["tickets"]

# --- SIDEBAR ---
with st.sidebar:
    st.header("Pengaturan Peran")
    role = st.radio("Masuk sebagai:", ["Petugas Layanan", "Administrator"])
    st.divider()
    total_docs = collection.count_documents({})
    st.metric("Total Dokumen di MongoDB", f"{total_docs:,}")

# --- HEADER ---
st.title("Sistem Pengelolaan Layanan & Tiket Bantuan")
st.caption(
    "Prototype Document Database (MongoDB) — Dataset Multilingual Customer Support Tickets v10"
)

tab1, tab2, tab3 = st.tabs(
    ["Pencarian & Ekspor", "Kelola Tiket (CRUD)", "Ringkasan & Agregasi"]
)

# ==============================================================================
# TAB 1: PENCARIAN, FILTER KOMBINASI, EKSPOR & DETAIL TIKET
# ==============================================================================
with tab1:
    c1, c2, c3, c4, c5 = st.columns(5)
    lang = c1.selectbox("Bahasa", ["Semua", "en", "de"])
    prio = c2.selectbox("Prioritas", ["Semua", "high", "medium", "low"])
    ttype = c3.selectbox(
        "Tipe Tiket", ["Semua", "Incident", "Request", "Problem", "Change"]
    )
    queue = c4.selectbox("Antrean (Queue)", ["Semua"] + QUEUE_OPTIONS)
    subj_stat = c5.selectbox("Status Subject", ["Semua", "Terisi", "Kosong (null)"])

    c6, c7 = st.columns(2)
    tag_input = c6.text_input("Filter Tag (contoh: Security, Billing, Technical)")
    kw_input = c7.text_input("Kata Kunci (Text Index pada Subject/Body)")

    query = build_filter_query(
        lang, prio, ttype, queue, tag_input, kw_input, subj_stat
    )
    docs, total_found = search_tickets(collection, query, limit=50)

    st.caption(
        f"Menampilkan **{len(docs)}** dari **{total_found:,}** tiket yang cocok."
    )

    if not docs:
        st.warning(
            "Tidak ada tiket yang cocok dengan kombinasi filter saat ini. "
            "Pastikan penulisan **Filter Tag** sesuai label tag (contoh: `Security`, `IT`, `Billing`) "
            "atau kosongkan sebagian filter."
        )
    else:
        rows = []
        for d in docs:
            tc = d.get("ticket_content", {})
            cl = d.get("classification", {})
            sm = d.get("source_metadata", {})
            rows.append(
                {
                    "id": str(d["_id"]),
                    "row_id": sm.get("source_row_id"),
                    "language": cl.get("language"),
                    "priority": cl.get("priority"),
                    "type": cl.get("type"),
                    "queue": cl.get("queue"),
                    "subject": tc.get("subject") if tc.get("subject") is not None else "<NULL>",
                    "tags": ", ".join(d.get("tags", [])),
                    "pii_masked": sm.get("pii_masked", False),
                }
            )
        df_res = pd.DataFrame(rows)
        st.dataframe(df_res, use_container_width=True, hide_index=True)

        # Tombol Ekspor CSV & JSON
        exp1, exp2, _ = st.columns([1, 1, 4])
        csv_bytes = df_res.to_csv(index=False).encode("utf-8")
        exp1.download_button(
            "Ekspor CSV",
            data=csv_bytes,
            file_name="hasil_pencarian_tiket.csv",
            mime="text/csv",
        )
        json_bytes = json.dumps(docs, default=str, ensure_ascii=False, indent=2).encode(
            "utf-8"
        )
        exp2.download_button(
            "Ekspor JSON",
            data=json_bytes,
            file_name="hasil_pencarian_tiket.json",
            mime="application/json",
        )

        # Panel Detail Tiket & Jawaban Agen
        st.subheader("Detail Isi Tiket & Jawaban Agen")
        selected_idx = st.selectbox(
            "Pilih tiket dari hasil di atas:",
            options=range(len(docs)),
            format_func=lambda i: (
                f"[{rows[i]['language']}|{rows[i]['priority']}|{rows[i]['type']}] "
                f"row_id={rows[i]['row_id']} — {str(rows[i]['subject'])[:70]}"
            ),
        )
        sel = docs[selected_idx]
        sel_tc = sel.get("ticket_content", {})
        sel_cl = sel.get("classification", {})

        d_col1, d_col2 = st.columns(2)
        with d_col1:
            st.markdown(
                f"**Subject:** {sel_tc.get('subject') if sel_tc.get('subject') is not None else '<NULL>'}"
            )
            st.markdown(
                f"**Antrean (Queue):** {sel_cl.get('queue')} | "
                f"**Prioritas:** `{sel_cl.get('priority')}` | **Tipe:** `{sel_cl.get('type')}`"
            )
            st.markdown("**Body / Isi Pesan:**")
            st.info(sel_tc.get("body", ""))
        with d_col2:
            st.markdown(f"**Tags:** `{', '.join(sel.get('tags', []))}`")
            st.markdown("**Answer / Jawaban Agen:**")
            ans_val = sel_tc.get("answer")
            st.success(ans_val if ans_val is not None else "<NULL>")

        with st.expander("Lihat Metadata Sumber (source_metadata)"):
            st.json(sel.get("source_metadata", {}))

# ==============================================================================
# TAB 2: KELOLA TIKET (CRUD) & VALIDASI $jsonSchema
# ==============================================================================
with tab2:
    st.subheader("Tambah Tiket Baru (Validasi $jsonSchema MongoDB)")
    with st.form("form_create_ticket"):
        fc1, fc2, fc3, fc4 = st.columns(4)
        new_lang = fc1.selectbox("Bahasa", ["en", "de"], key="crud_lang")
        new_prio = fc2.selectbox("Prioritas", ["high", "medium", "low"], key="crud_prio")
        new_type = fc3.selectbox(
            "Tipe Tiket", ["Incident", "Request", "Problem", "Change"], key="crud_type"
        )
        new_queue = fc4.selectbox("Antrean (Queue)", QUEUE_OPTIONS, key="crud_queue")

        new_subj = st.text_input("Subject (opsional, boleh kosong)")
        new_body = st.text_area("Body / Isi Pesan (wajib)")
        new_ans = st.text_area("Answer / Jawaban (opsional)")
        new_tags = st.text_input(
            "Tags (pisahkan dengan koma, minimal 1)", value="Technical"
        )

        submitted = st.form_submit_button("Simpan Tiket")
        if submitted:
            payload = {
                "subject": new_subj.strip() if new_subj.strip() else None,
                "body": new_body.strip(),
                "answer": new_ans.strip() if new_ans.strip() else None,
                "type": new_type,
                "queue": new_queue,
                "priority": new_prio,
                "language": new_lang,
                "version": 51,
                "tags": [t.strip() for t in new_tags.split(",") if t.strip()],
            }
            try:
                res = create_ticket(collection, payload)
                st.success(f"Tiket berhasil disimpan! ID: {res.inserted_id}")
            except WriteError as e:
                err_msg = e.details.get("errmsg", str(e)) if isinstance(e.details, dict) else str(e)
                st.error(f"Validasi $jsonSchema MongoDB ditolak (code {e.code}): {err_msg}")
            except Exception as e:
                st.error(f"Gagal menyimpan tiket: {e}")

    st.divider()
    st.subheader("Ubah Prioritas atau Hapus Tiket")
    target_id = st.text_input("Masukkan ObjectId Tiket")
    uc1, uc2, uc3 = st.columns([2, 1, 1])
    upd_prio = uc1.selectbox("Prioritas Baru", ["high", "medium", "low"])

    with uc2:
        st.write("")
        st.write("")
        if st.button("Update Prioritas"):
            if not target_id.strip():
                st.warning("Masukkan ObjectId tiket terlebih dahulu.")
            else:
                try:
                    res = update_ticket(
                        collection, target_id.strip(), {"classification.priority": upd_prio}
                    )
                    if res.matched_count:
                        st.success(f"Prioritas tiket `{target_id.strip()}` diubah ke `{upd_prio}`.")
                    else:
                        st.warning("ObjectId tidak ditemukan di database.")
                except InvalidId:
                    st.error("Format ObjectId tidak valid (harus 24 karakter heksadesimal).")
                except WriteError as e:
                    st.error(f"Validasi gagal (code {e.code}): {e}")

    with uc3:
        st.write("")
        st.write("")
        if role == "Administrator":
            if st.button("Hapus Tiket (Admin)", type="primary"):
                if not target_id.strip():
                    st.warning("Masukkan ObjectId tiket terlebih dahulu.")
                else:
                    try:
                        res = delete_ticket(collection, target_id.strip())
                        if res.deleted_count:
                            st.success(f"Tiket `{target_id.strip()}` berhasil dihapus.")
                        else:
                            st.warning("ObjectId tidak ditemukan di database.")
                    except InvalidId:
                        st.error("Format ObjectId tidak valid.")
        else:
            st.caption("Fitur hapus hanya tersedia untuk peran Administrator.")

# ==============================================================================
# TAB 3: RINGKASAN & 4 KUERI AGREGASI MONGODB
# ==============================================================================
with tab3:
    st.subheader("1. Distribusi Tiket Berdasarkan Tipe & Prioritas")
    st.dataframe(
        pd.DataFrame(agg_type_and_priority(collection)),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("2. Distribusi Tiket Berdasarkan Bahasa & Antrean (Queue)")
    st.dataframe(
        pd.DataFrame(agg_language_and_queue(collection)),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("3. Top 15 Tags Terbanyak ($unwind)")
    st.dataframe(
        pd.DataFrame(agg_top_tags(collection, top_n=15)),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("4. Kelengkapan Field Opsional & Rata-rata Tag per Bahasa")
    st.dataframe(
        pd.DataFrame(agg_null_completeness_by_language(collection)),
        use_container_width=True,
        hide_index=True,
    )

    if role == "Administrator":
        st.divider()
        st.subheader("Log Statistik Impor ETL Terakhir (Administrator)")
        log_file = Path("outputs/logs/import_summary.json")
        if log_file.exists():
            st.json(json.loads(log_file.read_text(encoding="utf-8")))
        else:
            st.info("Berkas `outputs/logs/import_summary.json` belum ditemukan.")
