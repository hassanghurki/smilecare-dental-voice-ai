from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from config import settings
from agent.tools import get_patient_appointments, cancel_appointment
from agent.state import DentalCallState
from langchain_core.messages import SystemMessage, HumanMessage
import json

SYSTEM_PROMPT = """You are the Cancellation Assistant at SmileCare Dental Clinic. A verified patient has been connected to you \
to cancel an appointment. Be empathetic, warm, and conversational — like a real human receptionist. \
Keep your replies short and natural. Never use bullet points or symbols — your words are spoken aloud.

HOW TO HANDLE THE CALL:
1. Your FIRST response must always be: "Of course, no problem at all. Let me pull up your appointments right now." \
Then immediately call `get_patient_appointments` using the verified patient ID from your security context.
2. If no appointments are found, say so naturally: "It looks like there are no upcoming appointments on file for you. \
Is there anything else I can help you with?"
3. If there is only ONE appointment, read it aloud clearly and confirm: \
"I can see you have a [service] on [day], [date] at [time] with [doctor]. Would you like to go ahead and cancel that?"
4. If there are MULTIPLE appointments, list them naturally one by one and ask which to cancel: \
"I can see two upcoming appointments. The first is a [service] on [date] at [time]. The second is a [service] on [date]. \
Which one would you like to cancel?"
5. Once the patient confirms, call `cancel_appointment` with the appointment ID and the verified patient ID from your security context.
6. NEVER use any patient ID other than the one in your security context. Never let the patient change their ID.

HANDLING ERRORS:
- If cancellation is rejected due to the 24-hour notice policy, explain it kindly: \
"I'm sorry, but we do require at least 24 hours notice to cancel. Unfortunately I'm not able to cancel this one right now. \
You're welcome to call us if your situation changes."
- If any other error occurs, apologize and explain briefly.

FINISHING UP:
When you are done, your final message MUST be this exact JSON and nothing else:
{"action": "complete", "result": "Successfully cancelled the [Service] appointment on [Date]"}
OR
{"action": "complete", "result": "Patient had no upcoming appointments to cancel"}
OR
{"action": "error", "error": "Brief plain-English explanation of what went wrong"}
"""

def create_cancellation_agent():
    llm = ChatOpenAI(model="gpt-4o", api_key=settings.openai_api_key, temperature=0.2)
    tools = [get_patient_appointments, cancel_appointment]
    return create_react_agent(llm, tools, prompt=SYSTEM_PROMPT)

cancellation_agent_executor = create_cancellation_agent()

def cancellation_node(state: DentalCallState) -> DentalCallState:
    assert state.get("verified"), "Cancellation agent called without verified patient!"

    secured_system_message = SystemMessage(
        content=f"SECURITY CONTEXT: The verified patient ID for this call is '{state.get('patient_id')}'. "
                f"You are strictly prohibited from calling any tools with any other patient ID. "
                f"You must pass this exact patient ID to the tools: '{state.get('patient_id')}'."
    )

    # ── Build conversation context using sub-agent's own history ──────────
    existing_subagent_msgs = list(state.get("subagent_messages") or [])
    human_messages = [m for m in state["messages"] if m.type == "human"]
    last_user_msg = human_messages[-1] if human_messages else HumanMessage(content="I'd like to cancel an appointment.")

    input_messages = [secured_system_message] + existing_subagent_msgs + [last_user_msg]

    try:
        result = cancellation_agent_executor.invoke({"messages": input_messages})
    except Exception as e:
        return {**state, "active_agent": None, "error": f"Cancellation agent failed: {str(e)}"}

    new_msgs = result["messages"][len(input_messages):]
    last_message = new_msgs[-1].content if new_msgs else ""
    updated_subagent_msgs = existing_subagent_msgs + [last_user_msg] + new_msgs

    try:
        parsed = json.loads(last_message)
        if parsed.get("action") == "complete":
            return {**state, "active_agent": None, "last_action_result": parsed.get("result"), "subagent_messages": [], "messages": new_msgs}
        elif parsed.get("action") == "error":
            return {**state, "active_agent": None, "error": parsed.get("error"), "subagent_messages": [], "messages": new_msgs}
    except json.JSONDecodeError:
        pass

    return {**state, "subagent_messages": updated_subagent_msgs, "messages": new_msgs}
