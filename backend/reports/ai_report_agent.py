import os
from pathlib import Path
from typing import TypedDict, Any

from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from langchain_google_genai import ChatGoogleGenerativeAI


# Load environment variables from backend/.env
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_PATH)


# Define the agent's state
class ReportState(TypedDict):
    session_data: dict[str, Any]
    prompt: str
    report: str


# Initialize Gemini
def get_gemini_model():
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing from .env")

    model_name = os.getenv(
        "GEMINI_MODEL",
        "gemini-3.5-flash-lite"
    )

    return ChatGoogleGenerativeAI(
        model=model_name,
        google_api_key=api_key,
        timeout=45,
        max_retries=3
    )


def prepare_context(state: ReportState):

    session = state["session_data"]

    prompt = f"""
    You are an AI Integrity Report Generator for ExamGuard.

    Your task is to generate a professional, evidence-based
    integrity report from the examination session data below.

    SESSION DATA:
    {session}

    Generate a report containing these sections:

    1. Examination Session Summary
    2. Detected Monitoring Events
    3. Integrity Score Analysis
    4. Risk Level Assessment
    5. Recommendations for Examiner Review

    IMPORTANT INSTRUCTIONS:

    - Use only the information explicitly provided in the session data.
    - Never invent events, timestamps, durations, observations,
      evidence, or student behaviour.
    - Report the integrity score and risk level exactly as supplied.
    - Explain the score using the available penalties and observations.
    - If total_observations is 0, describe face presence count and ratio as
      unavailable; do not describe them as zero-percent presence.
    - Do not claim that video, screen recordings, or other media exist unless
      the supplied session data explicitly lists available media.
    - Base recommendations only on supplied event logs and observations.
    - If no monitoring events are recorded, explicitly state
      that no events were recorded in the available data.
    - Do not interpret the absence of events as proof that
      no irregularities occurred.
    - Do not describe periodic face observations as continuous
      or uninterrupted visual presence.
    - Clearly mark unavailable information as "Unavailable".
    - Do not claim that monitoring anomalies prove cheating.
    - Do not recommend disciplinary action or grade approval.
    - Recommend human examiner review where appropriate.
    - Use professional, neutral, and objective language.
    - Avoid repeating the same information unnecessarily.
    - Format the report with a title, section headings, concise paragraphs,
      and bullets. Do not use horizontal-rule separators.

    The report must distinguish recorded facts from AI-generated
    explanations and recommendations.
    """

    return {"prompt": prompt}



def generate_report(state: ReportState):
    try:
        model = get_gemini_model()

        response = model.invoke(state["prompt"])
        content = response.content

        if isinstance(content, str):
            report_text = content
        elif isinstance(content, list):
            report_text = "\n".join(
                block["text"]
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            )
        else:
            report_text = str(content)

        if not report_text.strip():
            raise ValueError("Gemini returned an empty report.")

        return {"report": report_text}

    except Exception as error:
        raise RuntimeError(
            f"AI report generation failed: {str(error)}"
        ) from error


# Build LangGraph workflow
def build_report_graph():

    workflow = StateGraph(ReportState)

    workflow.add_node("prepare_context", prepare_context)
    workflow.add_node("generate_report", generate_report)

    workflow.add_edge(START, "prepare_context")
    workflow.add_edge("prepare_context", "generate_report")
    workflow.add_edge("generate_report", END)

    return workflow.compile()


# Public function to generate an integrity report
def generate_integrity_report(session_data: dict):

    graph = build_report_graph()

    result = graph.invoke({
        "session_data": session_data,
        "prompt": "",
        "report": ""
    })

    return result["report"]