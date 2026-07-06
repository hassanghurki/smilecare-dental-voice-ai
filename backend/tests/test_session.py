import pytest
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, ToolMessage
from agent.state import DentalCallState
from utils.session import serialize_state, deserialize_state

def test_serialize_and_deserialize_state():
    original_state: DentalCallState = {
        "call_sid": "call_123",
        "call_log_id": "log_456",
        "patient_id": "pat_789",
        "is_new_patient": True,
        "verified": False,
        "active_agent": "scheduling",
        "messages": [
            SystemMessage(content="You are an AI assistant"),
            HumanMessage(content="Hello"),
            AIMessage(content="Hi there"),
            ToolMessage(content="Result", tool_call_id="call_abc")
        ],
        "subagent_messages": [
            SystemMessage(content="Subagent context")
        ],
        "last_action_result": {"status": "success"},
        "error": None
    }

    serialized = serialize_state(original_state)
    
    assert "messages" in serialized
    assert isinstance(serialized["messages"], list)
    assert len(serialized["messages"]) == 4

    # Now deserialize
    deserialized = deserialize_state(serialized)

    assert deserialized["call_sid"] == "call_123"
    assert deserialized["patient_id"] == "pat_789"
    assert deserialized["active_agent"] == "scheduling"
    
    # Check messages
    assert len(deserialized["messages"]) == 4
    assert isinstance(deserialized["messages"][0], SystemMessage)
    assert deserialized["messages"][0].content == "You are an AI assistant"
    assert isinstance(deserialized["messages"][1], HumanMessage)
    assert deserialized["messages"][1].content == "Hello"
    assert isinstance(deserialized["messages"][2], AIMessage)
    assert deserialized["messages"][2].content == "Hi there"
    assert isinstance(deserialized["messages"][3], ToolMessage)
    assert deserialized["messages"][3].tool_call_id == "call_abc"

    # Check subagent messages
    assert len(deserialized["subagent_messages"]) == 1
    assert isinstance(deserialized["subagent_messages"][0], SystemMessage)
