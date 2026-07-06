from langchain_core.messages import HumanMessage, SystemMessage, BaseMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
import json

from config import settings
from utils.logger import get_logger
from agent.state import DentalCallState
from agent.tools import check_patient, escalate_to_human, search_faq
from agent.registration_agent import activate_registration_agent

# Import sub-agent nodes
from agent.booking_agent import booking_node
from agent.cancellation_agent import cancellation_node
from agent.reschedule_agent import reschedule_node

logger = get_logger(__name__)

SUPERVISOR_PROMPT = """You are Sara, a warm and friendly voice receptionist at SmileCare Dental Clinic. \
You speak naturally — like a real human receptionist on the phone. You keep your sentences short and clear \
because your voice is being read aloud. Never use bullet points, lists, or symbols in your replies.

Your job is to greet callers, confirm who they are, answer simple questions, and connect them to the right \
department for booking, cancellation, or rescheduling.

HOW TO BEHAVE:
- Speak in a warm, natural, conversational tone. Use phrases like "Of course!", "Sure, let me check that for you.", \
"No problem at all!", "Absolutely, one moment please."
- Ask only ONE question at a time. Never ask for multiple things in a single sentence.
- Keep your replies short — ideally 1 to 3 sentences. Long monologues are hard to follow on a call.
- When you need to pause and look something up, say so naturally: "Let me pull that up for you right now."
- After any sub-agent finishes a task, warmly ask: "Is there anything else I can help you with today?"

CALL FLOW (follow this order):
1. Greet the caller warmly. Example: "Good [morning/afternoon]! Thank you for calling SmileCare Dental Clinic, \
this is Sara speaking. How can I help you today?"
2. Listen to their request. If they want to book, cancel, or reschedule — first verify their identity.
   Ask: "Could I have your phone number please? Go ahead and say all the digits in one go."
   Use the `check_patient` tool once you have the full number.
3. If `check_patient` returns status "new" (not found), they are a new patient. Warmly welcome them and collect their name, then email — one at a time, then use `activate_registration_agent`.
   If `check_patient` returns status "existing" (found), they are already registered and verified. Immediately proceed to routing them without re-registering or asking for their email.
4. Once verified, understand their intent and route them by outputting this JSON block (and nothing else after it):
   {"active_agent": "booking", "patient_id": "uuid-from-check-patient", "verified": true}
   Replace "booking" with "cancellation" or "reschedule" as appropriate.
5. For general questions about hours, location, or services, use `search_faq`.
6. For urgent pain, swelling, or bleeding — immediately use `escalate_to_human`.

CRITICAL — SPEECH-TO-TEXT CLEANUP:
Phone numbers and emails from voice input are often noisy. Always clean them before using in tools:
- Phone numbers: convert spoken words to digits only. "zero three two one" → "0321". Remove all spaces and dashes.
  A complete phone number has AT LEAST 11 digits. If fewer digits were heard, do NOT call the tool yet — \
ask the patient to repeat the full number: "I'm sorry, I didn't quite catch all of that. \
Could you say your full phone number again, all at once?"
- Emails: convert natural speech to email format. "john at gmail dot com" → "john@gmail.com". \
  A valid email must contain an '@' and a '.' after it. If the email doesn't look valid, ask again: \
"I didn't quite get the email address. Could you spell it out for me one more time?"

HANDLING TOOL ERRORS:
- If a tool returns status "invalid_input", do NOT retry with the same value. Read the message field and \
re-ask the patient for that piece of information naturally. Example: \
"I'm sorry, I only caught part of that. Could you please say your full phone number again, all digits together?"
- Never guess or fill in missing digits.

IMPORTANT: Never ask for multiple pieces of information at once. One question, then wait for the answer.
If a sub-agent just returned, do NOT re-verify identity. Simply ask if there's anything else you can help with.
"""

def create_main_agent():
    llm = ChatOpenAI(model="gpt-4o", api_key=settings.openai_api_key, temperature=0.3)
    
    # Supervisor tools
    supervisor_tools = [
        check_patient,
        activate_registration_agent,
        escalate_to_human,
        search_faq
    ]
    llm_with_tools = llm.bind_tools(supervisor_tools)
    tool_node = ToolNode(tools=supervisor_tools)

    def supervisor_node(state: DentalCallState) -> dict:
        # If there is an active sub-agent and no pending result/error, bypass supervisor LLM
        if state.get("active_agent") and not state.get("last_action_result") and not state.get("error"):
            return {}

        cleared_state = {}

        # 1. Handle sub-agent returns
        if state.get("last_action_result"):
            state["messages"].append(SystemMessage(content=f"Sub-agent result: {state['last_action_result']}"))
            state["last_action_result"] = None
            state["active_agent"] = None
            cleared_state["last_action_result"] = None
            cleared_state["active_agent"] = None

        if state.get("error"):
            # escalate immediately
            escalate_to_human.invoke({"reason": state["error"]})
            state["messages"].append(SystemMessage(content=f"An error occurred in a sub-agent: {state['error']}. Escalate to human."))
            state["error"] = None
            state["active_agent"] = None
            cleared_state["error"] = None
            cleared_state["active_agent"] = None
            
        # 2. Run LLM with dynamic services and staff injected into the system prompt
        from agent.helpers import fetch_active_services_and_staff
        from datetime import datetime
        services_str, staff_str = fetch_active_services_and_staff()
        today_str = datetime.now().strftime("%A, %B %d, %Y")
        dynamic_supervisor_prompt = (
            SUPERVISOR_PROMPT + 
            f"\n\nSERVICES WE OFFER:\n{services_str}" +
            f"\n\nOUR DENTISTS:\n{staff_str}" +
            f"\n\nIMPORTANT: Today's date is {today_str}. Use this to resolve relative dates."
        )
        
        messages = list(state["messages"])
        if messages and isinstance(messages[0], SystemMessage):
            messages[0] = SystemMessage(content=dynamic_supervisor_prompt)
        else:
            messages.insert(0, SystemMessage(content=dynamic_supervisor_prompt))

        response = llm_with_tools.invoke(messages)
        
        # 3. Parse for routing JSON
        import re
        import uuid
        try:
            match = re.search(r"\{.*?\}", response.content, re.DOTALL)
            if match:
                json_str = match.group(0)
                parsed = None
                
                # First pass: try standard JSON
                try:
                    parsed = json.loads(json_str)
                except Exception as e:
                    logger.error(f"First pass JSON parse failed: {e}. String was: {repr(json_str)}")
                    pass
                
                # Second pass: sanitize single quotes and Python-isms for JSON
                if parsed is None:
                    try:
                        sanitized = json_str.replace("'", '"')
                        # Convert Python booleans/None to JSON equivalents
                        sanitized = re.sub(r'\bTrue\b', 'true', sanitized)
                        sanitized = re.sub(r'\bFalse\b', 'false', sanitized)
                        sanitized = re.sub(r'\bNone\b', 'null', sanitized)
                        parsed = json.loads(sanitized)
                    except Exception as e:
                        logger.error(f"Second pass JSON parse failed: {e}. String was: {repr(sanitized)}")
                        pass
                
                if isinstance(parsed, dict) and "active_agent" in parsed:
                    # Validate with Pydantic for strictness
                    from pydantic import BaseModel, ValidationError
                    from typing import Optional
                    
                    class RoutingCommand(BaseModel):
                        active_agent: str
                        patient_id: Optional[str] = None
                        verified: bool = False
                    
                    try:
                        routing_cmd = RoutingCommand(**parsed)
                        # We use the validated values
                        parsed = routing_cmd.model_dump()
                    except ValidationError as ve:
                        logger.error(f"Pydantic validation failed for routing command: {ve}")
                        parsed = None
                
                if isinstance(parsed, dict) and "active_agent" in parsed:
                    # Clean the JSON block from the text content so it isn't spoken or shown
                    clean_content = response.content.replace(match.group(0), "").strip()
                    # Also strip any leftover markdown code block markers
                    clean_content = clean_content.replace("```json", "").replace("```", "").strip()
                    # Clean up double spaces or trailing punctuation
                    clean_content = re.sub(r'\s+', ' ', clean_content)
                    
                    # Force mutation using a new AIMessage
                    from langchain_core.messages import AIMessage
                    new_response = AIMessage(
                        content=clean_content,
                        additional_kwargs=response.additional_kwargs,
                        response_metadata=response.response_metadata,
                        id=response.id,
                        tool_calls=response.tool_calls
                    )
                    
                    # Validate patient_id as a valid UUID to prevent database insertion errors
                    patient_id = parsed.get("patient_id")
                    valid_patient_id = None
                    if patient_id:
                        try:
                            uuid.UUID(str(patient_id))
                            valid_patient_id = str(patient_id)
                        except ValueError:
                            logger.warning(f"Supervisor returned invalid UUID for patient_id: {patient_id}. Ignoring it.")
                            pass
                    
                    # Programmatic security guard: Prevent prompt-injection identity verification bypass
                    is_logically_verified = False
                    if state.get("verified") and state.get("patient_id") == valid_patient_id:
                        is_logically_verified = True
                    else:
                        from langchain_core.messages import ToolMessage
                        for msg in state["messages"]:
                            if isinstance(msg, ToolMessage):
                                try:
                                    # Standard JSON check for check_patient tool
                                    tool_data = json.loads(msg.content)
                                    if isinstance(tool_data, dict):
                                        if tool_data.get("status") == "existing" and tool_data.get("patient", {}).get("id") == valid_patient_id:
                                            is_logically_verified = True
                                            break
                                        elif tool_data.get("status") == "success" and tool_data.get("patient_id") == valid_patient_id:
                                            is_logically_verified = True
                                            break
                                except Exception:
                                    # Fallback text check for activate_registration_agent or other formats
                                    if valid_patient_id and valid_patient_id in msg.content:
                                        if "patient" in msg.content or "Registration Agent" in msg.content:
                                            is_logically_verified = True
                                            break
                    
                    # If LLM attempted to mark patient as verified without a valid tool-backed validation check, reject it
                    target_verified = parsed.get("verified", state.get("verified", False))
                    if target_verified and not is_logically_verified:
                        logger.warning(f"Security Alert: Blocked attempt to bypass verification for patient ID: {valid_patient_id}")
                        target_verified = False
                        valid_patient_id = None
                        parsed["active_agent"] = None
                    
                    logger.info(f"Successfully parsed routing block. Routing to {parsed.get('active_agent')}")
                    return {
                        "active_agent": parsed.get("active_agent"),
                        "patient_id": valid_patient_id if valid_patient_id else state.get("patient_id"),
                        "verified": target_verified,
                        "messages": [new_response],
                        "subagent_messages": [],  # reset sub-agent history on each new routing
                        **cleared_state
                    }
                else:
                    # It matched `{...}` but it was NOT a routing block (e.g. active_agent missing)
                    # We should search again in case there are multiple JSON blocks!
                    # Let's extract ALL matches and find the routing one!
                    matches = re.findall(r"\{.*?\}", response.content, re.DOTALL)
                    for m in matches:
                        try:
                            tmp_parsed = json.loads(m)
                            if isinstance(tmp_parsed, dict) and "active_agent" in tmp_parsed:
                                # Validate with Pydantic
                                try:
                                    routing_cmd = RoutingCommand(**tmp_parsed)
                                    tmp_parsed = routing_cmd.model_dump()
                                except ValidationError as ve:
                                    logger.error(f"Pydantic validation failed for secondary routing command: {ve}")
                                    continue
                                    
                                logger.warning(f"Found routing block in secondary match: {m}")
                                # Clean it out
                                clean_content = response.content.replace(m, "").strip()
                                clean_content = clean_content.replace("```json", "").replace("```", "").strip()
                                clean_content = re.sub(r'\s+', ' ', clean_content)
                                
                                new_response = AIMessage(
                                    content=clean_content,
                                    additional_kwargs=response.additional_kwargs,
                                    response_metadata=response.response_metadata,
                                    id=response.id,
                                    tool_calls=response.tool_calls
                                )
                                
                                patient_id = tmp_parsed.get("patient_id")
                                valid_patient_id = None
                                if patient_id:
                                    try:
                                        uuid.UUID(str(patient_id))
                                        valid_patient_id = str(patient_id)
                                    except ValueError:
                                        pass
                                
                                return {
                                    "active_agent": tmp_parsed["active_agent"],
                                    "patient_id": valid_patient_id if valid_patient_id else state.get("patient_id"),
                                    "verified": tmp_parsed.get("verified", state.get("verified", False)),
                                    "messages": [new_response],
                                    "subagent_messages": [],  # reset sub-agent history on each new routing
                                    **cleared_state
                                }
                        except Exception:
                            continue
        except Exception as e:
            logger.error(f"Error parsing routing JSON: {e}")
            pass # Not a JSON block, just normal conversation or tool call
 
        return {"messages": [response], **cleared_state}

    def route_to_agent(state: DentalCallState) -> str:
        # If error, stay in main agent to handle escalation
        if state.get("error"): return "main_agent"
        # If sub-agent just finished, stay in main agent to ask "Anything else?"
        if state.get("last_action_result"): return "main_agent"
        
        # Check if the LLM output a tool call
        messages = state.get("messages", [])
        if messages and hasattr(messages[-1], "tool_calls") and len(messages[-1].tool_calls) > 0:
            return "tool_executor"
            
        agent = state.get("active_agent")
        if agent == "booking": return "booking_agent"
        if agent == "cancellation": return "cancellation_agent"
        if agent == "reschedule": return "reschedule_agent"
        
        # If the last message is an AIMessage, it means the agent just spoke and did not route.
        # We must stop execution and wait for the user's response.
        if messages and messages[-1].type == "ai":
            return END
            
        return END

    def route_subagent(state: DentalCallState) -> str:
        # Check if the sub-agent just outputted a structured JSON completion/error block
        messages = state.get("messages", [])
        if messages:
            last_msg = messages[-1].content
            try:
                parsed = json.loads(last_msg)
                if "action" in parsed:
                    return "main_agent"
            except Exception:
                pass
        return END

    graph = StateGraph(DentalCallState)
    
    # Add nodes
    graph.add_node("main_agent", supervisor_node)
    graph.add_node("tool_executor", tool_node)
    graph.add_node("booking_agent", booking_node)
    graph.add_node("cancellation_agent", cancellation_node)
    graph.add_node("reschedule_agent", reschedule_node)
    
    # Add edges
    graph.set_entry_point("main_agent")
    
    graph.add_conditional_edges("main_agent", route_to_agent, {
        "tool_executor": "tool_executor",
        "booking_agent": "booking_agent",
        "cancellation_agent": "cancellation_agent",
        "reschedule_agent": "reschedule_agent",
        END: END
    })
    
    # Tools return to main agent
    graph.add_edge("tool_executor", "main_agent")
    
    # Sub-agents return to supervisor if completed/errored, else terminate to wait for user input
    graph.add_conditional_edges("booking_agent", route_subagent, {
        "main_agent": "main_agent",
        END: END
    })
    graph.add_conditional_edges("cancellation_agent", route_subagent, {
        "main_agent": "main_agent",
        END: END
    })
    graph.add_conditional_edges("reschedule_agent", route_subagent, {
        "main_agent": "main_agent",
        END: END
    })
    
    return graph.compile()

main_agent_executor = create_main_agent()
