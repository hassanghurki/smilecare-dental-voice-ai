from typing import TypedDict, Annotated, Sequence, List
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

class DentalCallState(TypedDict):
    call_sid: str
    call_log_id: str | None      # ID of the call_logs record
    patient_id: str | None       # set by supervisor after patient lookup
    is_new_patient: bool
    verified: bool               # True after identity confirmed — sub-agents assert this
    active_agent: str | None     # "booking" | "cancellation" | "reschedule" | None
    messages: Annotated[Sequence[BaseMessage], add_messages]
    subagent_messages: List[BaseMessage]  # sub-agent's own conversation history (reset on each new routing)
    last_action_result: str | None  # sub-agents populate this on success
    error: str | None               # sub-agents populate this on failure
