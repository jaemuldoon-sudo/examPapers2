import os
import streamlit as st

# PAGE CONFIG (MUST BE FIRST ST COMMAND)
st.set_page_config(page_title="LC Agricultural Science", page_icon="🌱", layout="centered")

# Paths to the Ag pages (built next). Buttons show "Coming soon" until the files exist.
TEACHERS_PAGE = "pages/4_Ag_Teachers.py"
STUDENTS_PAGE = "pages/5_Ag_Students.py"

# STYLING: hide sidebar + Streamlit chrome, green Ag theme
st.markdown("""
<style>
    section[data-testid="stSidebar"], [data-testid="stSidebarNav"],
    [data-testid="collapsedControl"] { display: none !important; }
    header[data-testid="stHeader"] { display: none; }
    footer { visibility: hidden; }
    div[data-testid="stAppViewBlockContainer"] {
        padding-top: 1.5rem !important; padding-left: 2rem !important; padding-right: 2rem !important;
    }
    .ag-hero {
        background: #1d5c36; color: #fff; border-radius: 16px;
        padding: 32px 28px; text-align: center; margin-bottom: 28px;
    }
    .ag-hero h1 { color: #fff; margin: 0 0 6px 0; font-size: 2.1rem; }
    .ag-hero p  { color: #d4e6d9; margin: 0; font-size: 1.05rem; }
    .ag-card {
        background: #f5f9f4; border: 1px solid #d8e5da; border-top: 5px solid #e9b632;
        border-radius: 14px; padding: 22px 22px 8px 22px; min-height: 250px;
    }
    .ag-card h2 { margin: 0 0 8px 0; font-size: 1.45rem; color: #1d5c36; }
    .ag-card ul { padding-left: 1.1rem; margin: 0; color: #333; }
    .ag-card li { margin: 5px 0; }
    div.stButton > button {
        width: 100%; min-height: 48px; font-weight: 600; border-radius: 10px;
        background: #1d5c36; color: #fff; border: none;
    }
    div.stButton > button:hover { background: #164a2b; color: #fff; }
    div.stButton > button:disabled { background: #c9d3cb; color: #555; }
</style>
""", unsafe_allow_html=True)

# HERO
st.markdown("""
<div class="ag-hero">
    <h1>🌱 Leaving Certificate Agricultural Science</h1>
    <p>Exam-style practice for Higher Level, generated fresh every time.</p>
</div>
""", unsafe_allow_html=True)

st.markdown("### Who are you?")


def go_button(label, page, key):
    """Show a button that opens the page, or a disabled 'Coming soon' if not built yet."""
    if os.path.exists(page):
        if st.button(label, key=key):
            st.switch_page(page)
    else:
        st.button("Coming soon", key=key, disabled=True)


col1, col2 = st.columns(2, gap="large")

with col1:
    st.markdown("""
    <div class="ag-card">
        <h2>👩‍🏫 For Teachers</h2>
        <ul>
            <li>Generate a worksheet and email it</li>
            <li>Fill in the blanks (PDF)</li>
            <li>Crossword (PDF)</li>
            <li>True or False (PDF)</li>
        </ul>
        <p style="color:#666;font-size:0.9rem;margin-top:12px;">Printable, with answer keys.</p>
    </div>
    """, unsafe_allow_html=True)
    go_button("Teacher tools →", TEACHERS_PAGE, "go_teachers")

with col2:
    st.markdown("""
    <div class="ag-card">
        <h2>🎓 For Students</h2>
        <ul>
            <li>Interactive fill in the blanks</li>
            <li>Interactive True or False</li>
            <li>Interactive crossword</li>
        </ul>
        <p style="color:#666;font-size:0.9rem;margin-top:12px;">Instant marking as you go.</p>
    </div>
    """, unsafe_allow_html=True)
    go_button("Start practising →", STUDENTS_PAGE, "go_students")

st.markdown("---")
st.caption("Original practice material in the style of the LC Higher Level paper. "
           "Not affiliated with the State Examinations Commission.")
