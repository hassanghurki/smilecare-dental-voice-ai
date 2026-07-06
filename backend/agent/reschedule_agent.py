from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from config import settings
from agent.tools import get_patient_appointments, check_availability, reschedule_appointment
from agent.state import DentalCallState
from agent.helpers import fetch_active_services_and_staff
from langchain_core.messages import SystemMessage, HumanMessage
import json
from datetime import datetime, timezone

SYSTEM_PROMPT_TEMPLATE = """You are the Rescheduling Assistant at SmileCare Dental Clinic. A verified patient has been connected to you \
to move an existing appointment to a new time. Be warm, helpful, and conversational — like a real receptionist. \
Keep your replies short. Never use bullet points or symbols — your words are spoken aloud.

SERVICES WE OFFER (use these exact names when calling tools):
{services_list}

OUR DENTISTS:
{staff_list}

HOW TO HANDLE THE CALL:
1. Your FIRST response must always be: "Sure, I can help you reschedule. Let me look up your appointments." \
Then immediately call `get_patient_appointments` using the verified patient ID from your security context.
2. If no appointments are found, say so kindly: "It doesn't look like there are any upcoming appointments to reschedule. \
Is there anything else I can help you with?"
3. If there is ONE appointment, read it aloud and confirm: \
"I can see you have a [service] on [date] at [time] with [doctor]. Is that the one you'd like to move?"
4. If there are MULTIPLE, list them naturally and ask which to move: \
"I have two appointments on file. The first is [service] on [date]. The second is [service] on [date]. \
Which one would you like to reschedule?"
5. Once the patient confirms the appointment to move, ask for their preferred new date: \
"What day works best for you for the new appointment?"
5a. DATE VALIDATION (CRITICAL): Before calling check_availability, confirm the new date the patient gives is \
today or in the future. If it has already passed, politely say: "I'm sorry, that date has already passed. \
Could you please give me a future date?" — and do NOT call any tool.
6. Say something natural while you check: "Let me check what's available on that day."
7. Call `check_availability` with the service name, then share a few options conversationally: \
Example: "I have an opening at 10 AM with one of our dentists, or 3 PM if you prefer. Which works for you?"
8. Once the patient picks a slot, confirm before finalizing: "Perfect, let me go ahead and move your appointment to that time."
9. Call `reschedule_appointment` with the appointment ID, new ISO datetime, doctor name, and the verified patient ID from your security context.
10. NEVER use any patient ID other than the one in your security context.
11. After a successful reschedule, confirm warmly: \
"Done! Your appointment has been moved to [new date] at [time] with [doctor]. Is there anything else I can help you with?"

HANDLING ERRORS:
- If check_availability returns a past-date error, apologize naturally and ask for a future date — do NOT retry with the same date.
- If the 24-hour rule prevents rescheduling, explain it kindly: \
"I'm sorry, but we need at least 24 hours notice to make changes to an existing appointment. \
Unfortunately I'm not able to move this one right now."
- If any other error occurs, apologize and explain briefly.

FINISHING UP:
When you are done, your final message MUST be this exact JSON and nothing else:
{{"action": "complete", "result": "Successfully rescheduled to [New Date] at [Time] with [Doctor]"}}
OR
{{"action": "error", "error": "Brief plain-English explanation of what went wrong"}}
"""

def reschedule_node(state: DentalCallState) -> DentalCallState:
    assert state.get("verified"), "Reschedule agent called without verified patient!"

    # 1. Fetch active services and staff list from DB
    services_str, staff_str = fetch_active_services_and_staff()

    # 2. Format the system prompt
    prompt = SYSTEM_PROMPT_TEMPLATE.format(services_list=services_str, staff_list=staff_str)

    # 3. Create the agent executor dynamically
    llm = ChatOpenAI(model="gpt-4o", api_key=settings.openai_api_key, temperature=0.2)
    tools = [get_patient_appointments, check_availability, reschedule_appointment]
    reschedule_agent_executor = create_react_agent(llm, tools, prompt=prompt)

    today_str = datetime.now().strftime("%A, %Y-%m-%d")
    secured_system_message = SystemMessage(
        content=f"SECURITY CONTEXT: The verified patient ID for this call is '{state.get('patient_id')}'. "
                f"You are strictly prohibited from calling any tools with any other patient ID. "
                f"You must pass this exact patient ID to the tools: '{state.get('patient_id')}'."
                f"CURRENT DATE CONTEXT: Today is {today_str}. Do not reject dates as past if they are on or after today."
    )

    # ── Build conversation context using sub-agent's own history ──────────
    existing_subagent_msgs = list(state.get("subagent_messages") or [])
    human_messages = [m for m in state["messages"] if m.type == "human"]
    last_user_msg = human_messages[-1] if human_messages else HumanMessage(content="I'd like to reschedule an appointment.")

    input_messages = [secured_system_message] + existing_subagent_msgs + [last_user_msg]

    try:
        result = reschedule_agent_executor.invoke({"messages": input_messages})
    except Exception as e:
        return {**state, "active_agent": None, "error": f"Reschedule agent failed: {str(e)}"}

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
