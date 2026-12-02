"""Asks Claude for Ag Science content and returns it as clean Python dicts.

Every generator returns JSON-shaped data, so the same content can become a
teacher PDF or an interactive student quiz.
"""
import json
import os
import random

import streamlit as st
from anthropic import Anthropic

# Set AG_MODEL in Railway -> Variables to change the model without editing code.
MODEL = os.environ.get("AG_MODEL", "claude-sonnet-5-5")

LUCKY_DIP = "🎲 Lucky dip (mixed topics)"
TOPICS = [
    LUCKY_DIP,
    "Soil science (formation, texture, pH, nutrients)",
    "Soil biology and organic matter",
    "Grassland management",
    "Silage and hay production",
    "Ruminant digestion and nutrition",
    "Dairy production",
    "Beef production",
    "Sheep production",
    "Pig production",
    "Animal genetics and breeding",
    "Animal health and welfare",
    "Plant physiology and photosynthesis",
    "Cereal production (barley, wheat, oats)",
    "Potato production",
    "Crop protection (weeds, pests, diseases)",
    "Farm environment, water quality and Nitrates Regulations",
    "Sustainability, climate and greenhouse gases",
    "Forestry and hedgerows",
    "Farm safety",
]

SYSTEM = (
    "You are an experienced Irish Leaving Certificate Higher Level Agricultural Science "
    "teacher and examiner. Write accurate content that matches the current LC Agricultural "
    "Science specification, uses Irish farming context and terminology (Teagasc practice, "
    "kg DM/ha, Nitrates Regulations, EBI, etc.) and the tone of the State exam papers. "
    "Use plain text only: no Markdown, no LaTeX, no dollar signs."
)


@st.cache_resource
def _client():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        st.error("ANTHROPIC_API_KEY is not set. Add it in Railway → Variables.")
        st.stop()
    return Anthropic(api_key=key)


def _topic_text(topic):
    if topic == LUCKY_DIP:
        picks = random.sample(TOPICS[1:], 3)
        return "a mix of these LC Agricultural Science topics: " + "; ".join(picks)
    return f"the LC Agricultural Science topic: {topic}"


def _ask_json(prompt, max_tokens=3500):
    msg = _client().messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(getattr(b, "text", "") for b in msg.content)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("The reply didn't contain any questions. Please try again.")
    return json.loads(text[start:end + 1])


# ---------------------------------------------------------------- TRUE / FALSE
def generate_true_false(topic, n=10):
    prompt = f"""Write {n} True/False statements on {_topic_text(topic)}, at Higher Level standard.

Rules:
- Roughly half true and half false, in a random order.
- Each false statement must be plausible and contain ONE specific factual error, ideally a
  common student misconception (wrong organ, wrong number, reversed cause and effect).
- No trick wording, and avoid giveaway words like "always" and "never".
- One sentence per statement. Cover different sub-topics.
- The explanation is 1-2 sentences. For a false statement, give the correct fact.

Return ONLY this JSON, nothing else:
{{"title": "short title for the sheet",
  "statements": [{{"statement": "...", "answer": true, "explanation": "..."}}]}}"""
    data = _ask_json(prompt)
    items = []
    for s in data.get("statements", []):
        ans = s.get("answer")
        if isinstance(ans, str):
            ans = ans.strip().lower() in ("true", "t", "yes")
        if s.get("statement"):
            items.append({"statement": s["statement"].strip(), "answer": bool(ans),
                          "explanation": (s.get("explanation") or "").strip()})
    if not items:
        raise ValueError("No statements came back. Please try again.")
    return {"title": data.get("title") or "True or False", "statements": items}


# ----------------------------------------------------------- FILL IN BLANKS
def generate_fill_blanks(topic, n=8):
    prompt = f"""Write a fill-in-the-blanks revision passage on {_topic_text(topic)}, at Higher Level standard.

Rules:
- 6 to 10 connected sentences, like a revision note (see the example style below).
- Exactly {n} blanks. Mark them in the passage as [1], [2], [3] ... in order.
- Each blank is one key term of 1-3 words that a student must know (an organ, process,
  nutrient, breed, value, etc.). It must be clear from the science, not just the grammar.
- Do not use the same answer twice.
- "accept" lists other answers that should be marked correct (synonyms, spellings). It can be empty.

Example style: "The [1] is honeycomb shaped and is responsible for [2] food back to the mouth
for further chewing."

Return ONLY this JSON, nothing else:
{{"title": "short title",
  "passage": "text containing [1] ... [{n}]",
  "answers": [{{"n": 1, "answer": "reticulum", "accept": []}}]}}"""
    data = _ask_json(prompt)
    passage = data.get("passage", "")
    answers = []
    for a in data.get("answers", []):
        try:
            num = int(a.get("n"))
        except (TypeError, ValueError):
            continue
        if f"[{num}]" in passage and a.get("answer"):
            answers.append({"n": num, "answer": str(a["answer"]).strip(),
                            "accept": [str(x).strip() for x in (a.get("accept") or [])]})
    answers.sort(key=lambda a: a["n"])
    if not passage or not answers:
        raise ValueError("The passage didn't come back properly. Please try again.")
    return {"title": data.get("title") or "Fill in the blanks", "passage": passage, "answers": answers}
