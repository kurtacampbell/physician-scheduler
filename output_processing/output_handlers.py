"""Output Handlers Module

This module implements a modular output handler system using the registry pattern.
Each output type (Excel, JSON, ICS, next config) has its own handler class that
implements the OutputHandler interface. The OutputHandlerRegistry maps output type
strings to their corresponding handler classes.

This design allows:
- Multiple outputs of the same type with different filenames
- Easy addition of new output types without modifying main.py
- Consistent interface for all output operations
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Dict, Type, Any
import os

from models.date_assignment import DateAssignment
from models.physician import Physician


@dataclass
class OutputContext:
    """Context object containing all data needed by output handlers.
    
    Attributes:
        config_dir: Directory path where config and output files are stored
        config_path: Full path to the current config file
        dates: List of DateAssignment objects
        physicians: List of Physician objects
        debug: Whether debug mode is enabled
    """
    config_dir: str
    config_path: str
    dates: List[DateAssignment]
    physicians: List[Physician]
    debug: bool = False


class OutputHandler(ABC):
    """Abstract base class for output handlers.
    
    All output handlers must implement the handle() method which performs
    the actual output operation.
    """
    
    @abstractmethod
    def handle(self, context: OutputContext, filename: str) -> None:
        """Execute the output operation.
        
        Args:
            context: OutputContext containing dates, physicians, and config info
            filename: The output filename (relative to config_dir)
        """
        ...
    
    def get_output_path(self, context: OutputContext, filename: str) -> str:
        """Build the full output path from context and filename.
        
        Args:
            context: OutputContext containing config_dir
            filename: The output filename
            
        Returns:
            Full path to the output file
        """
        return os.path.join(context.config_dir, filename)


class AssignmentFileHandler(OutputHandler):
    """Handler for Excel schedule output with optional cell highlighting."""
    
    def handle(self, context: OutputContext, filename: str, 
               highlight: List[Dict] = None, **kwargs) -> None:
        """Export the schedule to an Excel file with optional highlighting.
        
        Args:
            context: OutputContext containing dates and config info
            filename: Output filename (e.g., "2026_schedule.xlsx")
            highlight: Optional list of highlight rules. Each rule is a dict:
                - {"physician": "Dr. Name", "color": "lightblue"}
                - {"type": "Weekend", "color": "yellow"}
        """
        from output_processing.schedule_exporter import ScheduleExporter
        
        exporter = ScheduleExporter(context.config_dir, debug=context.debug)
        output_path = self.get_output_path(context, filename)
        exporter.export_to_excel(context.dates, output_path, highlight_rules=highlight)
        print(f"Exported schedule to {output_path}")


class JsonExportHandler(OutputHandler):
    """Handler for JSON schedule export."""
    
    def handle(self, context: OutputContext, filename: str, **kwargs) -> None:
        """Export the schedule to a JSON file.
        
        Args:
            context: OutputContext containing dates and config info
            filename: Output filename (e.g., "2026_assignments.json")
        """
        from output_processing.schedule_exporter import ScheduleExporter
        
        exporter = ScheduleExporter(context.config_dir, debug=context.debug)
        output_path = self.get_output_path(context, filename)
        exporter.export_to_json(context.dates, output_path)
        print(f"Exported JSON to {output_path}")


class CalendarExportHandler(OutputHandler):
    """Handler for ICS calendar export."""
    
    def handle(self, context: OutputContext, filename: str, **kwargs) -> None:
        """Export the schedule to an ICS calendar file.
        
        Args:
            context: OutputContext containing dates and config info
            filename: Output filename (e.g., "2026_schedule.ics")
        """
        from output_processing.schedule_exporter import ScheduleExporter
        
        exporter = ScheduleExporter(context.config_dir, debug=context.debug)
        output_path = self.get_output_path(context, filename)
        exporter.export_to_ics(context.dates, output_path)
        print(f"Exported calendar to {output_path}")


class NextPeriodConfigHandler(OutputHandler):
    """Handler for next period configuration file export."""
    
    def handle(self, context: OutputContext, filename: str, **kwargs) -> None:
        """Export the next period configuration file.
        
        Args:
            context: OutputContext containing dates, physicians, and config info
            filename: Output filename (e.g., "2027_config.json")
        """
        from output_processing.schedule_exporter import ScheduleExporter
        
        exporter = ScheduleExporter(context.config_dir, debug=context.debug)
        output_path = self.get_output_path(context, filename)
        exporter.export_next_config(
            context.dates, 
            context.config_path, 
            output_path, 
            context.physicians
        )
        print(f"Exported next period config to {output_path}")


class AssignmentDiffHandler(OutputHandler):
    """Handler for assignment diff output - compares current schedule to a baseline."""
    
    def handle(self, context: OutputContext, filename: str,
               comparison_file: str = None, add_diff_column: bool = True,
               highlight: List[Dict] = None, **kwargs) -> None:
        """Export a diff between current schedule and a comparison file.
        
        Args:
            context: OutputContext containing dates and config info
            filename: Output filename (e.g., "2026_assignments_diff.xlsx")
            comparison_file: Path to the baseline Excel file to compare against
            add_diff_column: If True, add a column showing TRUE/FALSE for matches
            highlight: Optional list of highlight rules (same as assignment_file)
        """
        from output_processing.schedule_exporter import ScheduleExporter
        
        if not comparison_file:
            print("Warning: assignment_diff requires 'comparison_file' option. Skipping.")
            return
        
        exporter = ScheduleExporter(context.config_dir, debug=context.debug)
        output_path = self.get_output_path(context, filename)
        comparison_path = self.get_output_path(context, comparison_file)
        
        exporter.export_to_excel_diff(
            context.dates, 
            output_path, 
            comparison_path,
            add_diff_column=add_diff_column,
            highlight_rules=highlight
        )
        print(f"Exported diff to {output_path}")


class OutputHandlerRegistry:
    """Registry that maps output type strings to handler classes.
    
    This allows main.py to iterate over output options and dispatch
    to the appropriate handler without knowing the implementation details.
    """
    
    def __init__(self):
        """Initialize the registry with built-in handlers."""
        self._handlers: Dict[str, Type[OutputHandler]] = {
            "assignment_file": AssignmentFileHandler,
            "json_export": JsonExportHandler,
            "calendar_export": CalendarExportHandler,
            "next_period_config": NextPeriodConfigHandler,
            "assignment_diff": AssignmentDiffHandler,
        }
    
    def register(self, output_type: str, handler_class: Type[OutputHandler]) -> None:
        """Register a new handler for an output type.
        
        Args:
            output_type: The type string used in config (e.g., "assignment_file")
            handler_class: The handler class to instantiate for this type
        """
        self._handlers[output_type] = handler_class
    
    def get_handler(self, output_type: str) -> OutputHandler:
        """Get a handler instance for the given output type.
        
        Args:
            output_type: The type string from the config
            
        Returns:
            An instance of the appropriate handler
            
        Raises:
            ValueError: If no handler is registered for the given type
        """
        if output_type not in self._handlers:
            raise ValueError(
                f"Unknown output type: '{output_type}'. "
                f"Available types: {list(self._handlers.keys())}"
            )
        return self._handlers[output_type]()
    
    def get_available_types(self) -> List[str]:
        """Get a list of all registered output types.
        
        Returns:
            List of registered output type strings
        """
        return list(self._handlers.keys())


def process_output_options(
    output_options: List[Dict[str, Any]], 
    context: OutputContext
) -> None:
    """Process all output options using the handler registry.
    
    This is a convenience function that iterates over the output_options
    list and dispatches each option to its appropriate handler.
    
    Args:
        output_options: List of output option dicts with 'type' and 'filename' keys.
            Additional keys (like 'highlight') are passed through to the handler.
        context: OutputContext containing all necessary data for handlers
    """
    registry = OutputHandlerRegistry()
    
    for option in output_options:
        output_type = option.get("type")
        filename = option.get("filename")
        
        if not output_type:
            print(f"Warning: Skipping output option with missing 'type': {option}")
            continue
        if not filename:
            print(f"Warning: Skipping output option with missing 'filename': {option}")
            continue
        
        # Extract additional options to pass to handler (exclude type, filename, and comments)
        extra_options = {k: v for k, v in option.items() 
                        if k not in ('type', 'filename') and not k.startswith('_comment')}
        
        try:
            handler = registry.get_handler(output_type)
            handler.handle(context, filename, **extra_options)
        except ValueError as e:
            print(f"Warning: {e}")
        except Exception as e:
            print(f"Error processing output '{output_type}' to '{filename}': {e}")
            raise
