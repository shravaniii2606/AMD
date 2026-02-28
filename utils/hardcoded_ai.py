from __future__ import annotations


def generate_reply(message: str) -> str:
    text = (message or "").strip().lower()

    if not text:
        return "Please type a question so I can help you study."

    if any(word in text for word in ["math", "algebra", "calculus", "equation"]):
        return "For math: identify what is given, what is required, then solve step by step. Share the exact question and I will guide you."

    if any(word in text for word in ["physics", "force", "motion", "energy"]):
        return "For physics: list known values, choose the correct formula, keep units consistent, and verify the final answer is realistic."

    if any(word in text for word in ["chemistry", "reaction", "mole", "periodic"]):
        return "For chemistry: balance equations first, convert quantities to moles, then apply stoichiometry carefully."

    if any(word in text for word in ["history", "essay", "long answer", "theory"]):
        return "For theory answers: start with a short intro, write key points with examples, then close with a concise conclusion."

    if any(word in text for word in ["plan", "schedule", "timetable", "routine"]):
        return "Use a 45-10 routine: 45 minutes focused study and 10 minutes break. Repeat 3-4 cycles and review weak areas."

    return "I can help with concepts, revision, notes, and study planning. Ask subject-wise: math, physics, chemistry, history, or timetable."
