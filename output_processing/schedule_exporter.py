"""Output Processing Module - Schedule Exporter

This module handles exporting physician schedules to various output formats including:
- Excel spreadsheets
- JSON files 
- Google Calendar import files
- Next period configuration files

The ScheduleExporter class provides methods to export schedule data based on the output
options specified in the configuration. It handles formatting and writing the schedule
data to the appropriate file formats while maintaining consistency with the input
configuration structure.
"""

from datetime import datetime, timedelta
import json
import math
from statistics import median
from typing import List, Dict
import pandas as pd
from ics import Calendar, Event
from models.date_assignment import DateAssignment
from models.physician import Physician

class ScheduleExporter:
    """A class for exporting physician schedules to various output formats.

    This class handles exporting schedule data to Excel files, JSON files, Google Calendar 
    import files, and next period configuration files. Each export method accepts an explicit
    output path, allowing flexible output file naming.

    Attributes:
        config_dir (str): Directory path where config and output files are stored
        debug (bool): Whether to include debug information in exports
    """
    def __init__(self, config_dir: str, debug: bool = False, **kwargs):
        self.config_dir = config_dir
        self.debug = debug

    # Color name to hex mapping for Excel highlighting
    COLOR_MAP = {
        'lightblue': 'ADD8E6',
        'lightred': 'FFCCCB',
        'lightyellow': 'FFFFE0',
        'lightgreen': 'D0F0C0',
        'lightorange': 'FFDAB9',
        'lightpurple': 'E6E6FA',
        'lightpink': 'FFB6C1',
        'lightgray': 'D3D3D3',
        'yellow': 'FFFF00',
        'orange': 'FFA500',
        'red': 'FF0000',
        'green': '00FF00',
        'blue': '0000FF',
        'pink': 'FFC0CB',
        'purple': '800080',
        'cyan': '00FFFF',
        'white': 'FFFFFF',
    }

    def export_to_excel(self, date_assignments: List[DateAssignment], output_path: str,
                        highlight_rules: List[Dict] = None) -> None:
        """
        Export the schedule to an Excel file with optional cell highlighting.
        
        Args:
            date_assignments (List[DateAssignment]): List of all date assignments
            output_path (str): Full path to the output Excel file
            highlight_rules (List[Dict]): Optional list of highlight rules. Each rule is a dict:
                - {"physician": "Dr. Name", "color": "lightblue"} - highlight rows for physician
                - {"type": "Weekend", "color": "yellow"} - highlight rows for assignment type
                Color can be a name (lightblue, yellow, etc.) or hex code (FF0000)
        """
        from openpyxl.styles import PatternFill
        
        # Filter to only include dates where included=True
        date_assignments = [d for d in date_assignments if d.included]

        # Format the data for export
        output_assignments = []
        for assignment in date_assignments:
            output_assignments.append({
                'Date': assignment.date,
                'Type': assignment.type,
                'Day': assignment.date.strftime("%A"),
                'Physician': assignment.assigned_physician.name 
                    if assignment.assigned_physician else None,
                'Note': assignment.name if hasattr(assignment, 'name') else None,
                **({'Debug': assignment.debug_string} if self.debug else {})
            })

        # Sort assignments by date
        output_assignments.sort(key=lambda x: x['Date'])

        # Create a DataFrame
        df = pd.DataFrame(output_assignments)

        # Convert the Date column to datetime before using dt accessor
        df['Date'] = pd.to_datetime(df['Date'])
        df['Date'] = df['Date'].dt.strftime('%Y-%m-%d')

        # Create Excel writer
        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            # Write main schedule
            df.to_excel(writer, sheet_name='Complete Schedule')

            # Auto-adjust columns width
            worksheet = writer.sheets['Complete Schedule']
            for idx, col in enumerate(df.columns):
                max_length = max(
                    df[col].astype(str).apply(len).max(),
                    len(col)
                ) + 4
                worksheet.column_dimensions[chr(65 + 1 + idx)].width = max_length
            
            # Apply highlighting if rules are provided
            if highlight_rules:
                self._apply_excel_highlighting(worksheet, df, highlight_rules, PatternFill)

    def _apply_excel_highlighting(self, worksheet, df: pd.DataFrame, 
                                   highlight_rules: List[Dict], PatternFill) -> None:
        """
        Apply cell highlighting to an Excel worksheet based on rules.
        
        Only the matching cell is highlighted (e.g., the Physician cell for physician
        rules, or the Type cell for type rules).
        
        Args:
            worksheet: The openpyxl worksheet object
            df: The DataFrame that was written to the worksheet
            highlight_rules: List of highlight rule dictionaries
            PatternFill: The openpyxl PatternFill class
        """
        # Find column indices (accounting for index column A, so +2 for 1-based and index)
        type_col_idx = list(df.columns).index('Type') + 2
        physician_col_idx = list(df.columns).index('Physician') + 2
        
        # Process each rule
        for rule in highlight_rules:
            color_name = rule.get('color', 'yellow')
            # Convert color name to hex, or use as-is if already hex
            hex_color = self.COLOR_MAP.get(color_name.lower(), color_name.upper())
            # Remove # if present
            hex_color = hex_color.lstrip('#')
            
            fill = PatternFill(start_color=hex_color, end_color=hex_color, fill_type='solid')
            
            # Iterate through data rows (start at row 2 to skip header)
            for row_idx, row_data in enumerate(df.itertuples(), start=2):
                # Check physician match - highlight only the Physician cell
                if 'physician' in rule:
                    if row_data.Physician == rule['physician']:
                        worksheet.cell(row=row_idx, column=physician_col_idx).fill = fill
                
                # Check type match - highlight only the Type cell
                if 'type' in rule:
                    if row_data.Type == rule['type']:
                        worksheet.cell(row=row_idx, column=type_col_idx).fill = fill 

    def export_to_excel_diff(self, date_assignments: List[DateAssignment], output_path: str,
                              comparison_path: str, add_diff_column: bool = True,
                              highlight_rules: List[Dict] = None) -> None:
        """
        Export a diff between current schedule and a comparison file.
        
        Creates an Excel file with columns from the current schedule plus:
        - Physician_Baseline: The physician from the comparison file
        - Diff (optional): TRUE if assignments match, FALSE if different
        
        Uses outer join logic so all dates from both files are included.
        
        Args:
            date_assignments: List of current DateAssignment objects
            output_path: Full path to the output Excel file
            comparison_path: Full path to the comparison Excel file
            add_diff_column: If True, add a Diff column showing matches
            highlight_rules: Optional list of highlight rules
        """
        from openpyxl.styles import PatternFill
        import os
        
        # Filter to only include dates where included=True
        date_assignments = [d for d in date_assignments if d.included]

        # Format current assignments as DataFrame
        current_data = []
        for assignment in date_assignments:
            current_data.append({
                'Date': assignment.date.strftime('%Y-%m-%d'),
                'Type': assignment.type,
                'Day': assignment.date.strftime("%A"),
                'Physician': assignment.assigned_physician.name 
                    if assignment.assigned_physician else None,
                'Note': assignment.name if hasattr(assignment, 'name') else None,
            })
        
        df_current = pd.DataFrame(current_data)
        
        # Read comparison file
        if not os.path.exists(comparison_path):
            print(f"Warning: Comparison file not found: {comparison_path}")
            print("Exporting current schedule without comparison.")
            df_comparison = pd.DataFrame(columns=['Date', 'Type', 'Physician'])
        else:
            df_comparison = pd.read_excel(comparison_path, sheet_name='Complete Schedule')
            # Ensure Date column is string for consistent merging
            df_comparison['Date'] = df_comparison['Date'].astype(str)
        
        # Rename comparison Physician column
        df_comparison = df_comparison[['Date', 'Type', 'Physician']].rename(
            columns={'Physician': 'Physician_Baseline'}
        )
        
        # Outer join on Date and Type
        df_merged = pd.merge(
            df_current, 
            df_comparison, 
            on=['Date', 'Type'], 
            how='outer'
        )
        
        # Sort by date
        df_merged = df_merged.sort_values('Date').reset_index(drop=True)
        
        # Fill missing Day values for rows that came from comparison only
        df_merged['Day'] = df_merged.apply(
            lambda row: pd.to_datetime(row['Date']).strftime('%A') if pd.isna(row['Day']) else row['Day'],
            axis=1
        )
        
        # Add diff column if requested
        if add_diff_column:
            df_merged['Diff'] = df_merged.apply(
                lambda row: row['Physician'] == row['Physician_Baseline'], 
                axis=1
            )
        
        # Reorder columns for better readability
        column_order = ['Date', 'Type', 'Day', 'Physician', 'Physician_Baseline']
        if add_diff_column:
            column_order.append('Diff')
        if 'Note' in df_merged.columns:
            column_order.append('Note')
        df_merged = df_merged[[c for c in column_order if c in df_merged.columns]]
        
        # Create Excel writer
        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            df_merged.to_excel(writer, sheet_name='Complete Schedule', index=False)
            
            worksheet = writer.sheets['Complete Schedule']
            
            # Auto-adjust column widths
            for idx, col in enumerate(df_merged.columns):
                max_length = max(
                    df_merged[col].astype(str).apply(len).max(),
                    len(col)
                ) + 4
                worksheet.column_dimensions[chr(65 + idx)].width = max_length
            
            # Apply diff highlighting (FALSE values in lightred)
            if add_diff_column:
                diff_col_idx = list(df_merged.columns).index('Diff') + 1  # +1 for 1-based
                lightred_fill = PatternFill(start_color='FFCCCB', end_color='FFCCCB', fill_type='solid')
                
                for row_idx, row_data in enumerate(df_merged.itertuples(index=False), start=2):
                    diff_value = getattr(row_data, 'Diff', None)
                    if diff_value is False:
                        worksheet.cell(row=row_idx, column=diff_col_idx).fill = lightred_fill
            
            # Apply standard highlight rules if provided
            if highlight_rules:
                self._apply_excel_diff_highlighting(worksheet, df_merged, highlight_rules, PatternFill)

    def _apply_excel_diff_highlighting(self, worksheet, df: pd.DataFrame, 
                                        highlight_rules: List[Dict], PatternFill) -> None:
        """
        Apply cell highlighting to a diff Excel worksheet based on rules.
        
        Similar to _apply_excel_highlighting but adapted for diff output (no index column).
        
        Args:
            worksheet: The openpyxl worksheet object
            df: The DataFrame that was written to the worksheet
            highlight_rules: List of highlight rule dictionaries
            PatternFill: The openpyxl PatternFill class
        """
        # Find column indices (+1 for 1-based, no index column in diff output)
        type_col_idx = list(df.columns).index('Type') + 1
        physician_col_idx = list(df.columns).index('Physician') + 1
        
        # Find Physician_Baseline column index if it exists
        physician_baseline_col_idx = None
        if 'Physician_Baseline' in df.columns:
            physician_baseline_col_idx = list(df.columns).index('Physician_Baseline') + 1
        
        # Process each rule
        for rule in highlight_rules:
            color_name = rule.get('color', 'yellow')
            hex_color = self.COLOR_MAP.get(color_name.lower(), color_name.upper())
            hex_color = hex_color.lstrip('#')
            
            fill = PatternFill(start_color=hex_color, end_color=hex_color, fill_type='solid')
            
            # Iterate through data rows (start at row 2 to skip header)
            for row_idx, row_data in enumerate(df.itertuples(index=False), start=2):
                # Check physician match - highlight only the cell(s) that contain the matching physician
                if 'physician' in rule:
                    physician_name = rule['physician']
                    # Check if Physician column matches (handle NaN/None values)
                    physician_value = getattr(row_data, 'Physician', None)
                    if physician_value is not None and pd.notna(physician_value) and physician_value == physician_name:
                        worksheet.cell(row=row_idx, column=physician_col_idx).fill = fill
                    # Check if Physician_Baseline column matches (independent check)
                    if physician_baseline_col_idx is not None:
                        physician_baseline_value = getattr(row_data, 'Physician_Baseline', None)
                        if physician_baseline_value is not None and pd.notna(physician_baseline_value) and physician_baseline_value == physician_name:
                            worksheet.cell(row=row_idx, column=physician_baseline_col_idx).fill = fill
                
                # Check type match - highlight only the Type cell
                if 'type' in rule:
                    if row_data.Type == rule['type']:
                        worksheet.cell(row=row_idx, column=type_col_idx).fill = fill

    def export_to_ics(self, date_assignments: List[DateAssignment], output_path: str) -> None:
        """Export the schedule to an ICS file.
        
        Args:
            date_assignments (List[DateAssignment]): List of all date assignments
            output_path (str): Full path to the output ICS file
        """
        # Filter to only include dates where included=True
        date_assignments = [d for d in date_assignments if d.included]
        
        # Create a calendar object
        calendar = Calendar()

        for assignment in date_assignments:
            if assignment.assigned_physician:   
                # Create an event object
                event = Event()
                event.name = f"{assignment.assigned_physician.name}"
                if hasattr(assignment, 'name') and assignment.name:
                    description_parts = [
                        f"{assignment.name}",
                        f"{assignment.type} Call - coverage begins at",
                        f"{assignment.start_datetime.strftime('%I:%M%p')} "
                        f"{assignment.start_datetime.strftime('%A')}",
                        "and goes through",
                        f"{assignment.end_datetime.strftime('%I:%M%p')} "
                        f"{assignment.end_datetime.strftime('%A')}."
                    ]
                    event.description = " ".join(description_parts)
                else:   
                    description_parts = [
                        f"{assignment.type} Call - coverage begins at",
                        f"{assignment.start_datetime.strftime('%I:%M%p')} "
                        f"{assignment.start_datetime.strftime('%A')}",
                        "and goes through", 
                        f"{assignment.end_datetime.strftime('%I:%M%p')} "
                        f"{assignment.end_datetime.strftime('%A')}."
                    ]
                    event.description = " ".join(description_parts)

                # Set as all-day events in PST timezone
                event.begin = assignment.start_datetime.date()
                if assignment.end_datetime.date() > assignment.start_datetime.date():
                    event.end = (assignment.end_datetime - timedelta(days=1)).date()
                else:
                    event.end = assignment.end_datetime.date()
                event.make_all_day()

                # Add the event to the calendar
                calendar.events.add(event)

        # Write the calendar to a file
        with open(output_path, 'w', encoding='utf-8') as f:
            f.writelines(calendar.serialize_iter())

    def export_to_json(self, date_assignments: List[DateAssignment], output_path: str) -> None:
        """Export the schedule to a JSON file.
        
        Args:
            date_assignments (List[DateAssignment]): List of all date assignments
            output_path (str): Full path to the output JSON file
        """
        # Filter to only include dates where included=True
        date_assignments = [d for d in date_assignments if d.included]

        # Format the data for export
        output_data = {
            "schedule_generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "assignments": []
        }

        for assignment in sorted(date_assignments, key=lambda x: x.date):
            assignment_data = {
                "date": assignment.date.strftime("%Y-%m-%d"),
                "type": assignment.type,
                "day_of_week": assignment.date.strftime("%A"),
                "start_time": assignment.start_datetime.strftime("%Y-%m-%d %H:%M"),
                "end_time": assignment.end_datetime.strftime("%Y-%m-%d %H:%M"),
                "physician": assignment.assigned_physician.name
                    if assignment.assigned_physician else None
            }

            # Add holiday name if present
            if hasattr(assignment, 'name') and assignment.name:
                assignment_data["holiday_name"] = assignment.name

            # Add debug information if enabled
            if self.debug and hasattr(assignment, 'debug_string'):
                assignment_data["debug"] = assignment.debug_string

            output_data["assignments"].append(assignment_data)

        # Write to JSON file with pretty printing
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, indent=4)

    def export_next_config(self, dates, config_path, output_path, physicians: List[Physician] = None):
        """
        Create next year's config file by updating holiday past assignments and
        calculating median deviation for Night/Weekend assignments.
        
        Args:
            dates: List of DateAssignment objects
            config_path: Path to the current config file
            output_path: Path where the new config should be saved
            physicians: List of Physician objects (optional, needed for median deviation)
        """
        # Read current config
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)

        # Get holiday assignments from this run
        new_assignments = {}
        for date in dates:
            if date.type == "Holiday" and date.assigned_physician:
                if date.assigned_physician.name not in new_assignments:
                    new_assignments[date.assigned_physician.name] = {}
                new_assignments[date.assigned_physician.name][date.name] = ["1"]

        # Update past assignments
        holiday_past_assignments = config.get('models', {}).\
            get('holiday_lp', {}).\
            get('holiday_past_assignments', {})

        # Store any comment entries from holiday_past_assignments
        comments = {}
        for key, value in holiday_past_assignments.items():
            if key.startswith('_comment'):
                comments[key] = value

        # Remove comment entries
        holiday_past_assignments = {k:v for k,v in holiday_past_assignments.items()
                                  if not k.startswith('_comment')}

        # Update past assignments and add new assignments
        for physician_name, assignments in holiday_past_assignments.items():
            # Increment existing assignments by 1
            for holiday, years_list in assignments.items():
                if isinstance(years_list, list):  # Ensure we're working with a list
                    holiday_past_assignments[physician_name][holiday] = [
                        str(int(year) + 1) for year in years_list
                    ]

            # Add new assignments
            if physician_name in new_assignments:
                for holiday, years in new_assignments[physician_name].items():
                    if holiday not in holiday_past_assignments[physician_name]:
                        holiday_past_assignments[physician_name][holiday] = years
                    else:
                        holiday_past_assignments[physician_name][holiday].extend(years)
                        # Sort in place returns None, should assign sorted list instead
                        assignments = holiday_past_assignments[physician_name][holiday]
                        holiday_past_assignments[physician_name][holiday] = \
                            sorted(assignments, key=int)

        # Add comments back to holiday_past_assignments
        holiday_past_assignments = {**comments, **holiday_past_assignments}

        # Ensure the nested structure exists
        if 'models' not in config:
            config['models'] = {}
        if 'holiday_lp' not in config['models']:
            config['models']['holiday_lp'] = {}
        config['models']['holiday_lp']['holiday_past_assignments'] = holiday_past_assignments

        # Calculate and update fairness tracking data for Night and Weekend assignments
        # Note on new/removed physicians:
        # - New physicians added to next period's config will start with zeros (correct behavior)
        # - Removed physicians will have their tracking data cleaned up automatically
        # - The scheduler's get_median_deviation() and get_carryover_count() return 0 for missing data
        if physicians:
            # Median deviation: cumulative deviation from median across periods
            # This is the primary fairness score that persists across scheduling periods
            median_deviations = self._calculate_median_deviations(physicians)
            self._update_physician_median_deviations(config, median_deviations)
            
            # Prior assignment counts: actual counts from this period (for reference/audit trail)
            # This is informational data - not used by the scheduler directly
            assignment_counts = self._calculate_assignment_counts(physicians)
            self._update_physician_assignment_counts(config, assignment_counts)
            
            # Carryover dates: excess over fair share for this period
            # Used by scheduler to adjust target assignments (positive = get fewer next time)
            carryover_dates = self._calculate_carryover_dates(physicians)
            self._update_physician_carryover_dates(config, carryover_dates)
            
            # Last assignment dates: the actual dates of last assignments for each type
            # Used by scheduler to calculate days_since_last_assignment for continuity
            last_assignment_dates = self._calculate_last_assignment_dates(physicians)
            self._update_physician_last_assignment_dates(config, last_assignment_dates)
            
            # Final availability: the availability score at end of scheduling
            # This captures "who should go next" for each assignment type
            final_availability = self._calculate_final_availability(physicians)
            self._update_physician_final_availability(config, final_availability)

        # Write updated config to new file
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=4)

    def _calculate_median_deviations(self, physicians: List[Physician]) -> Dict[str, Dict[str, int]]:
        """
        Calculate cumulative median deviation for each physician for Night and Weekend assignments.
        
        The cumulative deviation is: previous_deviation (from config) + this_period_deviation
        
        For example, if a physician had -1 in the config (owed 1 shift) and this period
        they were assigned +1 more than median, the result is: -1 + 1 = 0 (neutral).
        
        Args:
            physicians: List of Physician objects with their assignments
            
        Returns:
            Dict mapping physician name to their cumulative deviation by type.
            Only includes non-zero deviations.
            e.g. {"Dr. Otis": {"Night": -1, "Weekend": 2}}
        """
        median_deviations = {}
        
        # Only calculate for Night and Weekend (Holiday uses LP-based balancing)
        for assignment_type in ["Night", "Weekend"]:
            # Get assignment counts for all physicians for this type
            counts = [p.get_assignment_count(assignment_type) for p in physicians]
            
            if not counts:
                continue
                
            # Calculate median and floor it to a whole number
            # This ensures all deviations are clean integers (no 0.5 issues)
            type_median = math.floor(median(counts))
            
            # Calculate each physician's cumulative deviation
            for physician in physicians:
                count = physician.get_assignment_count(assignment_type)
                this_period_deviation = count - type_median  # Always an integer now
                
                # Add previous deviation from config to get cumulative deviation
                previous_deviation = physician.get_median_deviation(assignment_type)
                cumulative_deviation = previous_deviation + this_period_deviation
                
                # Only store non-zero deviations (already an integer, no rounding needed)
                if cumulative_deviation != 0:
                    if physician.name not in median_deviations:
                        median_deviations[physician.name] = {}
                    median_deviations[physician.name][assignment_type] = cumulative_deviation
        
        return median_deviations

    def _update_physician_median_deviations(self, config: dict, 
                                            median_deviations: Dict[str, Dict[str, int]]) -> None:
        """
        Update the physicians section in config with median deviation data.
        
        Args:
            config: The config dictionary to update
            median_deviations: Dict mapping physician name to their deviations
        """
        if 'physicians' not in config:
            return
            
        for physician_name, data in config['physicians'].items():
            # Skip comment entries
            if physician_name.startswith('_comment'):
                continue
                
            if physician_name in median_deviations:
                # Add or update median_deviation for this physician
                data['median_deviation'] = median_deviations[physician_name]
            elif 'median_deviation' in data:
                # Remove median_deviation if physician is now at median (no deviation)
                del data['median_deviation']

    def _calculate_assignment_counts(self, physicians: List[Physician]) -> Dict[str, Dict[str, int]]:
        """
        Calculate assignment counts for each physician by assignment type.
        
        This stores the actual counts from the current period for reference/audit trail.
        Only counts assignments where included=True.
        
        Args:
            physicians: List of Physician objects with their assignments
            
        Returns:
            Dict mapping physician name to their assignment counts by type.
            e.g. {"Dr. Otis": {"Night": 12, "Weekend": 6, "Holiday": 2}}
        """
        assignment_counts = {}
        
        for physician in physicians:
            counts = {}
            for assignment_type in ["Night", "Weekend", "Holiday"]:
                count = physician.get_assignment_count(assignment_type)
                if count > 0:
                    counts[assignment_type] = count
            
            if counts:  # Only store if there are any assignments
                assignment_counts[physician.name] = counts
        
        return assignment_counts

    def _update_physician_assignment_counts(self, config: dict, 
                                            assignment_counts: Dict[str, Dict[str, int]]) -> None:
        """
        Update the physicians section in config with prior assignment counts.
        
        These counts are stored as 'prior_assignment_counts' to indicate they're
        from the previous scheduling period (reference data for the next period).
        
        Args:
            config: The config dictionary to update
            assignment_counts: Dict mapping physician name to their assignment counts
        """
        if 'physicians' not in config:
            return
            
        for physician_name, data in config['physicians'].items():
            # Skip comment entries
            if physician_name.startswith('_comment'):
                continue
                
            if physician_name in assignment_counts:
                data['prior_assignment_counts'] = assignment_counts[physician_name]
            elif 'prior_assignment_counts' in data:
                # Remove if physician has no assignments (new physician or left)
                del data['prior_assignment_counts']

    def _calculate_carryover_dates(self, physicians: List[Physician]) -> Dict[str, Dict[str, int]]:
        """
        Calculate carryover dates for each physician by assignment type.
        
        Carryover represents excess assignments above the fair share that should be
        balanced in the next period. Positive carryover = had excess = get fewer next time.
        Negative carryover = had deficit = get more next time.
        
        Unlike median_deviation, carryover_dates is calculated fresh each period based on
        the fair share (total assignments / number of physicians).
        
        Args:
            physicians: List of Physician objects with their assignments
            
        Returns:
            Dict mapping physician name to their carryover by type.
            Only includes non-zero carryovers.
            e.g. {"Dr. Otis": {"Night": 1, "Weekend": -1}}
        """
        carryover_dates = {}
        num_physicians = len(physicians)
        
        if num_physicians == 0:
            return carryover_dates
        
        # Calculate for Night and Weekend (Holiday uses LP-based balancing)
        for assignment_type in ["Night", "Weekend"]:
            # Calculate total assignments and fair share for this type
            total_assignments = sum(p.get_assignment_count(assignment_type) for p in physicians)
            fair_share = total_assignments / num_physicians
            
            for physician in physicians:
                count = physician.get_assignment_count(assignment_type)
                # Calculate excess over fair share (positive = had more than fair share)
                # Round to nearest integer for clean values
                excess = round(count - fair_share)
                
                if excess != 0:
                    if physician.name not in carryover_dates:
                        carryover_dates[physician.name] = {}
                    carryover_dates[physician.name][assignment_type] = excess
        
        return carryover_dates

    def _update_physician_carryover_dates(self, config: dict, 
                                          carryover_dates: Dict[str, Dict[str, int]]) -> None:
        """
        Update the physicians section in config with carryover dates.
        
        Args:
            config: The config dictionary to update
            carryover_dates: Dict mapping physician name to their carryover by type
        """
        if 'physicians' not in config:
            return
            
        for physician_name, data in config['physicians'].items():
            # Skip comment entries
            if physician_name.startswith('_comment'):
                continue
                
            if physician_name in carryover_dates:
                data['carryover_dates'] = carryover_dates[physician_name]
            elif 'carryover_dates' in data:
                # Remove if physician is now at fair share (no carryover)
                del data['carryover_dates']

    def _calculate_last_assignment_dates(self, physicians: List[Physician]) -> Dict[str, Dict[str, str]]:
        """
        Calculate the last assignment date for each physician by assignment type.
        
        This stores the actual calendar dates of the last assignments, which allows
        the next scheduling period to calculate days_since_last_assignment for continuity.
        
        Args:
            physicians: List of Physician objects with their assignments
            
        Returns:
            Dict mapping physician name to their last assignment dates by type.
            Dates are stored as ISO format strings (YYYY-MM-DD).
            e.g. {"Dr. Otis": {"Night": "2026-01-15", "Weekend": "2026-01-10"}}
        """
        last_assignment_dates = {}
        
        for physician in physicians:
            dates_by_type = {}
            for assignment_type in ["Night", "Weekend", "Holiday"]:
                last_date = physician.get_last_assignment_date(assignment_type)
                if last_date is not None:
                    dates_by_type[assignment_type] = last_date.strftime("%Y-%m-%d")
            
            if dates_by_type:
                last_assignment_dates[physician.name] = dates_by_type
        
        return last_assignment_dates

    def _update_physician_last_assignment_dates(self, config: dict, 
                                                last_assignment_dates: Dict[str, Dict[str, str]]) -> None:
        """
        Update the physicians section in config with last assignment dates.
        
        Args:
            config: The config dictionary to update
            last_assignment_dates: Dict mapping physician name to their last dates by type
        """
        if 'physicians' not in config:
            return
            
        for physician_name, data in config['physicians'].items():
            # Skip comment entries
            if physician_name.startswith('_comment'):
                continue
                
            if physician_name in last_assignment_dates:
                data['last_assignment_dates'] = last_assignment_dates[physician_name]
            elif 'last_assignment_dates' in data:
                # Remove if physician has no assignments
                del data['last_assignment_dates']

    def _calculate_final_availability(self, physicians: List[Physician]) -> Dict[str, Dict[str, float]]:
        """
        Get the final availability score for each physician.
        
        The availability score represents "who should go next" - higher values mean
        the physician is more due for an assignment. This captures the state at the
        end of scheduling so the next period can continue seamlessly.
        
        Note: The availability attribute is set by the RoundRobinScheduler during
        scheduling. This method captures whatever value was last set.
        
        Args:
            physicians: List of Physician objects with their final availability scores
            
        Returns:
            Dict mapping physician name to their final availability score.
            e.g. {"Dr. Otis": {"availability": 1.5}}
        """
        final_availability = {}
        
        for physician in physicians:
            # The availability attribute is set by the scheduler
            if hasattr(physician, 'availability') and physician.availability is not None:
                final_availability[physician.name] = {
                    "availability": round(physician.availability, 4)
                }
        
        return final_availability

    def _update_physician_final_availability(self, config: dict, 
                                             final_availability: Dict[str, Dict[str, float]]) -> None:
        """
        Update the physicians section in config with final availability scores.
        
        Args:
            config: The config dictionary to update
            final_availability: Dict mapping physician name to their availability
        """
        if 'physicians' not in config:
            return
            
        for physician_name, data in config['physicians'].items():
            # Skip comment entries
            if physician_name.startswith('_comment'):
                continue
                
            if physician_name in final_availability:
                data['final_availability'] = final_availability[physician_name]
            elif 'final_availability' in data:
                # Remove if no availability was calculated
                del data['final_availability']
            