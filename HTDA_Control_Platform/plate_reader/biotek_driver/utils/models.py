# models.py

from pydantic import BaseModel, Field, ValidationError
from typing import Optional, Dict
from datetime import datetime


class BiotekData(BaseModel):
    sensor_id: str = Field(..., description="Unique identifier for the sensor")
    temperature: float = Field(..., description="Measured ambient temperature in Celsius")
    temperature_status: float = Field(..., description="Temperature status")
    temperature_setpoint: float = Field(..., description="Target ambient temperature setpoint in Celsius")
    temperature_setpoint_gradient: float = Field(..., description="Target ambient temperature gradient setpoint in Celsius")
    timestamp: datetime = Field(default_factory=datetime.now, description="Timestamp of the recorded data")

class BiotekStatus(BaseModel):
    key: str = Field(..., description="Unique identifier for the hash table")
    status: int = Field(..., description="Indicates if the system is busy (1 for True, 0 for False)")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(), description="Timestamp in ISO 8601 format")


# Validation Function
def validate_data(data: Optional[Dict], model: BaseModel) -> Optional[BaseModel]:
    """
    Convert the sensor data into a Pydantic model instance with validation.

    Parameters:
    data (Optional[Dict]): Raw data from the sensor as a dictionary.
    model (BaseModel): The Pydantic model to validate against.

    Returns:
    Optional[BaseModel]: Validated model instance or None if validation fails.
    """
    if data:
        try:
            return model(**data)
        except ValidationError as e:
            print(f"Data validation failed: {e}")
            return None
    print("No data received to validate.")
    return None