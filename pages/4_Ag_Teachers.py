import streamlit as st

# PAGE CONFIG (MUST BE FIRST ST COMMAND)
st.set_page_config(page_title="Ag Science · Teacher Tools", page_icon="👩‍🏫", layout="centered")

from ag_utils.style import apply_style, hero
from ag_utils.generate import TOPICS, generate_true_false, generate_fill_blanks
from ag_utils.pdfs import true_false_pdf, fill_blanks_pdf, pdf_filename

apply_style()
st.page_link("pages/3_Ag_Science.py", label="← Back to Ag Science home")
hero("👩‍🏫 Teacher Tools", "Printable LC Higher Level resources, each with an answer key.")

tab_ws, tab_fb, tab_cw, tab_tf = st.tabs(
    ["📝 Worksheet", "✏️ Fill in the blanks", "🧩 Crossword", "✅ True or False"]
)


def run(label, fn, *args):
    """Call a generator with a spinner; return None (and show an error) if it fails."""
    with st.spinner(f"Writing your {label}... (about 20 seconds)"):
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001
            st.error(f"Sorry, something went wrong: {e}")
            return None


# ------------------------------------------------------------ WORKSHEET (next)
with tab_ws:
    st.info("📝 **Worksheet + email to teachers** is coming next.")

# ------------------------------------------------------------ FILL IN BLANKS
with tab_fb:
    c1, c2 = st.columns([3, 1])
    fb_topic = c1.selectbox("Topic", TOPICS, key="t_fb_topic")
    fb_n = c2.number_input("Blanks", min_value=4, max_value=15, value=8, key="t_fb_n")
    word_bank = st.checkbox("Include a word bank", value=True, key="t_fb_bank")

    if st.button("Generate fill in the blanks", key="t_fb_go", use_container_width=True):
        result = run("fill in the blanks", generate_fill_blanks, fb_topic, int(fb_n))
        if result:
            st.session_state.t_fb = {"data": result, "topic": fb_topic}

    saved = st.session_state.get("t_fb")
    if saved:
        data, topic = saved["data"], saved["topic"]
        st.markdown(f"#### {data['title']}")
        preview = data["passage"]
        for a in data["answers"]:
            preview = preview.replace(f"[{a['n']}]", f"<span class='ag-blank'>({a['n']}) ______</span>")
        st.markdown(f"<div class='ag-passage'>{preview}</div>", unsafe_allow_html=True)
        with st.expander("Preview answer key"):
            for a in data["answers"]:
                st.markdown(f"**({a['n']})** {a['answer']}")
        st.download_button(
            "⬇️ Download PDF (sheet + answer key)",
            data=fill_blanks_pdf(data, topic, word_bank=word_bank),
            file_name=pdf_filename("fill_blanks", topic),
            mime="application/pdf",
            key="t_fb_dl",
            use_container_width=True,
        )

# ------------------------------------------------------------ CROSSWORD (next)
with tab_cw:
    st.info("🧩 **Crossword PDF** is coming soon.")

# ------------------------------------------------------------ TRUE / FALSE
with tab_tf:
    c1, c2 = st.columns([3, 1])
    tf_topic = c1.selectbox("Topic", TOPICS, key="t_tf_topic")
    tf_n = c2.number_input("Statements", min_value=5, max_value=25, value=10, key="t_tf_n")

    if st.button("Generate True or False sheet", key="t_tf_go", use_container_width=True):
        result = run("True or False sheet", generate_true_false, tf_topic, int(tf_n))
        if result:
            st.session_state.t_tf = {"data": result, "topic": tf_topic}

    saved = st.session_state.get("t_tf")
    if saved:
        data, topic = saved["data"], saved["topic"]
        st.markdown(f"#### {data['title']}")
        for i, s in enumerate(data["statements"], 1):
            st.markdown(f"**{i}.** {s['statement']}")
        with st.expander("Preview answer key"):
            for i, s in enumerate(data["statements"], 1):
                verdict = "✅ TRUE" if s["answer"] else "❌ FALSE"
                st.markdown(f"**{i}. {verdict}** – {s['explanation']}")
        st.download_button(
            "⬇️ Download PDF (sheet + answer key)",
            data=true_false_pdf(data, topic),
            file_name=pdf_filename("true_false", topic),
            mime="application/pdf",
            key="t_tf_dl",
            use_container_width=True,
        )
