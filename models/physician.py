"""Physician Module

This module defines the Physician class which represents a physician in the scheduling system.
Physicians have attributes like name, blocked dates, assigned dates, and carryover dates from
previous schedules. The class provides methods to check availability and manage assignments.
"""

from datetime import date, datetime, timedelta

class Physician:
    """A class representing a physician in the scheduling system.

    This class manages physician scheduling data including blocked dates, assignments,
    and carryover dates from previous schedules. It provides methods to check 
    availability and manage assignments.

    Attributes:
        name (str): The physician's name
        blocked_dates (dict): Dictionary mapping dates to blocked assignment types
        assigned_dates (list): List of DateAssignment objects assigned to this physician
        carryover_dates (dict): Dictionary tracking excess assignments from previous schedule
        median_deviation (dict): Dictionary tracking deviation from median assignments
            from previous period. Positive values mean more than median (should get fewer
            this period), negative values mean fewer than median (should get more).
        night_allowed_days (list, optional): List of weekday names when night calls are allowed
            (e.g., ["Monday", "Tuesday"]). If None or empty, no restriction applies.
    """
    def __init__(self, name, blocked_dates=None):
        """Initialize a Physician object."""
        self.name = name

        # Initialize blocked_dates as a new dictionary for each instance
        self.blocked_dates = {} if blocked_dates is None else blocked_dates

        # self.assigned_dates: List of DateAssignment objects
        self.assigned_dates = []  # List of DateAssignment objects

        # self.carryover_dates: Dict tracking excess assignments from previous schedule
        # e.g. {"Night": 1} means one extra night shift was assigned last time
        self.carryover_dates = {}

        # self.median_deviation: Dict tracking deviation from median assignments
        # from previous period. Positive = more than median, Negative = fewer than median
        # e.g. {"Night": -1} means this physician had 1 fewer night than median last period
        self.median_deviation = {}
        
        # self.prior_last_assignment_dates: Dict tracking last assignment dates from 
        # previous period. Used to calculate days_since_last_assignment for continuity.
        # e.g. {"Night": date(2026, 1, 15)} means last night was Jan 15, 2026
        self.prior_last_assignment_dates = {}
        
        # self.prior_availability: Float tracking the availability score from the
        # previous period. Higher = more due for next assignment.
        self.prior_availability = None
        
        # self.night_allowed_days: List of weekday names when night calls are allowed
        # e.g. ["Monday", "Tuesday"] means night calls can only be on Mondays or Tuesdays
        # If None or empty, no restriction (all days allowed)
        self.night_allowed_days = None

    def is_available(self, check_date: date, assignment_type: str = None) -> bool:
        """Check if the physician is available on a given date for a specific assignment type.
        
        Args:
            check_date (date): The date to check availability for
            assignment_type (str, optional): The type of assignment to check. 
            If None, checks for any block.
        
        Returns:
            bool: True if the physician is available, False otherwise
        """
        if check_date not in self.blocked_dates:
            return True

        if assignment_type is None:
            return False

        blocked_types = self.blocked_dates[check_date]
        return not (blocked_types == [] or assignment_type in blocked_types)

    def assign_date(self, date_assignment):
        """Assign a date to the physician.
        
        Args:
            date_assignment (DateAssignment): The date to assign
        """
        self.assigned_dates.append(date_assignment)

    def add_blocked_dates(self, blocked_dates):
        """Add blocked dates to the physician.
        
        Args:
            blocked_dates (list): List of dictionaries, where each dictionary contains:
                - 'start': Required start date of blocked period (str in YYYY-MM-DD format)
                - 'end': Required end date of blocked period (str in YYYY-MM-DD format)
                - 'name': Optional description of the blocked period (str)
                - 'type': Optional list of specific assignment types that are blocked
        """
        for blocked_range in blocked_dates:
            start = datetime.strptime(blocked_range['start'], '%Y-%m-%d').date()
            end = datetime.strptime(blocked_range['end'], '%Y-%m-%d').date()
            types = blocked_range.get('type', [])  # Get types, default to empty list if not present

            # Add all dates in range
            current = start
            while current <= end:
                if current not in self.blocked_dates:
                    self.blocked_dates[current] = []
                # Add types to the list for this date
                self.blocked_dates[current].extend(types)
                current += timedelta(days=1)

    def get_last_assignment_date(self, assignment_type):
        """Returns the date of the physician's most recent assignment.
        
        First checks current period assignments, then falls back to prior period's
        last assignment dates (loaded from config) for continuity across periods.
        
        Returns:
            datetime.date: The date of the last assignment
            None: If the physician has no assignments of the specified type
        """
        # First check current period assignments
        matching_assignments = [assignment.date for assignment in self.assigned_dates 
                              if assignment.type == assignment_type]
        if matching_assignments:
            return max(matching_assignments)
        
        # Fall back to prior period's last assignment date for continuity
        if assignment_type in self.prior_last_assignment_dates:
            return self.prior_last_assignment_dates[assignment_type]
        
        return None

    def get_days_since_last_assignment(self, dates, current_date, assignment_type):
        """Get the number of days since the physician's last assignment of the specified type.

        Args:
            dates (list): List of assigned and unassigned DateAssignment objects
            current_date (DateAssignment): The current date being considered for assignment
            assignment_type (str): The type of assignment to check for

        Returns:
            int: The number of days since the last assignment of the specified 
                 type or infinity if no previous assignment
        """
        last_assignment = self.get_last_assignment_date(assignment_type)
        if last_assignment is None:
            return float('inf')  # Return infinity if no previous assignment
        return sum(1 for d in dates if last_assignment < d.get_date() <= current_date.get_date())

    def get_assignment_count(self, assignment_type=None):
        """Get count of assignments, only counting those where included=True.
        
        Args:
            assignment_type: Optional type filter (Night, Weekend, Holiday)
            
        Returns:
            int: Number of included assignments of the specified type
        """
        if assignment_type is None:
            return sum(1 for a in self.assigned_dates if a.included)
        return sum(1 for a in self.assigned_dates 
                   if a.type == assignment_type and a.included)

    def get_carryover_count(self, assignment_type):
        if assignment_type not in self.carryover_dates:
            return 0
        return self.carryover_dates[assignment_type]

    def get_median_deviation(self, assignment_type):
        """Get the median deviation for a specific assignment type.
        
        Args:
            assignment_type (str): The type of assignment (e.g., 'Night', 'Weekend')
            
        Returns:
            int: The deviation from median. Positive means had more than median
                 last period (should get fewer this period), negative means had
                 fewer (should get more this period). Returns 0 if not specified.
        """
        if assignment_type not in self.median_deviation:
            return 0
        return self.median_deviation[assignment_type]
    
    def is_night_allowed_on_day(self, check_date: date) -> bool:
        """Check if night calls are allowed on a specific day of the week.
        
        Args:
            check_date (date): The date to check
            
        Returns:
            bool: True if night calls are allowed on this day (or no restriction),
                 False if the day is not in the allowed list
        """
        # If no restriction is set, allow all days
        if self.night_allowed_days is None or len(self.night_allowed_days) == 0:
            return True
        
        # Map weekday number (0=Monday, 1=Tuesday, etc.) to day name
        weekday_map = {
            0: "Monday",
            1: "Tuesday",
            2: "Wednesday",
            3: "Thursday",
            4: "Friday",
            5: "Saturday",
            6: "Sunday"
        }
        
        weekday_num = check_date.weekday()
        day_name = weekday_map[weekday_num]
        
        # Check if this day is in the allowed list
        return day_name in self.night_allowed_days
    