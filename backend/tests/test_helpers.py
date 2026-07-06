import pytest
from unittest.mock import patch, MagicMock
from agent.helpers import fetch_active_services_and_staff

def test_fetch_active_services_and_staff_fallback():
    """
    Verifies that when database connection fails or tables don't exist,
    the helper returns the fallback static lists instead of crashing.
    """
    with patch("agent.helpers.get_client", side_effect=Exception("Database down")):
        services_str, staff_str = fetch_active_services_and_staff()
        
        assert "General Checkup & Cleaning" in services_str
        assert "Dr. Sara Ahmed" in staff_str

def test_fetch_active_services_and_staff_success():
    """
    Verifies that when database queries succeed, it returns the formatted lists correctly.
    """
    mock_staff_data = [
        {"name": "Dr. Raza", "title": "Dr.", "specialization": "general"},
        {"name": "Dr. Khan", "title": "Dr.", "specialization": "orthodontics"},
    ]
    mock_services_data = [
        {"name": "Cleaning", "duration_minutes": 30, "specialist_only": None},
        {"name": "Braces Treatment", "duration_minutes": 60, "specialist_only": "orthodontics"},
    ]
    
    with patch("agent.helpers.get_client") as mock_get_client:
        mock_db = mock_get_client.return_value
        
        def mock_table(table_name):
            mock_query = MagicMock()
            mock_select = mock_query.select.return_value
            mock_eq = mock_select.eq.return_value
            
            mock_execute = MagicMock()
            mock_eq.execute.return_value = mock_execute
            
            if table_name == "staff":
                mock_execute.data = mock_staff_data
            elif table_name == "services":
                mock_execute.data = mock_services_data
            return mock_query
            
        mock_db.table.side_effect = mock_table
        
        services_str, staff_str = fetch_active_services_and_staff()
        
        assert "Cleaning" in services_str
        assert "Braces Treatment" in services_str
        assert "with Dr. Khan only" in services_str
        assert "Dr. Raza — General dentistry" in staff_str
        assert "Dr. Khan — Orthodontics specialist" in staff_str

def test_fetch_active_services_and_staff_cache():
    """
    Verifies that the helper resolves values directly from the in-memory cache
    if the TTL has not expired, without making any database queries.
    """
    import time
    from agent.helpers import _cache
    
    # Pre-populate cache
    _cache["data"] = ("cached_services", "cached_staff")
    _cache["last_fetched"] = time.time()
    
    with patch("agent.helpers.get_client") as mock_get_client:
        services_str, staff_str = fetch_active_services_and_staff()
        mock_get_client.assert_not_called()
        assert services_str == "cached_services"
        assert staff_str == "cached_staff"
        
    # Clear cache
    _cache["data"] = None
    _cache["last_fetched"] = 0
