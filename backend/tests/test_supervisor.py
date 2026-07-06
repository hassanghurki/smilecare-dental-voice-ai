import pytest
from unittest.mock import patch, MagicMock
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from agent.main_agent import main_agent_executor, DentalCallState

valid_uuid = "d0b5e91d-eb81-424a-b5e1-88f5f1de6ad1"

@pytest.fixture
def initial_state():
    return {
        "call_sid": "CA123",
        "patient_id": valid_uuid,
        "is_new_patient": False,
        "verified": True,
        "active_agent": None,
        "messages": [HumanMessage(content="I want to cancel my appointment")],
        "subagent_messages": [],
        "last_action_result": None,
        "error": None,
    }

def test_supervisor_routes_cancellation(initial_state):
    """
    Verifies that when the LLM detects a cancellation intent, 
    the supervisor node sets the active_agent to 'cancellation'
    and retains the 'verified' flag.
    """
    node_fn = main_agent_executor.nodes["main_agent"].bound
    
    # Mock the LLM's invoke to return the routing JSON
    with patch("langchain_core.runnables.base.RunnableBinding.invoke") as mock_invoke:
        mock_invoke.return_value = AIMessage(
            content=f'{{"active_agent": "cancellation", "patient_id": "{valid_uuid}", "verified": true}}'
        )
        res = node_fn.invoke(initial_state)
        
        assert res["active_agent"] == "cancellation"
        assert res["patient_id"] == valid_uuid
        assert res["verified"] is True
        assert len(res["messages"]) == 1
        assert isinstance(res["messages"][0], AIMessage)
        # Content is stripped of JSON
        assert res["messages"][0].content == ""

def test_supervisor_handles_subagent_return(initial_state):
    """
    Verifies that when a sub-agent returns with a last_action_result,
    the supervisor stays active, appends the result to history,
    and asks 'Anything else?'.
    """
    node_fn = main_agent_executor.nodes["main_agent"].bound
    
    state = initial_state.copy()
    state["active_agent"] = "cancellation"
    state["last_action_result"] = "Successfully cancelled appointment on 2024-10-25"
    
    with patch("langchain_core.runnables.base.RunnableBinding.invoke") as mock_invoke:
        mock_invoke.return_value = AIMessage(content="Is there anything else I can help you with today?")
        res = node_fn.invoke(state)
        
        # Check that result was cleared, active agent reset to None, and messages processed
        assert res["last_action_result"] is None
        assert res["active_agent"] is None
        assert any(
            isinstance(m, SystemMessage) and "Successfully cancelled appointment" in m.content 
            for m in state["messages"]
        )
        assert res["messages"][-1].content == "Is there anything else I can help you with today?"

def test_supervisor_handles_error(initial_state):
    """
    Verifies that when a sub-agent returns with an error,
    the supervisor triggers an escalation and clears the error/active agent.
    """
    node_fn = main_agent_executor.nodes["main_agent"].bound
    
    state = initial_state.copy()
    state["active_agent"] = "booking"
    state["error"] = "No availability found on requested date"
    
    with patch("langchain_core.runnables.base.RunnableBinding.invoke") as mock_invoke:
        mock_invoke.return_value = AIMessage(content="Let me connect you to a human receptionist.")
        
        # Patch the escalate_to_human tool object directly in main_agent module imports
        with patch("agent.main_agent.escalate_to_human") as mock_escalate:
            res = node_fn.invoke(state)
            
            # Verify escalation was called
            mock_escalate.invoke.assert_called_once_with({"reason": "No availability found on requested date"})
            
            # Verify state was cleaned up
            assert res["error"] is None
            assert res["active_agent"] is None
            assert any(
                isinstance(m, SystemMessage) and "Escalate to human" in m.content 
                for m in state["messages"]
            )
            assert res["messages"][-1].content == "Let me connect you to a human receptionist."
