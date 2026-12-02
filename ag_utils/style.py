"""Shared look for the Ag Science pages (green theme, no sidebar)."""
import streamlit as st

CSS = """
<style>
    section[data-testid="stSidebar"], [data-testid="stSidebarNav"],
    [data-testid="collapsedControl"] { display: none !important; }
    header[data-testid="stHeader"] { display: none; }
    footer { visibility: hidden; }
    div[data-testid="stAppViewBlockContainer"] {
        padding-top: 1.2rem !important; padding-left: 2rem !important; padding-right: 2rem !important;
    }
    .ag-hero {
        background: #1d5c36; color: #fff; border-radius: 16px;
        padding: 24px 24px; text-align: center; margin: 6px 0 18px 0;
    }
    .ag-hero h1 { color: #fff; margin: 0 0 4px 0; font-size: 1.8rem; }
    .ag-hero p  { color: #d4e6d9; margin: 0; }
    .ag-passage {
        background: #f5f9f4; border-left: 5px solid #e9b632; border-radius: 0 12px 12px 0;
        padding: 16px 20px; font-size: 1.08rem; line-height: 1.9; margin-bottom: 14px; color: #18231c;
    }
    .ag-blank { background: #fff3c4; border-radius: 5px; padding: 1px 7px; font-weight: 700; white-space: nowrap; }
    .ag-bank { border: 2px dashed #1d5c36; border-radius: 12px; padding: 10px 14px; margin-bottom: 14px; color: #18231c; }
    .ag-bank span { display: inline-block; background: #fff; border: 1px solid #cfdccf;
        border-radius: 8px; padding: 3px 10px; margin: 4px 6px 4px 0; }
    div.stButton > button, div.stDownloadButton > button, div.stFormSubmitButton > button {
        min-height: 46px; font-weight: 600; border-radius: 10px;
        background: #1d5c36; color: #fff; border: none;
    }
    div.stButton > button:hover, div.stDownloadButton > button:hover,
    div.stFormSubmitButton > button:hover { background: #164a2b; color: #fff; }
</style>
"""


def apply_style():
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title, subtitle):
    st.markdown(f'<div class="ag-hero"><h1>{title}</h1><p>{subtitle}</p></div>',
                unsafe_allow_html=True)
