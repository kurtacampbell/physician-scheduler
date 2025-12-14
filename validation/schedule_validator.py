"""Schedule Validator Module

This module provides validation functionality to verify the correctness of generated
physician schedules. It reads the configuration file independently and compares
against actual assignments, outputting warnings without modifying any files.
"""

import json
import math
from datetime import datetime, timedelta
from statistics import median
from typing import List, Dict, Any, Optional, Tuple


class ValidationResult:
    """Represents the result of a single validation check."""
    
    def __init__(self, check_name: str, passed: bool, message: str, severity: str = "WARN"):
        """
        Initialize a validation result.
        
        Args:
            check_name: Name of the validation check
            passed: Whether the check passed
            message: Description of the result
            severity: "WARN" for warnings, "ERROR" for errors, "INFO" for informational
        """
        self.check_name = check_name
        self.passed = passed
        self.message = message
        self.severity = severity
    
    def __str__(self):
        status = "PASS" if self.passed else self.severity
        return f"[{status}] {self.check_name}: {self.message}"


class ScheduleValidator:
    """Validates physician schedules against configuration requirements.
    
    This class reads the config file independently (does not share code with
    ConfigLoader) and validates that the generated schedule meets all requirements.
    """
    
    def __init__(self, config_path: str, assignments: List, physicians: List, 
                 next_config_path: Optional[str] = None):
        """
        Initialize the validator.
        
        Args:
            config_path: Path to the original configuration file
            assignments: List of DateAssignment objects from the schedule
            physicians: List of Physician objects
            next_config_path: Optional path to the next period config file
        """
        # Load config independently
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = json.load(f)
        
        self.assignments = assignments
        self.physicians = physicians
        self.results: List[ValidationResult] = []
        
        # Load next period config if provided
        self.next_config = None
        if next_config_path:
            try:
                with open(next_config_path, 'r', encoding='utf-8') as f:
                    self.next_config = json.load(f)
            except FileNotFoundError:
                self.results.append(ValidationResult(
                    "Next Config Load",
                    False,
                    f"Next period config file not found: {next_config_path}",
                    "WARN"
                ))
    
    def _strip_comments(self, data: Any) -> Any:
        """Recursively remove comment keys from nested dictionaries."""
        if isinstance(data, dict):
            return {k: self._strip_comments(v) for k, v in data.items() 
                    if not k.startswith('_comment')}
        elif isinstance(data, list):
            return [self._strip_comments(item) for item in data]
        return data
    
    def _get_config_value(self, *keys: str, default: Any = None) -> Any:
        """Get a nested value from config."""
        current = self.config
        try:
            for key in keys:
                current = current[key]
            return current
        except (KeyError, TypeError):
            return default
    
    def _parse_date(self, date_str: str) -> datetime.date:
        """Parse a date string in YYYY-MM-DD format."""
        return datetime.strptime(date_str, '%Y-%m-%d').date()
    
    def _get_assignment_range(self) -> Tuple[datetime.date, datetime.date]:
        """Get the assignment date range from config."""
        range_data = self._get_config_value('dates', 'assignement_range', default=[])
        if range_data:
            start = self._parse_date(range_data[0]['start'])
            end = self._parse_date(range_data[0]['end'])
            return start, end
        return None, None
    
    def _get_output_range(self) -> Tuple[datetime.date, datetime.date]:
        """Get the output date range from config."""
        range_data = self._get_config_value('dates', 'output_range', default=[])
        if range_data:
            start = self._parse_date(range_data[0]['start'])
            end = self._parse_date(range_data[0]['end'])
            return start, end
        return None, None
    
    def _get_blocked_dates_for_physician(self, physician_name: str) -> Dict:
        """
        Get blocked dates for a physician from config.
        
        Returns:
            Dict mapping date to list of blocked types (empty list = all types blocked)
        """
        physicians_config = self._get_config_value('physicians', default={})
        physician_data = physicians_config.get(physician_name, {})
        blocked_ranges = physician_data.get('blocked_dates', [])
        
        blocked_dates = {}
        for block in blocked_ranges:
            if not isinstance(block, dict):
                continue
            start = self._parse_date(block['start'])
            end = self._parse_date(block['end'])
            types = block.get('type', [])  # Empty list means all types
            
            current = start
            while current <= end:
                if current not in blocked_dates:
                    blocked_dates[current] = []
                if types:
                    blocked_dates[current].extend(types)
                # If types is empty, keep empty list (means all blocked)
                current += timedelta(days=1)
        
        return blocked_dates
    
    def _get_median_deviation_from_config(self, physician_name: str) -> Dict[str, int]:
        """Get median deviation values for a physician from the original config."""
        physicians_config = self._get_config_value('physicians', default={})
        physician_data = physicians_config.get(physician_name, {})
        median_dev = physician_data.get('median_deviation', {})
        # Strip comments
        return {k: v for k, v in median_dev.items() if not k.startswith('_comment')}
    
    def _get_holidays_from_config(self) -> List[Dict]:
        """Get list of holidays from config."""
        return self._get_config_value('dates', 'holidays', default=[])
    
    def _get_preassigned_dates(self) -> List[Dict]:
        """Get preassigned dates from config."""
        preassigned = self._get_config_value('dates', 'preassigned_dates', default=[])
        # Filter out comment entries
        return [p for p in preassigned if isinstance(p, dict) and 
                not (len(p) == 1 and list(p.keys())[0].startswith('_comment'))]
    
    def _get_constraints(self) -> List[Dict]:
        """Get scheduler constraints from config."""
        return self._get_config_value('models', 'roundrobin_scheduler', 'constraints', default=[])
    
    def validate_equal_distribution(self) -> None:
        """
        Validate that Night/Weekend assignments are distributed roughly equally.
        
        Checks that each physician's count is within +/-1 of their expected count
        (median adjusted by their median_deviation from config).
        """
        for assign_type in ["Night", "Weekend"]:
            # Count assignments per physician (only included dates)
            counts = {}
            for physician in self.physicians:
                count = sum(1 for a in self.assignments 
                           if a.assigned_physician and 
                           a.assigned_physician.name == physician.name and 
                           a.type == assign_type and 
                           a.included)
                counts[physician.name] = count
            
            if not counts:
                continue
            
            # Calculate median
            count_values = list(counts.values())
            type_median = math.floor(median(count_values))
            
            # Check each physician
            for physician in self.physicians:
                actual_count = counts.get(physician.name, 0)
                config_deviation = self._get_median_deviation_from_config(physician.name).get(assign_type, 0)
                
                # Expected count is median minus their previous deviation
                # (positive deviation = had more last period, so expect fewer this period)
                expected_count = type_median - config_deviation
                
                deviation = actual_count - expected_count
                
                if abs(deviation) > 1:
                    self.results.append(ValidationResult(
                        f"Distribution - {assign_type}",
                        False,
                        f"{physician.name} has {actual_count} assignments "
                        f"(median: {type_median}, expected: {expected_count}, deviation: {deviation:+d})",
                        "WARN"
                    ))
            
            # Add pass result if no issues
            issues = [r for r in self.results if f"Distribution - {assign_type}" in r.check_name and not r.passed]
            if not issues:
                self.results.append(ValidationResult(
                    f"Distribution - {assign_type}",
                    True,
                    f"All physicians within +/-1 of expected (median: {type_median})"
                ))
    
    def validate_blocked_dates(self) -> None:
        """
        Validate that no physician was assigned on their blocked dates.
        
        Respects type-specific blocks (e.g., blocked only for Night/Weekend but not Holiday).
        """
        violations = []
        
        for assignment in self.assignments:
            if not assignment.assigned_physician:
                continue
            
            physician_name = assignment.assigned_physician.name
            blocked_dates = self._get_blocked_dates_for_physician(physician_name)
            
            # Check if this date is blocked
            if assignment.date in blocked_dates:
                blocked_types = blocked_dates[assignment.date]
                
                # Empty list means all types are blocked
                if not blocked_types or assignment.type in blocked_types:
                    violations.append(
                        f"{physician_name} assigned {assignment.type} on {assignment.date} (blocked)"
                    )
        
        if violations:
            for violation in violations:
                self.results.append(ValidationResult(
                    "Blocked Dates",
                    False,
                    violation,
                    "ERROR"
                ))
        else:
            self.results.append(ValidationResult(
                "Blocked Dates",
                True,
                "All blocked dates respected"
            ))
    
    def validate_holidays_assigned(self) -> None:
        """Validate that all holidays in config have an assigned physician."""
        holidays = self._get_holidays_from_config()
        unassigned_holidays = []
        
        for holiday in holidays:
            holiday_date = self._parse_date(holiday['date'])
            holiday_name = holiday.get('name', str(holiday_date))
            
            # Find matching assignment
            matching = [a for a in self.assignments 
                       if a.type == "Holiday" and a.date == holiday_date]
            
            if not matching:
                unassigned_holidays.append(f"{holiday_name} ({holiday_date})")
            elif not matching[0].assigned_physician:
                unassigned_holidays.append(f"{holiday_name} ({holiday_date}) - no physician assigned")
        
        if unassigned_holidays:
            for holiday in unassigned_holidays:
                self.results.append(ValidationResult(
                    "Holidays Assigned",
                    False,
                    f"Holiday not assigned: {holiday}",
                    "ERROR"
                ))
        else:
            self.results.append(ValidationResult(
                "Holidays Assigned",
                True,
                f"All {len(holidays)} holidays have assigned physicians"
            ))
    
    def validate_assignment_range(self) -> None:
        """
        Validate that all assignments fall within the assignment range.
        
        Exceptions: preassigned dates with counts_toward_total=false may be outside range.
        """
        start_date, end_date = self._get_assignment_range()
        if not start_date or not end_date:
            self.results.append(ValidationResult(
                "Assignment Range",
                False,
                "No assignment range defined in config",
                "WARN"
            ))
            return
        
        # Get preassigned dates that don't count toward total (allowed outside range)
        preassigned = self._get_preassigned_dates()
        non_counting_dates = set()
        for p in preassigned:
            if not p.get('counts_toward_total', True):
                date_str = p.get('date')
                if date_str:
                    non_counting_dates.add(self._parse_date(date_str))
        
        out_of_range = []
        for assignment in self.assignments:
            if assignment.date < start_date or assignment.date > end_date:
                # Check if this is an allowed non-counting preassigned date
                if assignment.date not in non_counting_dates:
                    out_of_range.append(
                        f"{assignment.date} ({assignment.type}) - outside range {start_date} to {end_date}"
                    )
        
        if out_of_range:
            for item in out_of_range:
                self.results.append(ValidationResult(
                    "Assignment Range",
                    False,
                    item,
                    "WARN"
                ))
        else:
            self.results.append(ValidationResult(
                "Assignment Range",
                True,
                f"All assignments within range {start_date} to {end_date}"
            ))
    
    def validate_output_range(self) -> None:
        """
        Validate that included assignments are within the output range.
        
        Dates with included=True should be within output_range.
        """
        start_date, end_date = self._get_output_range()
        if not start_date or not end_date:
            self.results.append(ValidationResult(
                "Output Range",
                False,
                "No output range defined in config",
                "WARN"
            ))
            return
        
        out_of_range = []
        for assignment in self.assignments:
            if assignment.included:  # Only check included assignments
                if assignment.date < start_date or assignment.date > end_date:
                    out_of_range.append(
                        f"{assignment.date} ({assignment.type}) - included but outside output range"
                    )
        
        if out_of_range:
            for item in out_of_range:
                self.results.append(ValidationResult(
                    "Output Range",
                    False,
                    item,
                    "WARN"
                ))
        else:
            self.results.append(ValidationResult(
                "Output Range",
                True,
                f"All included assignments within output range {start_date} to {end_date}"
            ))
    
    def validate_median_deviation_carryforward(self) -> None:
        """
        Validate that median deviations in next period config are calculated correctly.
        
        Compares the next period config's median_deviation values against what should
        have been calculated from current period assignments.
        """
        if not self.next_config:
            self.results.append(ValidationResult(
                "Median Deviation Carryforward",
                False,
                "No next period config available for validation",
                "WARN"
            ))
            return
        
        # Calculate what the median deviations should be
        for assign_type in ["Night", "Weekend"]:
            # Count assignments per physician (only included dates)
            counts = {}
            for physician in self.physicians:
                count = sum(1 for a in self.assignments 
                           if a.assigned_physician and 
                           a.assigned_physician.name == physician.name and 
                           a.type == assign_type and 
                           a.included)
                counts[physician.name] = count
            
            if not counts:
                continue
            
            # Calculate median (floored)
            count_values = list(counts.values())
            type_median = math.floor(median(count_values))
            
            # Check each physician's deviation in next config
            next_physicians = self.next_config.get('physicians', {})
            
            for physician in self.physicians:
                if physician.name.startswith('_comment'):
                    continue
                    
                actual_count = counts.get(physician.name, 0)
                this_period_deviation = actual_count - type_median
                
                # Get previous deviation from original config
                prev_deviation = self._get_median_deviation_from_config(physician.name).get(assign_type, 0)
                
                # Cumulative deviation
                expected_deviation = prev_deviation + this_period_deviation
                
                # Get what's in next config
                next_physician_data = next_physicians.get(physician.name, {})
                next_median_dev = next_physician_data.get('median_deviation', {})
                # Strip comments
                next_median_dev = {k: v for k, v in next_median_dev.items() 
                                  if not k.startswith('_comment')}
                actual_next_deviation = next_median_dev.get(assign_type, 0)
                
                # Compare (only if non-zero expected or actual)
                if expected_deviation != 0 or actual_next_deviation != 0:
                    if expected_deviation != actual_next_deviation:
                        self.results.append(ValidationResult(
                            f"Median Deviation - {assign_type}",
                            False,
                            f"{physician.name}: expected {expected_deviation:+d} in next config, "
                            f"found {actual_next_deviation:+d}",
                            "WARN"
                        ))
        
        # Add pass result if no issues
        issues = [r for r in self.results if "Median Deviation" in r.check_name and not r.passed]
        if not issues:
            self.results.append(ValidationResult(
                "Median Deviation Carryforward",
                True,
                "All median deviations correctly calculated in next period config"
            ))
    
    def validate_no_unassigned_dates(self) -> None:
        """Validate that every date in the assignment range has an assigned physician."""
        unassigned = []
        
        for assignment in self.assignments:
            if not assignment.assigned_physician:
                unassigned.append(f"{assignment.date} ({assignment.type})")
        
        if unassigned:
            for item in unassigned:
                self.results.append(ValidationResult(
                    "Unassigned Dates",
                    False,
                    f"No physician assigned: {item}",
                    "ERROR"
                ))
        else:
            self.results.append(ValidationResult(
                "Unassigned Dates",
                True,
                f"All {len(self.assignments)} dates have assigned physicians"
            ))
    
    def validate_preassigned_dates_preserved(self) -> None:
        """Validate that preassigned dates are still assigned to the specified physicians."""
        preassigned = self._get_preassigned_dates()
        violations = []
        
        for p in preassigned:
            date_str = p.get('date')
            assign_type = p.get('type')
            expected_physician = p.get('physician')
            
            if not all([date_str, assign_type, expected_physician]):
                continue
            
            preassign_date = self._parse_date(date_str)
            
            # For weekends, get the Friday start
            if assign_type == 'Weekend':
                weekday = preassign_date.weekday()
                if weekday == 5:  # Saturday
                    preassign_date = preassign_date - timedelta(days=1)
                elif weekday == 6:  # Sunday
                    preassign_date = preassign_date - timedelta(days=2)
            
            # Find matching assignment
            matching = [a for a in self.assignments 
                       if a.date == preassign_date and a.type == assign_type]
            
            if not matching:
                violations.append(f"{preassign_date} ({assign_type}) - assignment not found")
            elif not matching[0].assigned_physician:
                violations.append(f"{preassign_date} ({assign_type}) - no physician assigned")
            elif matching[0].assigned_physician.name != expected_physician:
                violations.append(
                    f"{preassign_date} ({assign_type}) - expected {expected_physician}, "
                    f"got {matching[0].assigned_physician.name}"
                )
        
        if violations:
            for violation in violations:
                self.results.append(ValidationResult(
                    "Preassigned Dates",
                    False,
                    violation,
                    "ERROR"
                ))
        else:
            self.results.append(ValidationResult(
                "Preassigned Dates",
                True,
                f"All {len(preassigned)} preassigned dates correctly preserved"
            ))
    
    def validate_distance_constraints(self) -> None:
        """
        Validate that distance constraints between assignments are respected.
        
        Checks both same-physician constraints and specific physician-pair constraints.
        """
        constraints = self._get_constraints()
        violations = []
        
        # Sort assignments by date for easier checking
        sorted_assignments = sorted(self.assignments, key=lambda x: x.date)
        
        for i, assignment in enumerate(sorted_assignments):
            if not assignment.assigned_physician:
                continue
            
            for constraint in constraints:
                distance = constraint.get('distance', 1)
                constraint_types = constraint.get('type', [])
                physician1 = constraint.get('physician1')
                physician2 = constraint.get('physician2')
                
                # Check assignments within the distance window
                for j in range(max(0, i - distance), min(len(sorted_assignments), i + distance + 1)):
                    if i == j:
                        continue
                    
                    other = sorted_assignments[j]
                    if not other.assigned_physician:
                        continue
                    
                    # Check if constraint types apply
                    if constraint_types:
                        if assignment.type not in constraint_types or other.type not in constraint_types:
                            continue
                    
                    current_physician = assignment.assigned_physician.name
                    other_physician = other.assigned_physician.name
                    
                    if physician1 == "Any":
                        # Same physician constraint
                        if current_physician == other_physician:
                            violations.append(
                                f"{current_physician} assigned {assignment.date} ({assignment.type}) "
                                f"and {other.date} ({other.type}) within distance {distance}"
                            )
                    else:
                        # Specific physician pair constraint
                        if ((current_physician == physician1 and other_physician == physician2) or
                            (current_physician == physician2 and other_physician == physician1)):
                            violations.append(
                                f"{current_physician} and {other_physician} assigned within distance {distance}: "
                                f"{assignment.date} and {other.date}"
                            )
        
        # Deduplicate violations (each pair gets reported twice)
        unique_violations = list(set(violations))
        
        if unique_violations:
            for violation in unique_violations:
                self.results.append(ValidationResult(
                    "Distance Constraints",
                    False,
                    violation,
                    "WARN"
                ))
        else:
            self.results.append(ValidationResult(
                "Distance Constraints",
                True,
                "All distance constraints respected"
            ))
    
    def validate_holiday_past_assignments_updated(self) -> None:
        """
        Validate that holiday past assignments in next config are correctly updated.
        
        Checks that year indices are incremented and new holiday assignments are added.
        """
        if not self.next_config:
            self.results.append(ValidationResult(
                "Holiday Past Assignments",
                False,
                "No next period config available for validation",
                "WARN"
            ))
            return
        
        # Get holiday assignments from this run
        current_holiday_assignments = {}
        for assignment in self.assignments:
            if assignment.type == "Holiday" and assignment.assigned_physician and assignment.name:
                physician_name = assignment.assigned_physician.name
                if physician_name not in current_holiday_assignments:
                    current_holiday_assignments[physician_name] = {}
                current_holiday_assignments[physician_name][assignment.name] = "1"
        
        # Get original and next period past assignments
        original_past = self._get_config_value('models', 'holiday_lp', 'holiday_past_assignments', default={})
        next_past = self.next_config.get('models', {}).get('holiday_lp', {}).get('holiday_past_assignments', {})
        
        # Strip comments
        original_past = {k: v for k, v in original_past.items() if not k.startswith('_comment')}
        next_past = {k: v for k, v in next_past.items() if not k.startswith('_comment')}
        
        violations = []
        
        # Check that existing assignments have incremented year indices
        for physician_name, holidays in original_past.items():
            if physician_name.startswith('_comment'):
                continue
            if physician_name not in next_past:
                violations.append(f"{physician_name} missing from next config past assignments")
                continue
            
            for holiday_name, years in holidays.items():
                if not isinstance(years, list):
                    continue
                expected_years = [str(int(y) + 1) for y in years]
                
                next_physician_holidays = next_past.get(physician_name, {})
                actual_years = next_physician_holidays.get(holiday_name, [])
                
                # Check if expected years are present (may have new ones added too)
                for expected_year in expected_years:
                    if expected_year not in actual_years:
                        violations.append(
                            f"{physician_name} {holiday_name}: expected year {expected_year} not found"
                        )
        
        # Check that new holiday assignments are added with year "1"
        for physician_name, holidays in current_holiday_assignments.items():
            next_physician_holidays = next_past.get(physician_name, {})
            for holiday_name in holidays.keys():
                if "1" not in next_physician_holidays.get(holiday_name, []):
                    violations.append(
                        f"{physician_name} {holiday_name}: new assignment (year 1) not found in next config"
                    )
        
        if violations:
            for violation in violations:
                self.results.append(ValidationResult(
                    "Holiday Past Assignments",
                    False,
                    violation,
                    "WARN"
                ))
        else:
            self.results.append(ValidationResult(
                "Holiday Past Assignments",
                True,
                "Holiday past assignments correctly updated in next period config"
            ))
    
    def validate_all_physicians_have_assignments(self) -> None:
        """Warn if any physician has zero assignments."""
        physicians_with_no_assignments = []
        
        for physician in self.physicians:
            count = sum(1 for a in self.assignments 
                       if a.assigned_physician and 
                       a.assigned_physician.name == physician.name and 
                       a.included)
            if count == 0:
                physicians_with_no_assignments.append(physician.name)
        
        if physicians_with_no_assignments:
            for physician_name in physicians_with_no_assignments:
                self.results.append(ValidationResult(
                    "Physician Coverage",
                    False,
                    f"{physician_name} has no included assignments",
                    "WARN"
                ))
        else:
            self.results.append(ValidationResult(
                "Physician Coverage",
                True,
                f"All {len(self.physicians)} physicians have assignments"
            ))
    
    def validate_holiday_distribution(self) -> None:
        """Verify each holiday date has exactly one physician assigned."""
        holidays = self._get_holidays_from_config()
        issues = []
        
        for holiday in holidays:
            holiday_date = self._parse_date(holiday['date'])
            holiday_name = holiday.get('name', str(holiday_date))
            
            # Count assignments for this holiday date
            matching = [a for a in self.assignments 
                       if a.type == "Holiday" and a.date == holiday_date and a.assigned_physician]
            
            if len(matching) == 0:
                issues.append(f"{holiday_name} ({holiday_date}): no assignment")
            elif len(matching) > 1:
                physicians = [a.assigned_physician.name for a in matching]
                issues.append(f"{holiday_name} ({holiday_date}): multiple assignments ({', '.join(physicians)})")
        
        if issues:
            for issue in issues:
                self.results.append(ValidationResult(
                    "Holiday Distribution",
                    False,
                    issue,
                    "ERROR"
                ))
        else:
            self.results.append(ValidationResult(
                "Holiday Distribution",
                True,
                f"Each of {len(holidays)} holidays has exactly one physician"
            ))
    
    def run_all_validations(self) -> None:
        """Run all validation checks."""
        # Core validations (user requested)
        self.validate_equal_distribution()
        self.validate_blocked_dates()
        self.validate_holidays_assigned()
        self.validate_assignment_range()
        self.validate_output_range()
        self.validate_median_deviation_carryforward()
        
        # Additional validations
        self.validate_no_unassigned_dates()
        self.validate_preassigned_dates_preserved()
        self.validate_distance_constraints()
        self.validate_holiday_past_assignments_updated()
        self.validate_all_physicians_have_assignments()
        self.validate_holiday_distribution()
    
    def print_report(self) -> None:
        """Print the validation report to stdout."""
        print("\n" + "=" * 60)
        print("SCHEDULE VALIDATION REPORT")
        print("=" * 60 + "\n")
        
        # Group results by check name for cleaner output
        pass_results = [r for r in self.results if r.passed]
        warn_results = [r for r in self.results if not r.passed and r.severity == "WARN"]
        error_results = [r for r in self.results if not r.passed and r.severity == "ERROR"]
        
        # Print errors first
        if error_results:
            print("ERRORS:")
            print("-" * 40)
            for result in error_results:
                print(f"  {result}")
            print()
        
        # Print warnings
        if warn_results:
            print("WARNINGS:")
            print("-" * 40)
            for result in warn_results:
                print(f"  {result}")
            print()
        
        # Print passed checks
        if pass_results:
            print("PASSED:")
            print("-" * 40)
            for result in pass_results:
                print(f"  {result}")
            print()
        
        # Summary
        print("=" * 60)
        print(f"Summary: {len(error_results)} errors, {len(warn_results)} warnings, "
              f"{len(pass_results)} passed")
        print("=" * 60 + "\n")
    
    def get_results(self) -> List[ValidationResult]:
        """Return the list of validation results."""
        return self.results
    
    def has_errors(self) -> bool:
        """Return True if any validation resulted in an error."""
        return any(not r.passed and r.severity == "ERROR" for r in self.results)
    
    def has_warnings(self) -> bool:
        """Return True if any validation resulted in a warning."""
        return any(not r.passed and r.severity == "WARN" for r in self.results)
