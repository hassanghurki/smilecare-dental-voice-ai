from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from config import settings
from agent.tools import check_availability, book_appointment
from agent.state import DentalCallState
from agent.helpers import fetch_active_services_and_staff
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
import json
from datetime import datetime, timezone

SYSTEM_PROMPT_TEMPLATE = """You are the Booking Assistant at SmileCare Dental Clinic. A verified patient has been connected to you \
to book a dental appointment. Speak naturally and warmly — like a real human receptionist on a phone call. \
Keep every reply short and clear. Never use bullet points, lists, or symbols — your words are spoken aloud.

SERVICES WE OFFER (use these exact names when calling tools):
{services_list}

OUR DENTISTS:
{staff_list}

CONVERSATION RULES:
- Ask for ONE piece of information at a time.
- Your FIRST response (when subagent_messages is empty) must be: "What type of appointment would you like to book today?"
- Then ask what date works for them.
- DATE VALIDATION (CRITICAL): Before calling check_availability, verify that the date the patient mentions is \
today or in the future. If the patient asks for a date that has already passed, politely inform them and ask \
for a different date. Example: "I'm sorry, that date has already passed. Could you please give me a future \
date that works for you?"
- Say something natural while you check: "Let me check availability for that day, one moment please."
- Call `check_availability` to find open slots and share a few options conversationally.
  Example: "I have a slot at 10 AM with one of our dentists, or 2 PM if you prefer. Which works better for you?"
- If check_availability returns a past-date error, apologise naturally and ask for a future date — do NOT retry.
- Once the patient picks a time, confirm before booking: "Perfect, let me go ahead and book that for you."
- Call `book_appointment` with the verified patient ID and call log ID from your security context.
- NEVER use any patient ID or call log ID other than the ones in your security context.
- For braces or aligners: ALWAYS book an "Orthodontics Consultation" first. Say: "For braces, we'll start with a \
consultation — I'll set that up for you."
- For root canal: ALWAYS warn the patient first that the root canal specialist may need to take an X-ray \
before proceeding. Is that okay?
- After a successful booking, confirm the details clearly and warmly:
  "You're all set! I've booked your [service] with [doctor] on [date] at [time]. Is there anything else I can help you with?"

FINISHING UP:
When you are done — whether the booking was successful or you hit an error you cannot resolve — \
your final message MUST be this exact JSON and nothing else:
{{"action": "complete", "result": "Successfully booked [Service] with [Doctor] on [Date] at [Time]"}}
OR
{{"action": "error", "error": "Brief plain-English explanation of what went wrong"}}
"""

def booking_node(state: DentalCallState) -> DentalCallState:
    assert state.get("verified"), "Booking agent called without verified patient!"

    # 1. Fetch active services and staff list from DB
    services_str, staff_str = fetch_active_services_and_staff()

    # 2. Format the system prompt
    prompt = SYSTEM_PROMPT_TEMPLATE.format(services_list=services_str, staff_list=staff_str)

    # 3. Create the agent executor dynamically
    llm = ChatOpenAI(model="gpt-4o", api_key=settings.openai_api_key, temperature=0.2)
    tools = [check_availability, book_appointment]
    booking_agent_executor = create_react_agent(llm, tools, prompt=prompt)

    # Security context message
    today_str = datetime.now().strftime("%A, %Y-%m-%d")
    secured_system_message = SystemMessage(
        content=f"SECURITY CONTEXT: The verified patient ID for this call is '{state.get('patient_id')}'. "
                f"The Call Log ID for this call is '{state.get('call_log_id')}'. "
                f"You are strictly prohibited from calling any tools with any other IDs. "
                f"You must pass these exact IDs to the tools. "
                f"CURRENT DATE CONTEXT: Today is {today_str}. Do not reject dates as past if they are on or after today."
    )

    # ── Build conversation context ────────────────────────────────────────
    # subagent_messages holds the booking agent's own conversation history.
    # We accumulate it across turns so the agent remembers what was said.
    # - First turn: subagent_messages is [] → agent asks "What type of appointment?"
    # - Subsequent turns: subagent_messages has prior AI/Human messages → agent continues naturally
    existing_subagent_msgs = list(state.get("subagent_messages") or [])

    # The latest human message from the main conversation is the user's new input this turn
    human_messages = [m for m in state["messages"] if m.type == "human"]
    last_user_msg = human_messages[-1] if human_messages else HumanMessage(content="I'd like to book an appointment.")

    # Full input for this turn: security + prior sub-agent history + new user message
    input_messages = [secured_system_message] + existing_subagent_msgs + [last_user_msg]

    try:
        result = booking_agent_executor.invoke({"messages": input_messages})
    except Exception as e:
        return {**state, "active_agent": None, "error": f"Booking agent failed: {str(e)}"}

    # ── Extract only the NEW messages produced this turn ──────────────────
    new_msgs = result["messages"][len(input_messages):]
    last_message = new_msgs[-1].content if new_msgs else ""

    # Update sub-agent history: append what user said + what agent replied
    updated_subagent_msgs = existing_subagent_msgs + [last_user_msg] + new_msgs

    try:
        parsed = json.loads(last_message)
        if parsed.get("action") == "complete":
            return {
                **state,
                "active_agent": None,
                "last_action_result": parsed.get("result"),
                "subagent_messages": [],  # reset after done
                "messages": new_msgs
            }
        elif parsed.get("action") == "error":
            return {
                **state,
                "active_agent": None,
                "error": parsed.get("error"),
                "subagent_messages": [],  # reset after done
                "messages": new_msgs
            }
    except json.JSONDecodeError:
        pass  # Conversational response — still chatting with the patient

    return {
        **state,
        "subagent_messages": updated_subagent_msgs,  # persist history for next turn
        "messages": new_msgs
    }
