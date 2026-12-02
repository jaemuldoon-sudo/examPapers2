import random
import re

import streamlit as st

# PAGE CONFIG (MUST BE FIRST ST COMMAND)
st.set_page_config(page_title="Ag Science · Student Practice", page_icon="🎓", layout="centered")

from ag_utils.style import apply_style, hero
from ag_utils.generate import TOPICS, generate_true_false, generate_fill_blanks

apply_style()
st.page_link("pages/3_Ag_Science.py", label="← Back to Ag Science home")
hero("🎓 Student Practice", "Interactive LC Higher Level quizzes, marked instantly.")

tab_fb, tab_tf, tab_cw = st.tabs(["✏️ Fill in the blanks", "✅ True or False", "🧩 Crossword"])


def run(label, fn, *args):
    with st.spinner(f"Writing your {label}... (about 20 seconds)"):
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001
            st.error(f"Sorry, something went wrong: {e}")
            return None


def _norm(text):
    text = re.sub(r"[^a-z0-9 ]", "", str(text).lower().replace("-", " "))
    text = re.sub(r"^(the|a|an) ", "", text.strip())
    return re.sub(r"\s+", " ", text).strip()


def is_correct(given, answer, accept):
    g = _norm(given)
    if not g:
        return False
    for option in [answer, *accept]:
        o = _norm(option)
        # forgive a simple plural slip, e.g. "nodule" vs "nodules"
        if g == o or g.rstrip("s") == o.rstrip("s"):
            return True
    return False


def score_message(right, total):
    pct = round(100 * right / total) if total else 0
    if pct == 100:
        st.balloons()
        st.success(f"🌟 Perfect! {right}/{total}")
    elif pct >= 70:
        st.success(f"👏 Great work: {right}/{total} ({pct}%)")
    elif pct >= 40:
        st.warning(f"👍 Good effort: {right}/{total} ({pct}%). Check the corrections below.")
    else:
        st.error(f"📚 {right}/{total} ({pct}%). Read the corrections below, then try another.")


# ------------------------------------------------------------ FILL IN BLANKS
with tab_fb:
    c1, c2 = st.columns([3, 1])
    fb_topic = c1.selectbox("Topic", TOPICS, key="s_fb_topic")
    fb_n = c2.number_input("Blanks", min_value=4, max_value=12, value=8, key="s_fb_n")

    if st.button("New fill in the blanks", key="s_fb_go", use_container_width=True):
        result = run("passage", generate_fill_blanks, fb_topic, int(fb_n))
        if result:
            bank = [a["answer"] for a in result["answers"]]
            random.shuffle(bank)
            st.session_state.s_fb = {"data": result, "bank": bank,
                                     "id": st.session_state.get("s_fb", {}).get("id", 0) + 1,
                                     "checked": False}

    quiz = st.session_state.get("s_fb")
    if quiz:
        data, qid = quiz["data"], quiz["id"]
        st.markdown(f"#### {data['title']}")
        shown = data["passage"]
        for a in data["answers"]:
            shown = shown.replace(f"[{a['n']}]", f"<span class='ag-blank'>({a['n']}) ______</span>")
        st.markdown(f"<div class='ag-passage'>{shown}</div>", unsafe_allow_html=True)

        if st.toggle("Show word bank (easier)", key=f"s_fb_bank_{qid}"):
            chips = "".join(f"<span>{w}</span>" for w in quiz["bank"])
            st.markdown(f"<div class='ag-bank'>{chips}</div>", unsafe_allow_html=True)

        with st.form(f"s_fb_form_{qid}"):
            cols = st.columns(2)
            for i, a in enumerate(data["answers"]):
                cols[i % 2].text_input(f"Blank ({a['n']})", key=f"s_fb_{qid}_{a['n']}")
            checked = st.form_submit_button("Check my answers", use_container_width=True)
        if checked:
            quiz["checked"] = True

        if quiz["checked"]:
            right = 0
            lines = []
            for a in data["answers"]:
                given = st.session_state.get(f"s_fb_{qid}_{a['n']}", "")
                ok = is_correct(given, a["answer"], a["accept"])
                right += ok
                if ok:
                    lines.append(f"✅ **({a['n']})** {a['answer']}")
                else:
                    yours = f"you wrote *{given}*" if given.strip() else "left blank"
                    lines.append(f"❌ **({a['n']})** {yours} → correct answer: **{a['answer']}**")
            score_message(right, len(data["answers"]))
            st.markdown("  \n".join(lines))

# ------------------------------------------------------------ TRUE / FALSE
with tab_tf:
    c1, c2 = st.columns([3, 1])
    tf_topic = c1.selectbox("Topic", TOPICS, key="s_tf_topic")
    tf_n = c2.number_input("Questions", min_value=5, max_value=20, value=10, key="s_tf_n")

    if st.button("New True or False quiz", key="s_tf_go", use_container_width=True):
        result = run("quiz", generate_true_false, tf_topic, int(tf_n))
        if result:
            st.session_state.s_tf = {"data": result,
                                     "id": st.session_state.get("s_tf", {}).get("id", 0) + 1,
                                     "checked": False}

    quiz = st.session_state.get("s_tf")
    if quiz:
        data, qid = quiz["data"], quiz["id"]
        st.markdown(f"#### {data['title']}")
        with st.form(f"s_tf_form_{qid}"):
            for i, s in enumerate(data["statements"], 1):
                st.radio(f"**{i}.** {s['statement']}", ["True", "False"], index=None,
                         horizontal=True, key=f"s_tf_{qid}_{i}")
            checked = st.form_submit_button("Check my answers", use_container_width=True)
        if checked:
            quiz["checked"] = True

        if quiz["checked"]:
            right = 0
            for i, s in enumerate(data["statements"], 1):
                pick = st.session_state.get(f"s_tf_{qid}_{i}")
                correct = "True" if s["answer"] else "False"
                ok = pick == correct
                right += ok
                icon = "✅" if ok else "❌"
                note = "" if ok else (f" You said **{pick}**." if pick else " Not answered.")
                st.markdown(f"{icon} **{i}. {correct}.**{note} {s['explanation']}")
            score_message(right, len(data["statements"]))

# ------------------------------------------------------------ CROSSWORD (next)
with tab_cw:
    st.info("🧩 **Interactive crossword** is coming soon.")
