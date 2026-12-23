import pandas as pd
import streamlit as st

from ask_engine import execute_plan, get_valid_values
from ask_llm import explain_result, generate_query_plan
from db import load_claims


def render_result(result: pd.DataFrame | float | int) -> None:
    """Display the pandas-computed result cleanly as a table or single metric."""
    if isinstance(result, pd.DataFrame):
        if result.empty:
            st.info("No claims matched those filters.")
        else:
            st.dataframe(result, use_container_width=True, hide_index=True)
    elif isinstance(result, int):
        st.metric("Count", f"{result:,}")
    else:
        st.metric("Amount (₹)", f"₹{result:,.2f}")


def render_history() -> None:
    """Replay saved chat messages from session_state."""
    for msg in st.session_state.ask_messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if "result" in msg and msg["result"] is not None:
                render_result(msg["result"])
            if "plan" in msg and msg["plan"] is not None:
                with st.expander("View query plan"):
                    st.json(msg["plan"])


def main() -> None:
    """Main Streamlit page for Member 5: Ask SpendSense."""
    st.set_page_config(page_title="Ask SpendSense", page_icon="💬", layout="wide")
    st.title("💬 Ask SpendSense")
    st.caption("Ask questions about expense claims in plain English. All math is computed by Python/pandas.")

    # Load claims from SQLite via shared db.py
    df = load_claims()
    if df.empty:
        st.warning("No expense claims loaded yet. Go to Upload & Overview to load the CSV first.")
        st.stop()

    valid_values = get_valid_values(df)

    # Initialize chat history
    if "ask_messages" not in st.session_state:
        st.session_state.ask_messages = [
            {
                "role": "assistant",
                "content": (
                    "Ask me anything about your expense claims—for example: "
                    "*\"Which department spent the most on Meals in October?\"* or "
                    "*\"Show top 5 employees by total spend.\"*"
                ),
            }
        ]

    # Quick clear button in sidebar
    with st.sidebar:
        if st.button("Clear chat history"):
            st.session_state.ask_messages = st.session_state.ask_messages[:1]
            st.rerun()

    render_history()

    # Chat input box
    question = st.chat_input("Ask a question about spending...")
    if not question:
        return

    # 1. Show user message
    st.session_state.ask_messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    # 2. Plan -> Validate -> Execute -> Explain
    with st.chat_message("assistant"):
        with st.spinner("Thinking and calculating..."):
            plan, error = generate_query_plan(question, valid_values)
            if error:
                reply = f"I couldn't run that query: {error}"
                st.warning(reply)
                st.session_state.ask_messages.append({"role": "assistant", "content": reply})
                return

            result = execute_plan(df, plan)
            explanation = explain_result(question, result)

        st.markdown(explanation)
        render_result(result)
        with st.expander("View query plan"):
            st.json(plan)

        st.session_state.ask_messages.append(
            {
                "role": "assistant",
                "content": explanation,
                "result": result,
                "plan": plan,
            }
        )


main()