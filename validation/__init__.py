"""Validation Module

This module provides schedule validation functionality to verify the correctness
of generated physician schedules against configuration requirements.
"""

# pylint: disable=import-error
from .schedule_validator import ScheduleValidator

__all__ = ['ScheduleValidator']
