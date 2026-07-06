from langchain_core.messages import HumanMessage, SystemMessage, BaseMessage
from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from typing import TypedDict, Annotated, Sequence
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from database.client import get_client
from config import settings
from utils.logger import get_logger
import json
import re

logger = get_logger(__name__)

class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], add_messages]

@tool
def register_new_patient(phone_number: str, name: str, email: str) -> str:
    """
    Registers a new patient in the database.
    Required fields: phone_number (at least 11 digits), name, email (valid format).
    """
    # ── Validate phone number ──────────────────────────────────────────
    cleaned_phone = re.sub(r"\D", "", phone_number)
    if len(cleaned_phone) < 11:
        return json.dumps({
            "status": "invalid_input",
            "message": (
                f"Phone number '{phone_number}' only has {len(cleaned_phone)} digit(s). "
                "A valid phone number must have at least 11 digits. "
                "Please ask the patient to repeat their full phone number."
            )
        })

    # ── Validate email format ─────────────────────────────────────────
    # Basic check: must contain exactly one '@' and at least one '.' after it
    email_pattern = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    if not email_pattern.match(email.strip()):
        return json.dumps({
            "status": "invalid_input",
            "message": (
                f"The email address '{email}' does not look valid. "
                "Please ask the patient to spell out their email address again clearly."
            )
        })

    db = get_client()
    try:
        # Check if already exists (safeguard)
        existing = db.table("patients").select("*").eq("phone_number", cleaned_phone).execute()
        if existing.data:
            return json.dumps({"status": "error", "message": "Patient with this phone number already exists."})

        # Insert
        result = db.table("patients").insert({
            "phone_number": cleaned_phone,
            "name": name.strip(),
            "email": email.strip().lower(),
            "is_new_patient": True
        }).execute()

        if result.data:
            return json.dumps({"status": "success", "patient_id": result.data[0]["id"]})
        return json.dumps({"status": "error", "message": "Failed to register patient in DB."})
    except Exception as e:
        logger.error(f"Error registering patient: {e}")
        return json.dumps({"status": "error", "message": str(e)})

def create_registration_agent():
    """
    Creates a simple sub-agent that registers a patient.
    """
    llm = ChatOpenAI(model="gpt-4o", api_key=settings.openai_api_key, temperature=0.2)
    tools = [register_new_patient]
    llm_with_tools = llm.bind_tools(tools)

    def chatbot(state: AgentState):
        return {"messages": [llm_with_tools.invoke(state["messages"])]}

    from langgraph.prebuilt import ToolNode
    tool_node = ToolNode(tools=tools)

    def route_tools(state: AgentState):
        if isinstance(state, list):
            ai_message = state[-1]
        elif messages := state.get("messages", []):
            ai_message = messages[-1]
        else:
            raise ValueError(f"No messages found in input state to tool_edge: {state}")
        
        if hasattr(ai_message, "tool_calls") and len(ai_message.tool_calls) > 0:
            return "tools"
        return END

    graph_builder = StateGraph(AgentState)
    graph_builder.add_node("chatbot", chatbot)
    graph_builder.add_node("tools", tool_node)
    
    graph_builder.set_entry_point("chatbot")
    graph_builder.add_conditional_edges("chatbot", route_tools, {"tools": "tools", END: END})
    graph_builder.add_edge("tools", "chatbot")

    return graph_builder.compile()

# Sub-agent instance
registration_agent_executor = create_registration_agent()

@tool
def activate_registration_agent(phone_number: str, name: str, email: str) -> str:
    """
    Activates the registration sub-agent to register a new patient.
    Pass the phone number, name, and email gathered from the user.
    """
    system_prompt = SystemMessage(content=(
        "You are a registration assistant at SmileCare Dental Clinic. Your job is to register a new patient "
        "by calling the `register_new_patient` tool with the provided details. "
        "After the tool runs, respond warmly. If successful, say something like: "
        "'Welcome to SmileCare! You are now registered in our system.' "
        "If it fails, apologize briefly and explain the issue. "
        "Keep your response short — it will be spoken aloud."
    ))
    human_msg = HumanMessage(content=f"Please register the patient: Phone {phone_number}, Name: {name}, Email: {email}.")
    
    try:
        response = registration_agent_executor.invoke({"messages": [system_prompt, human_msg]})
        last_message = response["messages"][-1].content
        
        # Extract the patient ID from the tool message to give to the supervisor
        patient_id = None
        from langchain_core.messages import ToolMessage
        for msg in response["messages"]:
            if isinstance(msg, ToolMessage):
                try:
                    tool_data = json.loads(msg.content)
                    if tool_data.get("status") == "success" and "patient_id" in tool_data:
                        patient_id = tool_data["patient_id"]
                except Exception:
                    pass
                    
        result_str = f"Registration Agent completed: {last_message}"
        if patient_id:
            result_str += f"\n[SYSTEM: Patient successfully registered. The patient_id is {patient_id}. You must use this patient_id and set verified=true when routing to sub-agents.]"
            
        return result_str
    except Exception as e:
        logger.error(f"Error invoking registration agent: {e}")
        return f"Registration agent failed: {str(e)}"
