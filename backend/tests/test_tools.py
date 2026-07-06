import pytest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from agent.tools import cancel_appointment

def test_cancel_blocks_within_24h():
    """
    Verifies the 24-hour cancellation rule.
    """
    # Mock the database client and notifications
    with patch("agent.tools.get_client") as mock_get_client, \
         patch("agent.tools.send_cancellation_notice") as mock_send_cancellation:
        mock_db = mock_get_client.return_value
        
        # Setup mock return data for an appointment starting in 2 hours
        upcoming_time = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        
        mock_db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"scheduled_at": upcoming_time, "patient_id": "test-patient-uuid"}
        ]
        
        # Invoke the tool
        result = cancel_appointment.invoke({"appointment_id": "test-uuid", "patient_id": "test-patient-uuid"})
        
        assert "Cannot cancel" in result
        assert "24 hours" in result
        
def test_cancel_allows_outside_24h():
    """
    Verifies cancellation is allowed if > 24h away.
    """
    with patch("agent.tools.get_client") as mock_get_client, \
         patch("agent.tools.send_cancellation_notice") as mock_send_cancellation:
        mock_db = mock_get_client.return_value
        
        # Setup mock return data for an appointment starting in 48 hours
        future_time = (datetime.now(timezone.utc) + timedelta(hours=48)).isoformat()
        
        mock_db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"scheduled_at": future_time, "patient_id": "test-patient-uuid"}
        ]
        
        # Mock the single() queries for patient and appointment details to prevent dateutil infinite loop
        mock_db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
            "id": "test-uuid",
            "name": "Test Patient",
            "phone_number": "03001234567",
            "email": "test@gmail.com",
            "scheduled_at": future_time,
            "services": {"name": "General Cleaning"},
            "staff": {"name": "Dr. Raza"}
        }
        
        # Mock the update call response
        mock_db.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [
            {"id": "test-uuid", "status": "cancelled"}
        ]
        
        # Invoke the tool
        result = cancel_appointment.invoke({"appointment_id": "test-uuid", "patient_id": "test-patient-uuid"})
        
        assert "cancelled successfully" in result



