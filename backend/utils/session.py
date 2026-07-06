import json
from typing import Any
from langchain_core.messages import messages_to_dict, messages_from_dict
from agent.state import DentalCallState
from database.client import get_client
from utils.logger import get_logger

logger = get_logger(__name__)

def serialize_state(state: DentalCallState) -> dict:
    state_dict = dict(state)
    state_dict["messages"] = messages_to_dict(state["messages"])
    if "subagent_messages" in state_dict and state_dict["subagent_messages"]:
        state_dict["subagent_messages"] = messages_to_dict(state_dict["subagent_messages"])
    else:
        state_dict["subagent_messages"] = []
    
    return state_dict

def deserialize_state(data: dict) -> DentalCallState:
    data["messages"] = messages_from_dict(data.get("messages", []))
    if data.get("subagent_messages"):
        data["subagent_messages"] = messages_from_dict(data["subagent_messages"])
    else:
        data["subagent_messages"] = []
    return data

def load_session_from_db(call_sid: str) -> DentalCallState | None:
    if not call_sid:
        return None
    db = get_client()
    try:
        res = db.table("call_logs").select("session_state").eq("twilio_call_sid", call_sid).execute()
        if res.data and res.data[0].get("session_state"):
            return deserialize_state(res.data[0]["session_state"])
    except Exception as e:
        logger.error(f"Failed to load DB session for call_sid {call_sid}: {e}")
    return None

def save_session_to_db(call_log_id: str, state: DentalCallState) -> None:
    if not call_log_id:
        return
    db = get_client()
    try:
        serialized = serialize_state(state)
        db.table("call_logs").update({"session_state": serialized}).eq("id", call_log_id).execute()
    except Exception as e:
        logger.error(f"Failed to save DB session for call_log_id {call_log_id}: {e}")
